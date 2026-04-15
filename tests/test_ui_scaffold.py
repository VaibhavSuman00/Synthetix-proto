import json
from pathlib import Path
import unittest

from utils.screen_contracts import build_ui_scaffold_contract
from utils.ui_scaffold import build_ui_scaffold_package, validate_ui_scaffold_package


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_FIXTURE = ROOT / "contracts" / "examples" / "screen_contract.example.frmcustomer.v1.json"


class UiScaffoldPackageTest(unittest.TestCase):
    def test_ui_scaffold_package_builds_from_screen_contract(self):
        screen_contract = json.loads(EXAMPLE_FIXTURE.read_text(encoding="utf-8"))
        ui_scaffold_contract = build_ui_scaffold_contract(screen_contract)
        package = build_ui_scaffold_package(screen_contract, ui_scaffold_contract)

        self.assertEqual(package.get("artifact_type"), "ui_scaffold_package_v1")
        self.assertEqual(package.get("screen_id"), "frmcustomer")
        self.assertTrue(package.get("route"))
        self.assertTrue(package.get("target_view_path"))
        self.assertTrue(package.get("state_model", {}).get("field_ids"))
        self.assertTrue(package.get("validation_map"))
        self.assertTrue(package.get("event_wiring"))
        self.assertTrue(package.get("api_binding_map"))
        self.assertEqual(package.get("annotations"), ["UI_SCAFFOLD", "VISUAL_DESIGN_OUT_OF_SCOPE"])
        self.assertTrue(any(str(row.get("path", "")).endswith(".ui_scaffold_package.json") for row in package.get("files", [])))

        validate_ui_scaffold_package(package)


if __name__ == "__main__":
    unittest.main()
