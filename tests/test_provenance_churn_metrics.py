from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
import os
from pathlib import Path

from utils.provenance.churn_metrics import build_ai_code_churn


@unittest.skipIf(shutil.which("git") is None, "git is required for churn tests")
class ProvenanceChurnMetricsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="synthetix-churn-"))
        self.repo_dir = self.temp_dir / "repo"
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "demo@example.com"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Demo User"], cwd=self.repo_dir, check=True, capture_output=True)
        (self.repo_dir / "app.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "Initial AI commit"],
            cwd=self.repo_dir,
            check=True,
            capture_output=True,
            env={**os.environ, **{"GIT_AUTHOR_DATE": "2026-01-01T12:00:00+00:00", "GIT_COMMITTER_DATE": "2026-01-01T12:00:00+00:00"}},
        )
        self.ai_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo_dir, check=True, capture_output=True, text=True).stdout.strip()
        (self.repo_dir / "app.py").write_text("def alpha():\n    return 2\n\ndef beta():\n    return 3\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "Refine AI code"],
            cwd=self.repo_dir,
            check=True,
            capture_output=True,
            env={**os.environ, **{"GIT_AUTHOR_DATE": "2026-01-10T12:00:00+00:00", "GIT_COMMITTER_DATE": "2026-01-10T12:00:00+00:00"}},
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_build_ai_code_churn_returns_window_rows(self):
        run_record = {
            "commits": [
                {
                    "sha": self.ai_sha,
                    "date": "2026-01-01T12:00:00+00:00",
                }
            ]
        }
        run_matches = [
            {
                "commit_sha": self.ai_sha,
                "file": "app.py",
                "windowSize": 2,
            }
        ]
        payload = build_ai_code_churn(
            repo_path=str(self.repo_dir),
            run_record=run_record,
            run_matches=run_matches,
        )
        self.assertIsNotNone(payload)
        windows = payload["windows"]
        self.assertEqual([row["window_days"] for row in windows], [30, 60, 90])
        self.assertGreater(windows[0]["churn_rate_pct"], 0.0)
