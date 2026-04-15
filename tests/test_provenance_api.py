import asyncio
import json
import os
import unittest

import web.server as server
from utils.code_intelligence_store import InMemoryCodeIntelligenceStore


class _FakeRequest:
    def __init__(
        self,
        *,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        path_params: dict[str, str] | None = None,
        query_params: dict[str, str] | None = None,
    ):
        self._body = body
        self.headers = headers or {}
        self.path_params = path_params or {}
        self.query_params = query_params or {}

    async def body(self) -> bytes:
        return self._body


def _event(event_id: str, *, repo_remote: str | None = "https://github.com/example/testPyth.git", file_path: str = "src/parser.py"):
    return {
        "event_id": event_id,
        "timestamp": "2026-03-17T00:00:00Z",
        "developer_id": "dev-1",
        "repo_root": "/tmp/testPyth",
        "repo_remote": repo_remote,
        "file_path": file_path,
        "languageId": "python",
        "line_start": 1,
        "line_end": 10,
        "char_start": 0,
        "char_end": 42,
        "snippet_hash_raw": "raw",
        "snippet_hash_normalized": "norm",
        "snippet_len_chars": 120,
        "capture_method": "accept",
        "capture_confidence": 0.98,
    }


def _correlation_report():
    return {
        "generated_at": "2026-03-17T00:00:00Z",
        "repo": "vishakjai/testPyth",
        "days_analysed": 7,
        "summary": {
            "total_events": 3,
            "matched_events": 2,
            "discarded_events": 1,
            "survival_rate_pct": 66.7,
            "discard_rate_pct": 33.3,
            "commits_analysed": 1,
            "total_added_lines": 120,
            "ai_attributed_lines": 55,
            "ai_density_pct": 45.8,
            "modification_index": 0.72,
            "categories": {"verbatim": 0, "adapted": 2, "inspired": 0},
        },
        "commits": [
            {
                "sha": "abc123",
                "author": "Dev A",
                "message": "Add parser changes",
                "date": "2026-03-16T20:00:00Z",
                "filesChanged": 2,
                "issueIds": ["SYN-1"],
                "pr": {"number": 42},
                "matches": [
                    {
                        "event": _event("evt-1", file_path="src/csv/parser.py"),
                        "file": "src/csv/parser.py",
                        "lineOffset": 0,
                        "windowSize": 25,
                        "matchType": "normalized",
                        "confidence": 0.91,
                        "category": "adapted",
                    },
                    {
                        "event": _event("evt-2", file_path="tests/test_parser.py"),
                        "file": "tests/test_parser.py",
                        "lineOffset": 3,
                        "windowSize": 12,
                        "matchType": "normalized",
                        "confidence": 0.85,
                        "category": "adapted",
                    },
                ],
            }
        ],
    }


class ProvenanceApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.original_store = server.CODE_INTELLIGENCE_STORE
        self.original_token = os.environ.get("SYNT_PROVENANCE_INGEST_TOKEN")
        self.original_demo_flag = os.environ.get("SYNT_PROVENANCE_DEMO_PAGE_ENABLED")
        server.CODE_INTELLIGENCE_STORE = InMemoryCodeIntelligenceStore()
        os.environ.pop("SYNT_PROVENANCE_INGEST_TOKEN", None)
        os.environ.pop("SYNT_PROVENANCE_DEMO_PAGE_ENABLED", None)

    def tearDown(self) -> None:
        server.CODE_INTELLIGENCE_STORE = self.original_store
        if self.original_token is None:
            os.environ.pop("SYNT_PROVENANCE_INGEST_TOKEN", None)
        else:
            os.environ["SYNT_PROVENANCE_INGEST_TOKEN"] = self.original_token
        if self.original_demo_flag is None:
            os.environ.pop("SYNT_PROVENANCE_DEMO_PAGE_ENABLED", None)
        else:
            os.environ["SYNT_PROVENANCE_DEMO_PAGE_ENABLED"] = self.original_demo_flag

    def test_post_provenance_events_accepts_json_array(self):
        payload = [_event("evt-1"), _event("evt-2", file_path="tests/test_parser.py")]
        request = _FakeRequest(
            body=json.dumps(payload).encode("utf-8"),
            headers={"content-type": "application/json"},
        )
        response = asyncio.run(server.api_provenance_events_ingest(request))
        self.assertEqual(response.status_code, 201)
        body = json.loads(response.body)
        self.assertEqual(body["accepted"], 2)
        self.assertEqual(body["inserted"], 2)
        self.assertEqual(body["deduped"], 0)
        self.assertEqual(body["rejected"], 0)

    def test_post_provenance_events_accepts_jsonl(self):
        payload = "\n".join(
            [
                json.dumps(_event("evt-1")),
                "",
                json.dumps(_event("evt-2", file_path="src/other.py")),
            ]
        )
        request = _FakeRequest(
            body=payload.encode("utf-8"),
            headers={"content-type": "application/x-ndjson"},
        )
        response = asyncio.run(server.api_provenance_events_ingest(request))
        self.assertEqual(response.status_code, 201)
        body = json.loads(response.body)
        self.assertEqual(body["accepted"], 2)
        self.assertEqual(body["inserted"], 2)
        self.assertEqual(body["rejected"], 0)

    def test_post_provenance_events_requires_token_when_configured(self):
        os.environ["SYNT_PROVENANCE_INGEST_TOKEN"] = "secret-token"
        request = _FakeRequest(
            body=json.dumps([_event("evt-1")]).encode("utf-8"),
            headers={"content-type": "application/json"},
        )
        response = asyncio.run(server.api_provenance_events_ingest(request))
        self.assertEqual(response.status_code, 401)

        authorized = _FakeRequest(
            body=json.dumps([_event("evt-1")]).encode("utf-8"),
            headers={
                "content-type": "application/json",
                "authorization": "Bearer secret-token",
            },
        )
        response_ok = asyncio.run(server.api_provenance_events_ingest(authorized))
        self.assertEqual(response_ok.status_code, 201)

    def test_post_provenance_events_is_idempotent(self):
        request = _FakeRequest(
            body=json.dumps([_event("evt-1")]).encode("utf-8"),
            headers={"content-type": "application/json"},
        )
        first = asyncio.run(server.api_provenance_events_ingest(request))
        second = asyncio.run(server.api_provenance_events_ingest(request))
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        second_body = json.loads(second.body)
        self.assertEqual(second_body["accepted"], 1)
        self.assertEqual(second_body["inserted"], 0)
        self.assertEqual(second_body["deduped"], 1)

    def test_post_provenance_runs_and_get_module_rollup(self):
        request = _FakeRequest(
            body=json.dumps(_correlation_report()).encode("utf-8"),
            headers={"content-type": "application/json"},
        )
        response = asyncio.run(server.api_provenance_runs_ingest(request))
        self.assertEqual(response.status_code, 201)
        body = json.loads(response.body)
        self.assertEqual(body["repo_id"], "vishakjai_testpyth")
        self.assertEqual(body["stored_matches"], 2)
        run_id = body["run_id"]

        modules_resp = asyncio.run(
            server.api_provenance_run_modules(
                _FakeRequest(
                    path_params={"run_id": run_id},
                    query_params={"mode": "folder"},
                )
            )
        )
        self.assertEqual(modules_resp.status_code, 200)
        payload = json.loads(modules_resp.body)
        self.assertEqual(payload["repo_id"], "vishakjai_testpyth")
        self.assertEqual(payload["run_id"], run_id)
        self.assertEqual(payload["mode"], "folder")
        self.assertEqual(payload["modules"][0]["module_id"], "src")
        self.assertEqual(payload["modules"][0]["ai_lines"], 25)
        self.assertEqual(payload["modules"][0]["categories"]["adapted"], 1)
        self.assertEqual(payload["modules"][1]["module_id"], "tests")

    def test_provenance_demo_disabled_returns_404(self):
        response = asyncio.run(server.api_provenance_demo(_FakeRequest()))
        self.assertEqual(response.status_code, 404)

    def test_provenance_demo_enabled_without_repo_id_renders_form(self):
        os.environ["SYNT_PROVENANCE_DEMO_PAGE_ENABLED"] = "1"
        response = asyncio.run(server.api_provenance_demo(_FakeRequest()))
        self.assertEqual(response.status_code, 200)
        body = response.body.decode("utf-8")
        self.assertIn("<form", body)
        self.assertIn("repo_id", body)
