import unittest
from unittest.mock import Mock
from tempfile import TemporaryDirectory

from agents.architect import ArchitectAgent
from tests.test_architect_handoff import ArchitectHandoffPackageTest
from utils.run_store import PipelineRunStore, _compact_pipeline_state


class RunStoreCompactionTest(unittest.TestCase):
    def test_compaction_summarizes_architect_output_instead_of_storing_full_hld_payload(self):
        state = ArchitectHandoffPackageTest()._state()
        normalized = ArchitectAgent(Mock())._normalize_output({"legacy_system": {}}, state)
        pipeline_state = {
            "run_id": "run_compact",
            "workflow_state": "ARCHITECTING",
            "integration_context": {"project_state_mode": "brownfield"},
            "architect_output": {
                "architect_package": normalized.get("architect_package", {}),
                "architect_handoff_package": normalized.get("architect_handoff_package", {}),
            },
        }

        compact = _compact_pipeline_state(pipeline_state)

        self.assertEqual(compact.get("run_id"), "run_compact")
        self.assertEqual(compact.get("integration_context"), {"project_state_mode": "brownfield"})
        self.assertIn("architect_output_summary", compact)
        self.assertNotIn("architect_output", compact)
        summary_keys = set(compact.get("architect_output_summary", {}).get("keys", []))
        self.assertIn("architect_package", summary_keys)
        self.assertIn("architect_handoff_package", summary_keys)

    def test_compaction_preserves_queued_request_for_worker_resume(self):
        queued_request = {
            "objectives": "Modernize login flow",
            "integration_context": {
                "project_state_mode": "brownfield",
                "brownfield": {"repo_url": "https://github.com/example/repo"},
            },
            "config_summary": {"provider": "openai", "model": "gpt-5"},
        }
        pipeline_state = {
            "run_id": "run_queued",
            "workflow_state": "QUEUED",
            "queued_request": queued_request,
        }

        compact = _compact_pipeline_state(pipeline_state)

        self.assertEqual(compact.get("queued_request"), queued_request)

    def test_compaction_preserves_context_gate_snapshot_for_sil_resume(self):
        pipeline_state = {
            "run_id": "run_sil_snapshot",
            "sil_ready": True,
            "system_context_model": {"version": "scm-v1", "nodes": [{"id": "svc-auth"}]},
            "convention_profile": {"version": "cp-v1", "rules": [{"id": "rule-1"}]},
            "health_assessment": {"version": "ha-v1", "summary": {"status": "healthy"}},
            "remediation_backlog": [],
            "context_vault_ref": {"version_id": "ctx-v1", "vault_path": "/tmp/context"},
            "context_bundle": {"bundle_id": "bundle-1"},
            "context_contracts": {"system_context_model": {"id": "scm-contract"}},
            "context_contract_validation": {"is_valid": True},
        }

        compact = _compact_pipeline_state(pipeline_state)

        self.assertNotIn("system_context_model", compact)
        snapshot = compact.get("context_gate_snapshot", {})
        self.assertTrue(snapshot.get("sil_ready"))
        self.assertEqual(snapshot.get("system_context_model", {}).get("version"), "scm-v1")
        self.assertEqual(snapshot.get("context_bundle", {}).get("bundle_id"), "bundle-1")
        self.assertEqual(snapshot.get("context_vault_ref", {}).get("version_id"), "ctx-v1")

    def test_create_run_override_preserves_existing_queued_state(self):
        with TemporaryDirectory() as tmpdir:
            store = PipelineRunStore(tmpdir)
            run_id = store.create_run(
                "Modernize login flow",
                {"provider": "openai", "model": "gpt-5"},
                run_id="run_existing",
                initial_status="queued",
            )
            store.finalize_run(
                run_id,
                status="queued",
                pipeline_state={
                    "workflow_state": "QUEUED",
                    "queued_request": {"objectives": "Modernize login flow"},
                    "integration_context": {"project_state_mode": "brownfield"},
                },
                stage_status={1: "pending"},
                progress_logs=["queued"],
            )

            recreated = store.create_run(
                "",
                {},
                run_id=run_id,
                initial_status="running",
            )

            self.assertEqual(recreated, run_id)
            preserved = store.load_run(run_id)
            self.assertEqual(preserved.get("pipeline_status"), "queued")
            self.assertEqual(
                preserved.get("pipeline_state", {}).get("queued_request"),
                {"objectives": "Modernize login flow"},
            )
            meta = store.load_meta(run_id)
            self.assertEqual(meta.get("business_objectives"), "Modernize login flow")


if __name__ == "__main__":
    unittest.main()
