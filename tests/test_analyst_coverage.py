import unittest
from unittest.mock import Mock

from agents.analyst import AnalystAgent
from utils.legacy_skills_core.vb6 import extract_vb6_signals


class AnalystCoverageTest(unittest.TestCase):
    def test_vb6_signal_extractor_recognizes_dsr_reports(self):
        text = "VERSION 5.00\nBegin VB.DataReport rptDaily\nEnd\n"
        signals = extract_vb6_signals("Reports/rptDaily.dsr", text)
        self.assertEqual(signals.get("vb6_file_type"), "report_definition")

    def test_loc_breakdown_tracks_reports_and_data_environment_files(self):
        agent = AnalystAgent(Mock())
        metrics = agent._compute_bundle_loc_metrics(
            {
                "Bank/frmCustomer.frm": "a\nb\nc\n",
                "Bank/Mdl.bas": "a\nb\n",
                "Bank/Customer.cls": "a\n",
                "Bank/rptDaily.dsr": "a\nb\nc\nd\n",
                "Bank/DataEnv.dca": "a\nb\nc\n",
            }
        )
        breakdown = agent._loc_breakdown_from_metrics(metrics)
        self.assertEqual(breakdown["form_loc"], 3)
        self.assertEqual(breakdown["module_loc"], 2)
        self.assertEqual(breakdown["class_loc"], 1)
        self.assertEqual(breakdown["report_loc"], 4)
        self.assertEqual(breakdown["data_env_loc"], 3)
        self.assertEqual(breakdown["coupling_loc"], 5)
        self.assertEqual(breakdown["estimation_loc"], 13)

    def test_globals_hard_gate_fails_when_mdl_module_has_no_globals(self):
        agent = AnalystAgent(Mock())
        finalized = {
            "legacy_code_inventory": {
                "bas_module_summary": {
                    "module_count": 1,
                    "modules": ["BankApp1/Mdl.bas"],
                },
                "module_global_declarations": [],
            },
            "quality_gates": [],
        }
        reason = agent._append_vb6_inventory_hard_gates(finalized)
        self.assertIn("Analyst HALT", reason)
        gates = finalized.get("quality_gates", [])
        self.assertTrue(any(row.get("name") == "vb6_globals_inventory_extracted" and row.get("status") == "FAIL" for row in gates))

    def test_globals_hard_gate_allows_extracted_globals(self):
        agent = AnalystAgent(Mock())
        finalized = {
            "legacy_code_inventory": {
                "bas_module_summary": {
                    "module_count": 1,
                    "modules": ["BankApp1/Mdl.bas"],
                },
                "module_global_declarations": [{"symbol": "gCurrentBalance"}],
            },
            "quality_gates": [],
        }
        reason = agent._append_vb6_inventory_hard_gates(finalized)
        self.assertEqual(reason, "")
        self.assertFalse(finalized.get("quality_gates"))


if __name__ == "__main__":
    unittest.main()
