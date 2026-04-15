from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import web.server as server
from utils.code_intelligence_store import InMemoryCodeIntelligenceStore
from utils.code_intelligence_live import analyze_local_repo, prepare_repo_source


class _FakeRequest:
    def __init__(self, *, payload: dict | None = None):
        self._payload = payload or {}
        self.headers = {}
        self.path_params = {}
        self.query_params = {}

    async def body(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")


@unittest.skipIf(shutil.which("git") is None, "git is required for live repo tests")
class CodeIntelligenceLiveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="synthetix-code-intel-"))
        self.repo_dir = self.temp_dir / "demo_repo"
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "demo@example.com"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Demo User"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/example/demo_repo.git"],
            cwd=self.repo_dir,
            check=True,
            capture_output=True,
        )
        (self.repo_dir / "src").mkdir()
        (self.repo_dir / "tests").mkdir()
        (self.repo_dir / "src" / "parser.py").write_text(
            "def parse_csv(rows):\n    data = []\n    for row in rows:\n        if row:\n            data.append(row)\n    return data\n",
            encoding="utf-8",
        )
        parser_snippet = (self.repo_dir / "src" / "parser.py").read_text(encoding="utf-8")
        parser_norm = "\n".join(line.rstrip().replace("\t", " ") for line in parser_snippet.splitlines()).strip()
        (self.repo_dir / "tests" / "test_parser.py").write_text(
            "from src.parser import parse_csv\n\ndef test_parse_csv():\n    assert parse_csv(['a']) == ['a']\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "."], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "initial commit"], cwd=self.repo_dir, check=True, capture_output=True)
        prov_dir = self.repo_dir / ".provenance"
        prov_dir.mkdir()
        (prov_dir / "acceptance_events.jsonl").write_text(
            json.dumps(
                {
                    "event_id": "evt-1",
                    "timestamp": "2026-03-17T00:00:00Z",
                    "developer_id": "dev-1",
                    "repo_root": str(self.repo_dir),
                    "repo_remote": None,
                    "file_path": "src/parser.py",
                    "languageId": "python",
                    "snippet_hash_raw": hashlib.sha256(parser_snippet.encode("utf-8")).hexdigest(),
                    "snippet_hash_normalized": hashlib.sha256(parser_norm.encode("utf-8")).hexdigest(),
                    "snippet_content": parser_snippet,
                    "capture_method": "chat_apply_heuristic",
                    "capture_confidence": 0.88,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        (prov_dir / "correlation_report_2026-03-17.json").write_text(
            json.dumps(
                {
                    "generated_at": "2026-03-17T00:00:00Z",
                    "repo": "demo/repo",
                    "days_analysed": 7,
                    "summary": {
                        "total_events": 1,
                        "matched_events": 1,
                        "discarded_events": 0,
                        "survival_rate_pct": 100.0,
                        "discard_rate_pct": 0.0,
                        "commits_analysed": 1,
                        "total_added_lines": 10,
                        "ai_attributed_lines": 8,
                        "ai_density_pct": 80.0,
                        "modification_index": 0.2,
                        "categories": {"verbatim": 0, "adapted": 1, "inspired": 0},
                    },
                    "commits": [
                        {
                            "sha": subprocess.run(
                                ["git", "rev-parse", "HEAD"],
                                cwd=self.repo_dir,
                                check=True,
                                capture_output=True,
                                text=True,
                            ).stdout.strip(),
                            "author": "Demo User",
                            "message": "initial commit",
                            "date": "2026-03-17T00:00:00Z",
                            "filesChanged": ["src/parser.py"],
                            "issueIds": [],
                            "pr": None,
                            "matches": [
                                {
                                    "event": {
                                        "event_id": "evt-1",
                                        "timestamp": "2026-03-17T00:00:00Z",
                                        "file_path": "src/parser.py",
                                    },
                                    "file": "src/parser.py",
                                    "lineOffset": 0,
                                    "windowSize": 8,
                                    "matchType": "normalized",
                                    "confidence": 0.9,
                                    "category": "adapted",
                                }
                            ],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.original_store = server.CODE_INTELLIGENCE_STORE
        self.original_prepare_repo_source = server.prepare_repo_source
        self.original_build_github_pr_lookup = server._build_github_pr_lookup
        server.CODE_INTELLIGENCE_STORE = InMemoryCodeIntelligenceStore()
        server.prepare_repo_source = lambda **kwargs: prepare_repo_source(
            repo_path=kwargs.get("repo_path", ""),
            repo_url=kwargs.get("repo_url", ""),
            cache_root=str(self.temp_dir / "cache"),
        )

    def tearDown(self) -> None:
        server.CODE_INTELLIGENCE_STORE = self.original_store
        server.prepare_repo_source = self.original_prepare_repo_source
        server._build_github_pr_lookup = self.original_build_github_pr_lookup
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_analyze_local_repo_returns_overview(self):
        payload = analyze_local_repo(repo_path=str(self.repo_dir), mode="folder")
        self.assertEqual(payload["repo"]["name"], "demo_repo")
        self.assertEqual(payload["overview"]["tracked_files"], 2)
        self.assertGreaterEqual(payload["overview"]["total_loc"], 2)
        self.assertTrue(payload["modules"])
        self.assertEqual(payload["modules"][0]["module_id"], "src")

    def test_live_scan_api_returns_repo_analytics(self):
        request = _FakeRequest(payload={"repo_path": str(self.repo_dir), "mode": "folder"})
        response = asyncio.run(server.api_code_intelligence_live_scan(request))
        self.assertEqual(response.status_code, 200)
        body = json.loads(response.body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["repo"]["name"], "demo_repo")
        self.assertEqual(body["overview"]["tracked_files"], 2)
        self.assertIn("modules", body)
        self.assertIn("commits", body)
        self.assertEqual(body["provenance_import"]["runs_imported"], 1)
        self.assertEqual(body["selected_run_id"], body["available_runs"][0]["run_id"])
        self.assertTrue(body["trends"])
        self.assertIn("provenance_dashboard", body)
        self.assertEqual(body["provenance_dashboard"]["summary"]["ai_attributed_lines"], 8)
        self.assertTrue(body["provenance_dashboard"]["capture_methods"])
        self.assertTrue(body["provenance_dashboard"]["roi"])

    def test_live_scan_api_accepts_repo_url(self):
        request = _FakeRequest(payload={"repo_url": str(self.repo_dir), "mode": "folder"})
        response = asyncio.run(server.api_code_intelligence_live_scan(request))
        self.assertEqual(response.status_code, 200)
        body = json.loads(response.body)
        self.assertEqual(body["source"]["kind"], "repo_url")
        self.assertTrue(Path(body["source"]["resolved_repo_path"]).exists())
        self.assertNotEqual(str(body["source"]["resolved_repo_path"]), str(self.repo_dir))

    def test_live_scan_without_provenance_uses_heuristic_tier_two(self):
        shutil.rmtree(self.repo_dir / ".provenance", ignore_errors=True)
        request = _FakeRequest(payload={"repo_path": str(self.repo_dir), "mode": "folder"})
        response = asyncio.run(server.api_code_intelligence_live_scan(request))
        self.assertEqual(response.status_code, 200)
        body = json.loads(response.body)
        self.assertEqual(body["overview"]["intelligence_tier"], 2)
        self.assertEqual(body["overview"]["ai_signal_source"], "heuristic")
        self.assertGreater(float(body["overview"]["avg_ai_density_pct"]), 0.0)
        self.assertGreater(int(body["overview"]["ai_lines"]), 0)
        self.assertIsNone(body["provenance_dashboard"])
        self.assertIsInstance(body["classifier_dashboard"], dict)

    def test_prepare_repo_source_reports_missing_git_cleanly(self):
        with patch("utils.code_intelligence_live.shutil.which", return_value=None):
            with self.assertRaisesRegex(ValueError, "git is not installed"):
                prepare_repo_source(repo_path=str(self.repo_dir))

    def test_native_correlation_api_creates_run(self):
        head_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.repo_dir,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        server._build_github_pr_lookup = lambda remote_url: (
            lambda shas: {
                sha: {
                    "number": 7,
                    "title": "Parser improvements",
                    "state": "closed",
                    "created_at": "2026-03-16T10:00:00Z",
                    "merged_at": "2026-03-16T16:00:00Z",
                    "html_url": "https://github.com/example/demo_repo/pull/7",
                }
                for sha in shas
            }
            if remote_url
            else {}
        )
        request = _FakeRequest(payload={"repo_path": str(self.repo_dir), "days": 30})
        response = asyncio.run(server.api_provenance_correlate(request))
        self.assertEqual(response.status_code, 201)
        body = json.loads(response.body)
        self.assertTrue(body["run_id"])
        self.assertGreaterEqual(int(body["stored_matches"]), 1)
        self.assertGreaterEqual(int(body["summary"]["matched_events"]), 1)
        self.assertEqual(int(body["summary"]["merged_prs"]), 1)
        stored = server.CODE_INTELLIGENCE_STORE.get_run(body["run_id"], "default", body["repo_id"])
        self.assertIsNotNone(stored)
        commit_meta = (stored or {}).get("commits", [])[0]
        self.assertEqual(commit_meta["pr"]["number"], 7)
        self.assertGreater(int(commit_meta["totalAddedLines"]), 0)
        self.assertGreaterEqual(float(commit_meta["aiDensityPct"]), 0.0)
