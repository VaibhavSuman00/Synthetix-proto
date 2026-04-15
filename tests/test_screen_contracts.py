import json
from pathlib import Path
import unittest

import jsonschema

from utils.screen_contracts import (
    build_screen_contracts,
    build_ui_scaffold_contract,
    validate_screen_contract_json,
)


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_FIXTURE = ROOT / "contracts" / "examples" / "screen_contract.example.frmcustomer.v1.json"


class ScreenContractTest(unittest.TestCase):
    def test_example_fixture_validates_against_schema(self):
        payload = json.loads(EXAMPLE_FIXTURE.read_text(encoding="utf-8"))
        validate_screen_contract_json(payload)

    def test_invalid_contract_fails_with_actionable_path(self):
        payload = json.loads(EXAMPLE_FIXTURE.read_text(encoding="utf-8"))
        payload.pop("screen_id", None)
        with self.assertRaisesRegex(jsonschema.ValidationError, "screen_id"):
            validate_screen_contract_json(payload)

    def test_screen_contract_synthesis_from_analyst_artifacts(self):
        raw = {
            "form_dossier": {
                "dossiers": [
                    {
                        "dossier_id": "FORM-012",
                        "form_name": "frmcustomer",
                        "source_file": "Forms/frmcustomer.frm",
                        "purpose": "Maintain customer master data with behavior preserved from legacy form.",
                        "coverage_score": 0.93,
                        "confidence_score": 0.9,
                        "db_tables": ["tblcustomers", "tbladdress"],
                        "controls": [
                            "VB.TextBox:txtAccountNumber",
                            "VB.TextBox:txtFirstName",
                            "VB.TextBox:txtLastName",
                            "VB.CommandButton:cmdSave",
                            "VB.CommandButton:cmdCancel",
                        ],
                        "event_handlers": [
                            "frmcustomer::cmdSave_Click",
                            "frmcustomer::cmdCancel_Click",
                        ],
                    }
                ]
            }
        }
        traceability = {
            "mappings": [
                {
                    "source": {"module": "frmcustomer"},
                    "target": {"service": "CustomerService"},
                }
            ]
        }
        interface_contracts = [
            {
                "contract_id": "IC-CUST-01",
                "owner_component": "CustomerService",
                "name": "SaveCustomer",
                "method": "POST",
                "path": "/api/customers",
                "request_fields": [
                    {"name": "accountNumber", "required": True},
                    {"name": "firstName", "required": False},
                    {"name": "lastName", "required": True},
                ],
                "response_fields": [
                    {"name": "customerId"},
                    {"name": "status"},
                ],
            },
            {
                "contract_id": "IC-CUST-02",
                "owner_component": "CustomerService",
                "name": "GetCustomer",
                "method": "GET",
                "path": "/api/customers/{accountNumber}",
                "request_fields": [{"name": "accountNumber", "required": True}],
                "response_fields": [
                    {"name": "accountNumber"},
                    {"name": "firstName"},
                    {"name": "lastName"},
                ],
            },
        ]
        brownfield_context = {
            "regression_test_anchors": [
                {
                    "golden_flow_ref": "GF-CUSTOMER-SAVE",
                    "description": "frmcustomer save flow preserves legacy customer maintenance behavior.",
                    "source_module": "frmcustomer",
                    "target_service": "CustomerService",
                    "target_endpoint": "POST /api/customers",
                }
            ]
        }

        screen_contracts = build_screen_contracts(
            raw,
            traceability,
            interface_contracts=interface_contracts,
            brownfield_context=brownfield_context,
            system_name="LegacyBankVB6",
        )

        self.assertEqual(len(screen_contracts), 1)
        contract = screen_contracts[0]
        self.assertEqual(contract.get("screen_id"), "frmcustomer")
        self.assertEqual(contract.get("contract_schema_version"), "1.0.0")
        self.assertEqual(contract.get("data_context", {}).get("primary_entity"), "Customers")
        self.assertTrue(contract.get("fields"))
        self.assertTrue(contract.get("events"))
        self.assertEqual(contract.get("render_handoff", {}).get("visual_out_of_scope"), True)
        self.assertTrue(
            any(
                str(item.get("marker", "")).strip() == "UI_SCAFFOLD"
                for item in contract.get("render_handoff", {}).get("scaffold_annotations", [])
            )
        )
        self.assertTrue(contract.get("test_assets", {}).get("contract_tests"))
        self.assertTrue(contract.get("test_assets", {}).get("golden_flows"))
        validate_screen_contract_json(contract)

    def test_ui_scaffold_contract_conformance(self):
        payload = json.loads(EXAMPLE_FIXTURE.read_text(encoding="utf-8"))
        scaffold = build_ui_scaffold_contract(payload)
        self.assertEqual(scaffold.get("screen_id"), "frmcustomer")
        self.assertTrue(scaffold.get("route"))
        self.assertTrue(scaffold.get("target_view_path"))
        self.assertTrue(scaffold.get("state_model", {}).get("field_ids"))
        self.assertTrue(scaffold.get("validation_wiring"))
        self.assertTrue(scaffold.get("api_bindings"))
        self.assertTrue(scaffold.get("navigation_bindings", {}).get("opens"))
        self.assertEqual(scaffold.get("annotations"), ["UI_SCAFFOLD", "VISUAL_DESIGN_OUT_OF_SCOPE"])
        self.assertTrue(scaffold.get("accessibility", {}).get("keyboard_navigation"))

    def test_control_prefixes_drive_screen_contract_field_semantics(self):
        raw = {
            "form_dossier": {
                "dossiers": [
                    {
                        "dossier_id": "FORM-UI-01",
                        "form_name": "frmdeposit",
                        "source_file": "Forms/frmdeposit.frm",
                        "controls": [
                            "VB.OptionButton:optCash",
                            "VB.ComboBox:cboSex",
                            "VB.Label:lblBalance",
                            "MSComCtl2.DTPicker:dtpFromDate",
                            "VB.Frame:frame1",
                            "VB.Menu:mnuReports",
                        ],
                        "event_handlers": ["frmdeposit::cmdSave_Click"],
                    }
                ]
            }
        }
        traceability = {
            "mappings": [
                {
                    "source": {"module": "frmdeposit"},
                    "target": {"service": "TransactionService"},
                }
            ]
        }

        [contract] = build_screen_contracts(raw, traceability, interface_contracts=[], brownfield_context={})
        fields_by_id = {field["id"]: field for field in contract["fields"]}

        self.assertEqual(fields_by_id["optcash"]["control_type"], "radio")
        self.assertEqual(fields_by_id["cbosex"]["control_type"], "select")
        self.assertEqual(fields_by_id["lblbalance"]["control_type"], "output")
        self.assertEqual(fields_by_id["dtpfromdate"]["control_type"], "date")
        self.assertEqual(fields_by_id["frame1"]["control_type"], "fieldset")
        self.assertEqual(fields_by_id["mnureports"]["control_type"], "nav")
        self.assertEqual(fields_by_id["lblbalance"]["binding"]["direction"], "read")
        self.assertEqual(fields_by_id["mnureports"]["binding"]["direction"], "read")
        self.assertFalse(fields_by_id["lblbalance"]["validation"])
        self.assertFalse(fields_by_id["frame1"]["validation"])
        self.assertFalse(fields_by_id["mnureports"]["validation"])

    def test_lowercase_legacy_identifiers_are_humanized_in_validation_messages(self):
        raw = {
            "form_dossier": {
                "dossiers": [
                    {
                        "dossier_id": "FORM-UI-02",
                        "form_name": "frmdeposit",
                        "source_file": "Forms/frmdeposit.frm",
                        "controls": [
                            "VB.TextBox:txtbankname",
                            "VB.TextBox:txtsearchaccountno",
                        ],
                        "event_handlers": ["frmdeposit::cmdSave_Click"],
                    }
                ]
            }
        }
        traceability = {
            "mappings": [
                {
                    "source": {"module": "frmdeposit"},
                    "target": {"service": "TransactionService"},
                }
            ]
        }

        [contract] = build_screen_contracts(raw, traceability, interface_contracts=[], brownfield_context={})
        fields_by_id = {field["id"]: field for field in contract["fields"]}

        self.assertEqual(fields_by_id["txtbankname"]["label"], "Bank Name")
        self.assertEqual(fields_by_id["txtsearchaccountno"]["label"], "Search Account No")
        self.assertEqual(fields_by_id["txtbankname"]["validation"][0]["message"], "Bank Name is required.")
        self.assertEqual(
            fields_by_id["txtsearchaccountno"]["validation"][0]["message"],
            "Search Account No is required.",
        )


if __name__ == "__main__":
    unittest.main()
