from __future__ import annotations

import unittest

from utils.code_intelligence_integrations import (
    aggregate_copilot_metrics,
    build_jira_roi_payload,
    fetch_copilot_metrics,
    fetch_github_pr_index,
    parse_github_remote,
)


class CodeIntelligenceIntegrationsTest(unittest.TestCase):
    def test_parse_github_remote_handles_https_and_ssh(self):
        self.assertEqual(parse_github_remote("https://github.com/example/demo_repo.git"), ("example", "demo_repo"))
        self.assertEqual(parse_github_remote("git@github.com:example/demo_repo.git"), ("example", "demo_repo"))
        self.assertIsNone(parse_github_remote(""))

    def test_fetch_github_pr_index_returns_pr_details(self):
        def _fake_request(url, **kwargs):
            self.assertIn("/commits/abc123/pulls", url)
            return [
                {
                    "number": 19,
                    "title": "Improve parser",
                    "state": "closed",
                    "html_url": "https://github.com/example/demo_repo/pull/19",
                    "created_at": "2026-03-10T10:00:00Z",
                    "merged_at": "2026-03-10T16:00:00Z",
                    "closed_at": "2026-03-10T16:00:00Z",
                    "user": {"login": "octocat"},
                }
            ]

        payload = fetch_github_pr_index(
            base_url="https://api.github.com",
            headers={"Accept": "application/vnd.github+json"},
            owner="example",
            repository="demo_repo",
            shas=["abc123"],
            request_json=_fake_request,
        )
        self.assertEqual(payload["abc123"]["number"], 19)
        self.assertEqual(payload["abc123"]["merged_at"], "2026-03-10T16:00:00Z")

    def test_aggregate_copilot_metrics_returns_acceptance_rates(self):
        payload = aggregate_copilot_metrics(
            [
                {
                    "date": "2026-03-01",
                    "total_active_users": 3,
                    "copilot_ide_code_completions": {
                        "total_engaged_users": 2,
                        "editors": [
                            {
                                "name": "vscode",
                                "models": [
                                    {
                                        "name": "gpt-4.1",
                                        "languages": [
                                            {
                                                "name": "python",
                                                "total_code_suggestions": 100,
                                                "total_code_acceptances": 25,
                                                "total_code_lines_suggested": 1000,
                                                "total_code_lines_accepted": 220,
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                }
            ]
        )
        self.assertIsNotNone(payload)
        self.assertEqual(payload["acceptance_rate_pct"], 25.0)
        self.assertEqual(payload["line_acceptance_rate_pct"], 22.0)
        self.assertEqual(payload["editors"][0]["editor"], "vscode")

    def test_fetch_copilot_metrics_reads_org_endpoint(self):
        def _fake_request(url, **kwargs):
            self.assertIn("/orgs/example/copilot/metrics", url)
            return [{"date": "2026-03-01"}]

        payload = fetch_copilot_metrics(
            base_url="https://api.github.com",
            headers={"Accept": "application/vnd.github+json"},
            org="example",
            request_json=_fake_request,
        )
        self.assertEqual(len(payload), 1)

    def test_build_jira_roi_payload_builds_sprint_metrics(self):
        def _fake_request(url, **kwargs):
            if "/board?" in url:
                return {"values": [{"id": 5, "name": "Platform Board", "type": "scrum"}]}
            if "/board/5/sprint" in url:
                return {
                    "values": [
                        {"id": 101, "name": "Sprint 11", "state": "closed", "endDate": "2026-03-10T00:00:00Z"},
                        {"id": 102, "name": "Sprint 12", "state": "closed", "endDate": "2026-03-17T00:00:00Z"},
                    ]
                }
            if "/sprint/101/issue" in url:
                return {
                    "issues": [
                        {
                            "key": "SYN-1",
                            "fields": {
                                "status": {"statusCategory": {"key": "done"}},
                                "assignee": {"displayName": "Dev A"},
                                "resolutiondate": "2026-03-10T10:00:00Z",
                            },
                        }
                    ]
                }
            if "/sprint/102/issue" in url:
                return {
                    "issues": [
                        {
                            "key": "SYN-2",
                            "fields": {
                                "status": {"statusCategory": {"key": "done"}},
                                "assignee": {"displayName": "Dev A"},
                                "resolutiondate": "2026-03-17T11:00:00Z",
                            },
                        },
                        {
                            "key": "SYN-3",
                            "fields": {
                                "status": {"statusCategory": {"key": "done"}},
                                "assignee": {"displayName": "Dev A"},
                                "resolutiondate": "2026-03-17T12:00:00Z",
                            },
                        },
                    ]
                }
            if "/search?" in url:
                return {
                    "issues": [
                        {
                            "key": "SYN-77",
                            "fields": {
                                "issuetype": {"name": "Bug"},
                                "status": {"statusCategory": {"key": "done"}},
                                "issuelinks": [
                                    {
                                        "outwardIssue": {
                                            "key": "SYN-2",
                                        }
                                    }
                                ],
                            },
                        },
                        {
                            "key": "SYN-78",
                            "fields": {
                                "issuetype": {"name": "Bug"},
                                "status": {"statusCategory": {"key": "done"}},
                                "issuelinks": [
                                    {
                                        "outwardIssue": {
                                            "key": "SYN-1",
                                        }
                                    }
                                ],
                            },
                        },
                    ]
                }
            raise AssertionError(f"Unexpected URL: {url}")

        commit_rows = [
            {
                "sha": "abc123",
                "author": "Dev A",
                "date": "2026-03-08T09:00:00Z",
                "issue_ids": ["SYN-1"],
                "ai_lines": 5,
                "total_added_lines": 100,
                "pr": {
                    "number": 1,
                    "created_at": "2026-03-08T12:00:00Z",
                    "merged_at": "2026-03-10T18:00:00Z",
                },
            },
            {
                "sha": "def456",
                "author": "Dev A",
                "date": "2026-03-15T09:00:00Z",
                "issue_ids": ["SYN-2"],
                "ai_lines": 40,
                "total_added_lines": 80,
                "pr": {
                    "number": 2,
                    "created_at": "2026-03-15T13:00:00Z",
                    "merged_at": "2026-03-17T12:00:00Z",
                },
            },
            {
                "sha": "ghi789",
                "author": "Dev B",
                "date": "2026-03-15T11:00:00Z",
                "issue_ids": ["SYN-3"],
                "ai_lines": 20,
                "total_added_lines": 40,
                "pr": {
                    "number": 3,
                    "created_at": "2026-03-15T14:00:00Z",
                    "merged_at": "2026-03-17T12:00:00Z",
                },
            },
        ]
        payload = build_jira_roi_payload(
            repo_id="example_demo_repo",
            project_key="SYN",
            base_url="https://jira.example.com",
            email="demo@example.com",
            api_token="secret",
            commit_rows=commit_rows,
            request_json=_fake_request,
        )
        self.assertIsNotNone(payload)
        rows = payload["rows"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["baseline"], True)
        self.assertEqual(rows[1]["tier"], "high")
        self.assertGreater(rows[1]["stories_per_developer"], rows[0]["stories_per_developer"])
        self.assertGreater(rows[1]["ai_commit_density_pct"], rows[0]["ai_commit_density_pct"])
        self.assertIn("tiers", payload["summary"])
        self.assertEqual(payload["summary"]["source"], "jira")
        defect = payload["summary"]["defect_correlation"]
        self.assertIsNotNone(defect)
        self.assertEqual(defect["sample_size"], 2)
        self.assertEqual(defect["ai_defects"], 1)
        self.assertEqual(defect["human_defects"], 1)
        self.assertEqual(defect["status"], "Insufficient linked bug sample")
