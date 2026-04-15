import unittest
from unittest.mock import Mock

from agents.architect import ArchitectAgent
from agents.planning import PLANNING_OUTPUT_SCHEMA, PlanningAgent
from utils.llm import LLMResponse


class PlanningAgentTests(unittest.TestCase):
    def _state(self):
        return {
            "run_id": "run_plan_001",
            "analyst_output": {
                "project_name": "Claims Modernization",
                "executive_summary": "Modernize the claims intake and review workflow.",
                "functional_requirements": [
                    {
                        "id": "FR-001",
                        "title": "Capture claim intake",
                        "description": "Users can submit new claims with required metadata and attachments.",
                        "priority": "P0",
                        "acceptance_criteria": [
                            "Users can create a new claim.",
                            "Attachments are validated before submission.",
                            "Submission creates an auditable intake record.",
                        ],
                    },
                    {
                        "id": "FR-002",
                        "title": "Route claims for review",
                        "description": "Claims are assigned to the correct reviewer queue.",
                        "priority": "P1",
                        "acceptance_criteria": [
                            "Queue assignment follows rules.",
                            "Reviewers can see assigned claims.",
                            "Queue changes are visible in history.",
                        ],
                    },
                ],
                "open_questions": ["Confirm whether fraud review stays in sprint 1."],
                "risks": [{"risk_id": "R-001", "severity": "high", "title": "Legacy attachment handling is unclear"}],
                "requirements_pack": {
                    "capability_mapping": {
                        "primary_capabilities": [
                            {"service_domain": "Claims Intake", "rationale": "Owns intake creation and attachments"},
                            {"service_domain": "Claims Review", "rationale": "Owns reviewer assignment and queue visibility"},
                        ]
                    }
                },
            },
        }

    def test_planning_agent_outputs_epics_stories_and_sprints(self):
        result = PlanningAgent(Mock()).run(self._state())

        self.assertIn(result.status, {"success", "warning"})
        self.assertTrue(result.output.get("epics"))
        self.assertTrue(result.output.get("stories"))
        sprint_plan = result.output.get("sprint_plan", {})
        self.assertTrue(sprint_plan.get("sprints"))
        first_sprint = sprint_plan["sprints"][0]
        self.assertEqual(first_sprint.get("hitl_gate", {}).get("status"), "PENDING")

    def test_deterministic_sprint_goals_are_story_scoped_not_template_boilerplate(self):
        result = PlanningAgent(Mock()).run(self._state())
        sprint_plan = result.output.get("sprint_plan", {})
        sprints = sprint_plan.get("sprints", [])
        self.assertTrue(sprints)
        later_goals = [str(row.get("goal") or "") for row in sprints[1:]]
        self.assertTrue(all("API Platform" not in goal for goal in later_goals))
        if later_goals:
            self.assertTrue(any("Deliver " in goal or "Advance the " in goal for goal in later_goals))

    def test_stories_round_trip_their_sprint_assignments_and_linear_cycles(self):
        result = PlanningAgent(Mock()).run(self._state())
        output = result.output
        stories = output.get("stories", [])
        self.assertTrue(stories)
        self.assertTrue(all(story.get("sprint_assignment") for story in stories))
        sprint_story_ids = {
            story_id
            for sprint in output.get("sprint_plan", {}).get("sprints", [])
            for story_id in sprint.get("story_ids", [])
        }
        issue_cycle_map = {
            row.get("issue_id"): row.get("cycle_id")
            for row in output.get("linear_payload", {}).get("issues", [])
        }
        self.assertEqual(set(issue_cycle_map), sprint_story_ids)
        cycles = output.get("linear_payload", {}).get("cycles", [])
        self.assertTrue(cycles)
        self.assertTrue(all("issue_ids" in cycle for cycle in cycles))

    def test_architect_uses_planning_context_when_present(self):
        planning_output = PlanningAgent(Mock()).run(self._state()).output
        state = self._state()
        state["planning_output"] = planning_output

        message = ArchitectAgent(Mock()).build_user_message(state)

        self.assertIn("APPROVED PLANNING CONTEXT", message)
        self.assertIn("Sprint 1", message)

    def test_planning_agent_uses_json_schema_invoke_path(self):
        llm = Mock()
        llm.config.get_model.return_value = "gpt-5"
        llm.config.provider = "openai"
        llm.invoke_with_json_schema.return_value = LLMResponse(
            content='{"schema_version":"1.1","engagement_id":"eng-1","generated_at":"2026-03-21T00:00:00Z","metadata":{"project_name":"Claims Modernization","source_stage":1,"epic_count":1,"story_count":1,"sprint_count":1,"open_question_count":0,"risk_count":0,"planning_mode":"core_planning_agent"},"epics":[{"epic_id":"EPIC-001","title":"Claims","story_ids":["STORY-001"]}],"stories":[{"story_id":"STORY-001","epic_id":"EPIC-001","title":"Claims intake","description":"Deliver claims intake","acceptance_criteria":["Claims intake works"],"priority":"P0","story_points":8,"source_requirement_ids":["FR-001"],"dependencies":[],"risk_flags":[],"confidence":"HIGH","labels":["synthetix","planning"]}],"sprint_plan":{"planning_horizon":"initial","cadence":"2wk_sprints","selected_sprint_id":"SPRINT-01","sprints":[{"sprint_id":"SPRINT-01","name":"Sprint 1","goal":"Deliver claims intake","story_ids":["STORY-001"],"epic_ids":["EPIC-001"],"total_story_points":8,"capacity_story_points":24,"duration_weeks":2,"dependency_sprint_ids":[],"confidence":"HIGH","hitl_gate":{"status":"PENDING","decision":null,"decided_by":null,"decided_at":null,"reviewer_notes":null}}]},"linear_payload":{"workspace_key":"demo","visibility_labels":["synthetix"],"projects":[],"issues":[],"cycles":[]}}',
            model="gpt-5",
            provider="openai",
            input_tokens=10,
            output_tokens=20,
            latency_ms=12.0,
        )

        result = PlanningAgent(llm).run(self._state())

        self.assertEqual(result.status, "success")
        llm.invoke_with_json_schema.assert_called_once()
        _, kwargs = llm.invoke_with_json_schema.call_args
        self.assertEqual(kwargs["schema_name"], "planning_agent_output")
        self.assertEqual(kwargs["schema"], PLANNING_OUTPUT_SCHEMA)
        self.assertEqual(result.output["sprint_plan"]["selected_sprint_id"], "SPRINT-01")

    def test_existing_engagement_context_preserves_grounded_plan_and_skips_regeneration(self):
        state = self._state()
        state["planning_output"] = {
            "artifact_type": "planning_agent_output_v1",
            "schema_version": "1.1",
            "engagement_id": "run_plan_001",
            "generated_at": "2026-03-22T00:00:00Z",
            "metadata": {"project_name": "Claims Modernization"},
            "epics": [
                {
                    "epic_id": "EPIC-001",
                    "title": "API Platform",
                    "summary": "Old generic summary",
                    "goal": "Old generic goal",
                    "story_ids": ["STORY-007", "STORY-010", "STORY-004", "STORY-012"],
                    "source_requirement_ids": ["FR-007", "FR-010", "FR-004", "FR-012"],
                    "confidence": "MEDIUM",
                }
            ],
            "stories": [
                {
                    "story_id": "STORY-007",
                    "epic_id": "EPIC-001",
                    "title": "Check Balance Inquiry (frmcheckbalance Parity)",
                    "description": "Grounded banking story.",
                    "acceptance_criteria": ["Parity preserved."],
                    "priority": "P0",
                    "story_points": 8,
                    "source_requirement_ids": ["FR-007"],
                    "dependencies": [],
                    "risk_flags": ["MEDIUM"],
                    "confidence": "MEDIUM",
                    "labels": ["synthetix", "planning"],
                },
                {
                    "story_id": "STORY-010",
                    "epic_id": "EPIC-001",
                    "title": "Data Access Modernization with Behavioral Parity",
                    "description": "Grounded banking story.",
                    "acceptance_criteria": ["Queries modernized."],
                    "priority": "P0",
                    "story_points": 8,
                    "source_requirement_ids": ["FR-010"],
                    "dependencies": [],
                    "risk_flags": ["MEDIUM"],
                    "confidence": "MEDIUM",
                    "labels": ["synthetix", "planning"],
                },
                {
                    "story_id": "STORY-004",
                    "epic_id": "EPIC-001",
                    "title": "Deposit Capture and Balance Posting (frmdeposit)",
                    "description": "Grounded banking story.",
                    "acceptance_criteria": ["Deposit works."],
                    "priority": "P0",
                    "story_points": 8,
                    "source_requirement_ids": ["FR-004"],
                    "dependencies": [],
                    "risk_flags": ["MEDIUM"],
                    "confidence": "MEDIUM",
                    "labels": ["synthetix", "planning"],
                },
                {
                    "story_id": "STORY-012",
                    "epic_id": "EPIC-001",
                    "title": "Local Docker Deployment for Services and UI",
                    "description": "Grounded banking story.",
                    "acceptance_criteria": ["Docker works."],
                    "priority": "P1",
                    "story_points": 8,
                    "source_requirement_ids": ["FR-012"],
                    "dependencies": [],
                    "risk_flags": ["MEDIUM"],
                    "confidence": "HIGH",
                    "labels": ["synthetix", "planning"],
                },
                {
                    "story_id": "STORY-002",
                    "epic_id": "EPIC-001",
                    "title": "User Authentication Flow (frmLogin1 Parity)",
                    "description": "Grounded banking story.",
                    "acceptance_criteria": ["Login works."],
                    "priority": "P1",
                    "story_points": 8,
                    "source_requirement_ids": ["FR-002"],
                    "dependencies": [],
                    "risk_flags": ["MEDIUM"],
                    "confidence": "HIGH",
                    "labels": ["synthetix", "planning"],
                },
            ],
            "sprint_plan": {
                "planning_horizon": "8 weeks",
                "cadence": "2wk_sprints",
                "selected_sprint_id": "SPRINT-01",
                "sprints": [
                    {
                        "sprint_id": "SPRINT-01",
                        "name": "Sprint 1",
                        "goal": "Resolve blocker-driven scope and prepare architecture-ready delivery slices.",
                        "story_ids": ["STORY-007", "STORY-010", "STORY-004"],
                        "epic_ids": ["EPIC-001"],
                        "total_story_points": 24,
                        "capacity_story_points": 24,
                        "duration_weeks": 2,
                        "dependency_sprint_ids": [],
                        "confidence": "MEDIUM",
                        "hitl_gate": {"status": "APPROVED", "decision": "GO", "decided_by": "human-reviewer", "decided_at": "2026-03-22T00:00:00Z", "reviewer_notes": None},
                    },
                    {
                        "sprint_id": "SPRINT-02",
                        "name": "Sprint 2",
                        "goal": "Execute the next approved delivery slice for API Platform.",
                        "story_ids": ["STORY-012", "STORY-002"],
                        "epic_ids": ["EPIC-001"],
                        "total_story_points": 16,
                        "capacity_story_points": 24,
                        "duration_weeks": 2,
                        "dependency_sprint_ids": ["SPRINT-01"],
                        "confidence": "HIGH",
                        "hitl_gate": {"status": "PENDING", "decision": None, "decided_by": None, "decided_at": None, "reviewer_notes": None},
                    },
                ],
            },
            "linear_payload": {},
        }
        state["architect_handoff_package"] = {
            "planning_context": {
                "artifact_type": "sprint_context_package_v1",
                "schema_version": "1.0",
                "sprint_id": "SPRINT-01",
                "sprint_name": "Sprint 1",
                "goal": "Resolve blocker-driven scope and prepare architecture-ready delivery slices.",
                "story_count": 3,
                "total_story_points": 24,
                "stories": state["planning_output"]["stories"][:3],
                "hitl_gate": {"status": "APPROVED", "decision": "GO", "decided_by": "human-reviewer"},
            },
            "wbs": {
                "items": [
                    {"service": "TransactionService", "epic_name": "Transactional Core migration tranche"},
                    {"service": "AuthenticationService", "epic_name": "AuthenticationService migration tranche"},
                ]
            },
        }
        llm = Mock()

        result = PlanningAgent(llm).run(state)

        self.assertEqual(result.status, "success")
        self.assertIn("Check Balance Inquiry", result.output["stories"][0]["title"])
        self.assertNotIn("API Platform", result.output["sprint_plan"]["sprints"][1]["goal"])
        self.assertEqual(result.output["sprint_plan"]["sprints"][0]["hitl_gate"]["status"], "APPROVED")
        self.assertEqual(result.output["metadata"]["open_question_count"], 1)
        self.assertTrue(all(story.get("sprint_assignment") for story in result.output["stories"]))
        self.assertTrue(all("total_points" in sprint for sprint in result.output["sprint_plan"]["sprints"]))
        self.assertGreaterEqual(len(result.output["epics"]), 2)
        epic_titles = {row.get("title") for row in result.output["epics"]}
        self.assertIn("TransactionService Delivery", epic_titles)
        self.assertIn("AuthenticationService Delivery", epic_titles)
        self.assertTrue(all("story_count" in row and "total_points" in row for row in result.output["epics"]))
        self.assertTrue(all("service_domain" in row for row in result.output["epics"]))
        story_epic_ids = {row.get("epic_id") for row in result.output["stories"]}
        self.assertIn("EPIC-TRANSACTIONSERVICE", story_epic_ids)
        self.assertIn("EPIC-AUTHENTICATIONSERVICE", story_epic_ids)
        story_epic_map = {row.get("story_id"): row.get("epic_id") for row in result.output["stories"]}
        self.assertEqual(story_epic_map.get("STORY-007"), "EPIC-TRANSACTIONSERVICE")
        self.assertEqual(story_epic_map.get("STORY-002"), "EPIC-AUTHENTICATIONSERVICE")
        project_ids = {row.get("project_id") for row in result.output["linear_payload"]["issues"]}
        self.assertIn("EPIC-TRANSACTIONSERVICE", project_ids)
        self.assertIn("EPIC-AUTHENTICATIONSERVICE", project_ids)
        issue_project_map = {row.get("issue_id"): row.get("project_id") for row in result.output["linear_payload"]["issues"]}
        self.assertEqual(issue_project_map.get("STORY-007"), "EPIC-TRANSACTIONSERVICE")
        self.assertEqual(issue_project_map.get("STORY-002"), "EPIC-AUTHENTICATIONSERVICE")
        self.assertTrue(all("total_points" in row for row in result.output["linear_payload"]["projects"]))
        self.assertTrue(all("total_points" in row for row in result.output["linear_payload"]["cycles"]))
        llm.invoke_with_json_schema.assert_not_called()


if __name__ == "__main__":
    unittest.main()
