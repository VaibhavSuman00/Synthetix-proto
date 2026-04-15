from pathlib import Path
import shutil
import tempfile
import unittest

from estimations import EstimationStore, load_artifact_json
from estimations.service import DEFAULT_TEAM_MODEL_LIBRARY_PATH, build_brownfield_estimate


FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "estimation" / "v1"


class EstimationServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="synthetix-estimation-service-"))
        self.store = EstimationStore(self.temp_dir)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_build_brownfield_estimate_persists_schema_valid_artifacts(self):
        result = build_brownfield_estimate(
            chunk_manifest=load_artifact_json(FIXTURE_ROOT / "input" / "chunk_manifest.json"),
            risk_register=load_artifact_json(FIXTURE_ROOT / "input" / "risk_register.json"),
            traceability_scores=load_artifact_json(FIXTURE_ROOT / "input" / "traceability_scores.json"),
            business_need="Modernize the brownfield application while preserving required business capability.",
            store=self.store,
            run_id="run_123",
            estimate_id="estimate_test",
            team_model_library_path=DEFAULT_TEAM_MODEL_LIBRARY_PATH,
        )
        self.assertEqual(result.estimate_id, "estimate_test")
        self.assertTrue(result.paths.estimation_input_path.exists())
        self.assertTrue(result.paths.wbs_path.exists())
        self.assertTrue(result.paths.assumption_ledger_path.exists())
        self.assertTrue(result.paths.estimate_summary_path.exists())
        estimate = result.estimate_summary["estimate"]
        self.assertEqual(estimate["team_model_selected"], "HUMAN_ONLY")
        self.assertGreater(estimate["effort"]["total_hours"]["p50"], 500)
        self.assertGreater(estimate["timeline"]["total_weeks"]["p50"], 7)
        self.assertTrue(estimate["proposed_team"])
        self.assertTrue(estimate["workstreams"])
        self.assertTrue(estimate["summary_table"])
        self.assertGreaterEqual(estimate["team_size_fte"], 4.0)

    def test_build_brownfield_estimate_includes_planning_alignment_when_present(self):
        analysis_context = {
            "planning_context": {
                "sprint_id": "SPRINT-001",
                "sprint_name": "Sprint 1",
                "goal": "Deliver authenticated customer onboarding for the first sprint.",
                "story_count": 2,
                "total_story_points": 13,
                "stories": [
                    {
                        "story_id": "STORY-001",
                        "title": "Customer onboarding",
                        "description": "Support customer onboarding and account creation.",
                        "acceptance_criteria": ["Customer onboarding flow is available."],
                    }
                ],
            }
        }
        result = build_brownfield_estimate(
            chunk_manifest=load_artifact_json(FIXTURE_ROOT / "input" / "chunk_manifest.json"),
            risk_register=load_artifact_json(FIXTURE_ROOT / "input" / "risk_register.json"),
            traceability_scores=load_artifact_json(FIXTURE_ROOT / "input" / "traceability_scores.json"),
            business_need="",
            store=self.store,
            run_id="run_456",
            estimate_id="estimate_with_planning",
            team_model_library_path=DEFAULT_TEAM_MODEL_LIBRARY_PATH,
            analysis_context=analysis_context,
        )
        estimate = result.estimate_summary["estimate"]
        self.assertEqual(result.planning_context_used["sprint_name"], "Sprint 1")
        self.assertTrue(any("approved planning scope" in str(row).lower() for row in estimate["key_assumptions"]))
        first_phase_notes = estimate["summary_table"][0]["notes"]
        self.assertTrue(any("Sprint 1" in str(note) for note in first_phase_notes))


if __name__ == "__main__":
    unittest.main()
