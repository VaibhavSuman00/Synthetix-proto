import unittest

from utils.stage_critic import build_stage_critique_package, stage_critic_enabled, stage_critic_rubric


class StageCriticTest(unittest.TestCase):
    def test_stage_support_and_rubric_metadata(self):
        self.assertTrue(stage_critic_enabled(1))
        self.assertTrue(stage_critic_enabled(2))
        self.assertTrue(stage_critic_enabled(3))
        self.assertTrue(stage_critic_enabled(5))
        rubric = stage_critic_rubric(2)
        self.assertEqual(rubric["rubric_id"], "critic-planning-v1")
        self.assertEqual(stage_critic_rubric(3)["rubric_id"], "critic-architect-v1")

    def test_stage_critic_flags_missing_quality_and_open_questions(self):
        critique = build_stage_critique_package(
            run_id="run-1",
            stage=1,
            agent_name="Analyst Agent",
            output={
                "requirements_pack": {"acceptance_criteria": [{"id": "AC-1"}]},
                "quality_gates": [{"name": "traceability", "status": "WARN"}],
                "open_questions": ["Confirm reporting scope"],
            },
            summary="Analyst output generated.",
            logs=["stage complete"],
            evidence=[{"id": "ev_1", "kind": "artifact", "label": "requirements_pack", "ref": "requirements_pack"}],
            prior_critiques=[],
        )
        self.assertEqual(critique["artifactType"], "BRD")
        self.assertEqual(critique["route"], "HITL_REVIEW")
        self.assertTrue(critique["gaps"])
        validator_ids = {row["validatorId"] for row in critique["validatorResults"]}
        self.assertIn("quality_gate_alignment", validator_ids)
        self.assertIn("open_issue_pressure", validator_ids)

    def test_stage_critic_passes_when_output_is_grounded_and_complete(self):
        critique = build_stage_critique_package(
            run_id="run-2",
            stage=5,
            agent_name="Developer Agent",
            output={
                "implementations": [{"component_name": "payments", "files": [{"path": "app.py"}]}],
                "quality_gates": [{"name": "buildability", "status": "PASS"}],
            },
            summary="Developer implementation bundle created.",
            logs=["implementation complete", "tests queued"],
            evidence=[
                {"id": "ev_1", "kind": "artifact", "label": "implementation", "ref": "developer_output"},
                {"id": "ev_2", "kind": "stage_log", "label": "stage log", "ref": "implementation complete"},
                {"id": "ev_3", "kind": "context_ref", "label": "context", "ref": "repo@sha"},
            ],
            prior_critiques=[],
        )
        self.assertEqual(critique["artifactType"], "CodeOutput")
        self.assertEqual(critique["verdict"], "PASS")
        self.assertEqual(critique["route"], "PASS")
        self.assertGreaterEqual(critique["score"]["overall"], 80)

    def test_stage_one_critic_fails_when_requirement_floor_and_acceptance_coverage_regress(self):
        critique = build_stage_critique_package(
            run_id="run-3",
            stage=1,
            agent_name="Analyst Agent",
            output={
                "functional_requirements": [
                    {"id": "FR-001", "acceptance_criteria": ["a", "b"]},
                    {"id": "FR-002", "acceptance_criteria": ["a", "b", "c"]},
                    {"id": "FR-003", "acceptance_criteria": ["a", "b", "c"]},
                    {"id": "FR-004", "acceptance_criteria": ["a", "b", "c"]},
                    {"id": "FR-005", "acceptance_criteria": ["a", "b", "c"]},
                    {"id": "FR-006", "acceptance_criteria": ["a", "b", "c"]},
                ],
                "non_functional_requirements": [
                    {"id": "NFR-001", "acceptance_criteria": ["a", "b", "c"]},
                    {"id": "NFR-002", "acceptance_criteria": ["a", "b"]},
                    {"id": "NFR-003", "acceptance_criteria": ["a", "b", "c"]},
                    {"id": "NFR-004", "acceptance_criteria": ["a", "b", "c"]},
                ],
                "requirements_pack": {"acceptance_criteria": [{"id": "AC-1"}]},
                "quality_gates": [{"name": "traceability", "status": "PASS"}],
            },
            summary="Analyst output generated.",
            logs=["stage complete"],
            evidence=[
                {"id": "ev_1", "kind": "artifact", "label": "requirements_pack", "ref": "requirements_pack"},
                {"id": "ev_2", "kind": "stage_log", "label": "stage log", "ref": "stage complete"},
                {"id": "ev_3", "kind": "context_ref", "label": "context", "ref": "repo@sha"},
            ],
            prior_critiques=[],
        )
        validator_by_id = {row["validatorId"]: row for row in critique["validatorResults"]}
        self.assertEqual(validator_by_id["analyst_requirement_floor"]["status"], "FAIL")
        self.assertEqual(validator_by_id["analyst_acceptance_coverage"]["status"], "FAIL")
        self.assertEqual(critique["verdict"], "FAIL")
        self.assertIn("minimums are 8 and 5", " ".join(critique["correctionInstructions"]))


if __name__ == "__main__":
    unittest.main()
