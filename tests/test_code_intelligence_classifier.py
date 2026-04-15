from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.code_intelligence_classifier import classify_repo_heuristics
from utils.code_intelligence_live import analyze_local_repo


@unittest.skipIf(shutil.which("git") is None, "git is required for classifier tests")
class CodeIntelligenceClassifierTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="synthetix-classifier-"))
        self.repo_dir = self.temp_dir / "repo"
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "demo@example.com"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Demo User"], cwd=self.repo_dir, check=True, capture_output=True)
        (self.repo_dir / "app.py").write_text(
            "from __future__ import annotations\n"
            "from typing import Any\n\n"
            "def normalize(payload: dict[str, Any]) -> dict[str, Any]:\n"
            "    data = payload if isinstance(payload, dict) else {}\n"
            "    name = str(data.get('name') or '').strip()\n"
            "    value = str(data.get('value') or '').strip()\n"
            "    if not name:\n"
            "        return {'ok': False}\n"
            "    try:\n"
            "        return {'ok': True, 'name': name, 'value': value}\n"
            "    except Exception:\n"
            "        return {'ok': False}\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "."], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "Implement provenance dashboard normalizer"], cwd=self.repo_dir, check=True, capture_output=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_classifier_returns_non_zero_estimate(self):
        scan = analyze_local_repo(repo_path=str(self.repo_dir), mode="folder")
        tracked_files = [str(row.get("file") or "") for row in scan["hotspots"]]
        payload = classify_repo_heuristics(
            repo_path=str(self.repo_dir),
            tracked_files=tracked_files,
            commits=scan["commits"],
            mode="folder",
        )
        self.assertGreater(payload["summary"]["repo_ai_density_pct"], 0.0)
        self.assertGreater(payload["summary"]["estimated_ai_lines"], 0)
        self.assertTrue(payload["files"])
        self.assertTrue(payload["commits"])

