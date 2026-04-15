import unittest
from unittest.mock import Mock

from agents.architect import ArchitectAgent
from agents.developer import DeveloperAgent, DeveloperSubAgent
from agents.ui_scaffold import UIScaffoldAgent
from utils.developer_templates import (
    build_deterministic_ui_developer_artifact,
    build_deterministic_ui_scaffold_artifact,
)
from utils.llm import LLMProvider, PipelineConfig
from utils.render_profiles import load_default_render_profile, render_profile_css_asset
from utils.screen_contracts import build_ui_scaffold_contract
from utils.team_store import PREMADE_AGENTS
from orchestrator.pipeline import AGENT_SEQUENCE
from tests.test_architect_handoff import ArchitectHandoffPackageTest


class UIScaffoldAgentTest(unittest.TestCase):
    @staticmethod
    def _render_profile_asset_name() -> str:
        asset = render_profile_css_asset(load_default_render_profile())
        if asset:
            return asset[0]
        return "synthetix-ui.css"

    def _synthetic_screen_contract(self, screen_id: str = "frmdeposit") -> dict:
        return {
            "contract_schema_version": "1.0.0",
            "contract_version": "1.0.0",
            "screen_id": screen_id,
            "screen_name": "Deposit Screen",
            "status": "candidate",
            "legacy_origin": {"system_name": "VB6", "artifact_type": "form", "artifact_id": screen_id},
            "source_refs": [{"id": "SRC-1", "type": "legacy_form", "ref": screen_id}],
            "traceability": {"source_ref_ids": ["SRC-1"], "trace_gaps": []},
            "fidelity": {"level": "medium", "confidence_score": 0.72, "review_required": True},
            "risk": {
                "business_criticality": "high",
                "regulatory_sensitivity": "high",
                "operational_impact": "medium",
                "hitl_gate": "review_required",
            },
            "structure": {
                "sections": [
                    {
                        "id": "sec_main",
                        "label": "Deposit",
                        "order": 1,
                        "field_ids": [
                            "label2",
                            "lblaccount",
                            "lblfirst",
                            "lblfirstname",
                            "txtdateoftransaction",
                            "txtaccountno",
                            "cboSex",
                            "dtpfromdate",
                            "optcash",
                            "optcheque",
                            "frame1",
                            "mnureports",
                        ],
                    }
                ],
                "actions": [
                    {"id": "action_save", "label": "Save", "kind": "primary", "placement": "footer", "event_id": "evt_save"},
                    {"id": "action_cancel", "label": "Cancel", "kind": "secondary", "placement": "footer", "event_id": "evt_cancel"},
                ],
            },
            "fields": [
                {
                    "id": "label2",
                    "label": "label2",
                    "control_type": "output",
                    "data_type": "string",
                    "required": False,
                    "binding": {"path": "label2", "direction": "read"},
                    "validation": [],
                },
                {
                    "id": "lblaccount",
                    "label": "lblaccount",
                    "control_type": "output",
                    "data_type": "identifier",
                    "required": False,
                    "binding": {"path": "accountNo", "direction": "read"},
                    "validation": [],
                },
                {
                    "id": "lblfirst",
                    "label": "lblfirst",
                    "control_type": "output",
                    "data_type": "string",
                    "required": False,
                    "binding": {"path": "first", "direction": "read"},
                    "validation": [],
                },
                {
                    "id": "lblfirstname",
                    "label": "lblfirstname",
                    "control_type": "output",
                    "data_type": "string",
                    "required": False,
                    "binding": {"path": "firstName", "direction": "read"},
                    "validation": [],
                },
                {
                    "id": "txtdateoftransaction",
                    "label": "txtdateoftransaction",
                    "control_type": "text",
                    "data_type": "date",
                    "required": False,
                    "binding": {"path": "dateOfTransaction", "direction": "read_write"},
                    "validation": [],
                },
                {
                    "id": "txtaccountno",
                    "label": "txtaccountno",
                    "control_type": "text",
                    "data_type": "identifier",
                    "required": True,
                    "binding": {"path": "accountNo", "direction": "read_write"},
                    "validation": [{"id": "VR-account-required", "kind": "required"}],
                },
                {
                    "id": "cboSex",
                    "label": "cboSex",
                    "control_type": "select",
                    "data_type": "string",
                    "required": False,
                    "binding": {"path": "sex", "direction": "read_write"},
                    "validation": [],
                },
                {
                    "id": "dtpfromdate",
                    "label": "dtpfromdate",
                    "control_type": "date",
                    "data_type": "date",
                    "required": False,
                    "binding": {"path": "fromDate", "direction": "read_write"},
                    "validation": [],
                },
                {
                    "id": "optcash",
                    "label": "optcash",
                    "control_type": "radio",
                    "data_type": "boolean",
                    "required": False,
                    "binding": {"path": "paymentMode", "direction": "read_write"},
                    "validation": [],
                },
                {
                    "id": "optcheque",
                    "label": "optcheque",
                    "control_type": "radio",
                    "data_type": "boolean",
                    "required": False,
                    "binding": {"path": "paymentMode", "direction": "read_write"},
                    "validation": [],
                },
                {
                    "id": "frame1",
                    "label": "frame1",
                    "control_type": "fieldset",
                    "data_type": "string",
                    "required": False,
                    "binding": {"path": "frame1", "direction": "read"},
                    "validation": [],
                },
                {
                    "id": "mnureports",
                    "label": "mnureports",
                    "control_type": "nav",
                    "data_type": "string",
                    "required": False,
                    "binding": {"path": "reports", "direction": "read"},
                    "validation": [],
                },
            ],
            "events": [
                {
                    "id": "evt_save",
                    "name": "Save",
                    "trigger": {"source_element_id": "action_save", "event_type": "on_click"},
                    "steps": [
                        {"order": 1, "kind": "validate"},
                        {"order": 2, "kind": "call_api", "target": "POST /transactions/deposit"},
                        {"order": 3, "kind": "navigate", "target": "list"},
                    ],
                    "success_messages": [{"text": "Saved"}],
                },
                {
                    "id": "evt_cancel",
                    "name": "Cancel",
                    "trigger": {"source_element_id": "action_cancel", "event_type": "on_click"},
                    "steps": [{"order": 1, "kind": "navigate", "target": "previous"}],
                },
            ],
            "navigation": {"default_route": f"/ui/{screen_id}", "opens": [], "opened_by": []},
            "accessibility": {"keyboard_navigation": True, "label_association": True, "tab_order_defined": True},
            "test_assets": {"contract_tests": ["screen_contract_schema_validation"]},
        }

    def _synthetic_handoff(self, *screen_contracts: dict) -> dict:
        return {
            "component_name": "CustomerPortal",
            "screen_contracts": list(screen_contracts),
            "ui_scaffold_contracts": [build_ui_scaffold_contract(contract) for contract in screen_contracts],
        }

    def _normalized_state(self) -> dict:
        state = ArchitectHandoffPackageTest()._state()
        architect_output = ArchitectAgent(Mock())._normalize_output(
            {
                "architecture_name": "",
                "pattern": "",
                "overview": "",
                "services": [],
                "legacy_system": {
                    "current_logic_summary": "Legacy VB6 workflow.",
                    "key_logic_steps": ["Login", "Customer menu", "Transaction processing"],
                },
            },
            state,
        )
        state["architect_output"] = architect_output
        state["architect_handoff_package"] = architect_output["architect_handoff_package"]
        return state

    def test_pipeline_sequence_includes_ui_scaffold_stage_before_developer(self):
        self.assertEqual(AGENT_SEQUENCE[3][0].__name__, "UIScaffoldAgent")
        self.assertEqual(AGENT_SEQUENCE[3][1], "ui_scaffold_output")
        self.assertEqual(AGENT_SEQUENCE[4][0].__name__, "DeveloperAgent")

    def test_ui_scaffold_agent_generates_frontend_scaffolds(self):
        state = self._normalized_state()
        result = UIScaffoldAgent(Mock()).run(state)

        self.assertEqual(result.status, "success")
        self.assertGreaterEqual(result.output.get("total_components", 0), 1)
        self.assertGreaterEqual(result.output.get("total_screens", 0), 1)
        implementations = result.output.get("implementations", [])
        self.assertTrue(implementations)
        combined_paths = "\n".join(
            str(file_spec.get("path", ""))
            for impl in implementations
            for file_spec in impl.get("files", [])
            if isinstance(file_spec, dict)
        )
        self.assertIn(".ui_scaffold_package.json", combined_paths)
        self.assertIn(".cshtml", combined_paths)
        self.assertIn("Pages/Home.cshtml", combined_paths)
        self.assertNotIn("Pages/Index.cshtml", combined_paths)

        first_impl = implementations[0]
        file_map = {
            str(file_spec.get("path", "")): str(file_spec.get("code", ""))
            for file_spec in first_impl.get("files", [])
            if isinstance(file_spec, dict)
        }
        self.assertIn("<Compile Remove=\"Tests/**/*.cs\" />", file_map.get(f"{first_impl['component_name']}.csproj", ""))
        self.assertIn("ProjectReference Include=\"../", file_map.get(f"Tests/{first_impl['component_name']}.Tests.csproj", ""))
        self.assertIn("app.UseStaticFiles();", file_map.get("Program.cs", ""))
        self.assertEqual(
            result.output.get("render_profile", {}).get("profile_id"),
            "enterprise-neutral",
        )

    def test_developer_carries_forward_prebuilt_ui_scaffolds(self):
        state = self._normalized_state()
        ui_result = UIScaffoldAgent(Mock()).run(state)
        self.assertEqual(ui_result.status, "success")

        state["ui_scaffold_output"] = ui_result.output
        state["developer_plan_approved"] = True
        state["developer_plan"] = {
            "plan_summary": "Frontend scaffold wave",
            "proposed_components": [
                {
                    "name": str(item.get("component_name", "")),
                    "service": str(item.get("component_name", "")),
                    "type": "frontend",
                    "language": "C#",
                    "framework": "ASP.NET Core Razor Pages",
                    "description": "Screen-driven UI scaffold",
                    "estimated_loc": int(item.get("total_loc", 0) or 0),
                    "dependencies": [],
                    "priority": "high",
                }
                for item in ui_result.output.get("implementations", [])
                if isinstance(item, dict) and str(item.get("component_name", "")).strip()
            ],
        }

        llm = Mock()
        llm.config = PipelineConfig(provider=LLMProvider.OPENAI)
        result = DeveloperAgent(llm).run(state)

        self.assertEqual(result.status, "success")
        self.assertEqual(
            result.output.get("total_components", 0),
            ui_result.output.get("total_components", 0),
        )
        dispatches = result.output.get("execution", {}).get("component_dispatches", [])
        self.assertTrue(
            any(str(row.get("dispatch_decision", "")) == "PREBUILT_UI_SCAFFOLD" for row in dispatches)
        )

    def test_ui_developer_mode_enriches_prebuilt_ui_scaffolds(self):
        state = self._normalized_state()
        ui_result = UIScaffoldAgent(Mock()).run(state)
        self.assertEqual(ui_result.status, "success")

        state["ui_scaffold_output"] = ui_result.output
        state["stage_agent_ids"] = {"4": "ui-developer-modernization"}
        state["developer_choices"] = {
            "microservices_count": 1,
            "split_strategy": "domain-driven",
            "target_language": "C#",
            "target_platform": "docker-local",
        }
        state["developer_plan_approved"] = True
        state["developer_plan"] = {
            "plan_summary": "Frontend scaffold wave",
            "proposed_components": [
                {
                    "name": str(item.get("component_name", "")),
                    "service": str(item.get("component_name", "")),
                    "type": "frontend",
                    "language": "C#",
                    "framework": "ASP.NET Core Razor Pages",
                    "description": "Screen-driven UI scaffold",
                    "estimated_loc": int(item.get("total_loc", 0) or 0),
                    "dependencies": [],
                    "priority": "high",
                }
                for item in ui_result.output.get("implementations", [])
                if isinstance(item, dict) and str(item.get("component_name", "")).strip()
            ],
        }

        llm = Mock()
        llm.config = PipelineConfig(provider=LLMProvider.OPENAI)
        result = DeveloperAgent(llm).run(state)

        self.assertEqual(result.status, "success")
        implementations = result.output.get("implementations", [])
        self.assertTrue(implementations)
        self.assertTrue(
            any("UI Developer output generated" in str(item.get("notes", "")) for item in implementations)
        )
        dispatches = result.output.get("execution", {}).get("component_dispatches", [])
        self.assertTrue(
            any(str(row.get("dispatch_decision", "")) == "UI_DEVELOPER_PREBUILT_ENRICHMENT" for row in dispatches)
        )
        self.assertEqual(
            len(implementations),
            ui_result.output.get("total_components", 0),
        )
        file_map = {
            str(file_spec.get("path", "")): str(file_spec.get("code", ""))
            for file_spec in implementations[0].get("files", [])
            if isinstance(file_spec, dict)
        }
        self.assertIn("Pages/Home.cshtml", file_map)
        self.assertNotIn("Pages/Index.cshtml", file_map)
        self.assertIn("using AuthenticationService.Services;", file_map.get("Program.cs", ""))
        self.assertIn("app.UseStaticFiles();", file_map.get("Program.cs", ""))
        self.assertIn("<Compile Remove=\"Tests/**/*.cs\" />", file_map.get("AuthenticationService.csproj", ""))
        asset_name = self._render_profile_asset_name()
        self.assertIn(f"wwwroot/css/{asset_name}", file_map)
        self.assertIn(
            "ProjectReference Include=\"../AuthenticationService.csproj\"",
            file_map.get("Tests/AuthenticationService.Tests.csproj", ""),
        )
        page_path = next(path for path in file_map if path.endswith("Index.cshtml"))
        page_model_path = next(path for path in file_map if path.endswith("Index.cshtml.cs"))
        self.assertIn("Services/UiScreenRegistry.cs", file_map)
        self.assertIn("[BindProperty]", file_map.get(page_model_path, ""))
        self.assertIn("FormMessage", file_map.get(page_model_path, ""))
        self.assertIn("validation-summary", file_map.get(page_path, ""))
        self.assertIn("action-button", file_map.get(page_path, ""))
        self.assertIn(f'<link rel="stylesheet" href="/css/{asset_name}" />', file_map.get(page_path, ""))
        self.assertIn("UiScreenRegistry.Screens", file_map.get("Services/ScreenValidationService.cs", ""))
        self.assertIn("UiEventExecutionResult", file_map.get("Services/UiEventExecutionService.cs", ""))
        self.assertEqual(
            implementations[0].get("render_profile", {}).get("profile_id"),
            "enterprise-neutral",
        )

    def test_ui_developer_mode_keeps_all_prebuilt_scaffold_services_despite_parallel_cap(self):
        state = self._normalized_state()
        ui_result = UIScaffoldAgent(Mock()).run(state)
        self.assertEqual(ui_result.status, "success")

        state["ui_scaffold_output"] = ui_result.output
        state["stage_agent_ids"] = {"4": "ui-developer-modernization"}
        state["developer_choices"] = {
            "microservices_count": 1,
            "split_strategy": "domain-driven",
            "target_language": "C#",
            "target_platform": "docker-local",
        }
        state["developer_plan_approved"] = True
        state["developer_plan"] = {
            "plan_summary": "Frontend scaffold wave",
            "proposed_components": [
                {
                    "name": str(item.get("component_name", "")),
                    "service": str(item.get("component_name", "")),
                    "type": "frontend",
                    "language": "C#",
                    "framework": "ASP.NET Core Razor Pages",
                    "description": "Screen-driven UI scaffold",
                    "estimated_loc": int(item.get("total_loc", 0) or 0),
                    "dependencies": [],
                    "priority": "high",
                }
                for item in ui_result.output.get("implementations", [])
                if isinstance(item, dict) and str(item.get("component_name", "")).strip()
            ],
        }

        llm = Mock()
        llm.config = PipelineConfig(provider=LLMProvider.OPENAI, developer_parallel_agents=1)
        result = DeveloperAgent(llm).run(state)

        self.assertEqual(result.status, "success")
        implementations = result.output.get("implementations", [])
        self.assertEqual(
            len(implementations),
            ui_result.output.get("total_components", 0),
        )
        implementation_names = {
            str(item.get("component_name", "")).strip()
            for item in implementations
            if isinstance(item, dict)
        }
        self.assertIn("TransactionService", implementation_names)

    def test_team_store_exposes_ui_developer_agents_for_stage_five(self):
        stage_five_ids = {
            str(agent.get("id", ""))
            for agent in PREMADE_AGENTS
            if int(agent.get("stage", 0) or 0) == 5
        }
        self.assertIn("ui-developer-delivery", stage_five_ids)
        self.assertIn("ui-developer-modernization", stage_five_ids)

    def test_developer_prompt_includes_render_profile_meta_prompt_for_frontend(self):
        handoff = self._synthetic_handoff(self._synthetic_screen_contract())
        component = {"name": "CustomerPortal", "type": "frontend", "language": "C#"}
        llm = Mock()
        llm.config = PipelineConfig(provider=LLMProvider.OPENAI)

        subagent = DeveloperSubAgent(
            llm=llm,
            component=component,
            requirements={"executive_summary": "Modernize a legacy deposit screen."},
            component_handoff=handoff,
            modernization_language="C#",
            legacy_code_excerpt="Private Sub cmdSave_Click()",
        )

        prompt = subagent._build_user_message()

        self.assertIn("ACTIVE RENDER PROFILE:", prompt)
        self.assertIn("UI RENDER AGENT META PROMPT:", prompt)
        self.assertIn("enterprise-neutral", prompt)
        self.assertIn("@celsior/ui", prompt)
        self.assertIn("page shell", prompt.lower())

    def test_deterministic_scaffold_maps_vb6_control_semantics_and_named_handlers(self):
        handoff = self._synthetic_handoff(self._synthetic_screen_contract())
        component = {"name": "CustomerPortal", "type": "frontend", "language": "C#"}

        artifact = build_deterministic_ui_scaffold_artifact(component, handoff, modernization_language="C#")

        self.assertIsNotNone(artifact)
        file_map = {
            str(file_spec.get("path", "")): str(file_spec.get("code", ""))
            for file_spec in artifact.get("files", [])
            if isinstance(file_spec, dict)
        }
        page_code = next(code for path, code in file_map.items() if path.endswith("Index.cshtml"))
        page_model_code = next(code for path, code in file_map.items() if path.endswith("Index.cshtml.cs"))
        asset_name = self._render_profile_asset_name()
        self.assertIn("<output id=\"lblaccount\"", page_code)
        self.assertIn("<select id=\"cboSex\"", page_code)
        self.assertIn("type=\"radio\"", page_code)
        self.assertIn("type=\"date\"", page_code)
        self.assertIn("ui-scaffold-nav-link", page_code)
        self.assertIn(f'<link rel="stylesheet" href="/css/{asset_name}" />', page_code)
        self.assertNotIn("<style>", page_code)
        self.assertIn("Date Of Transaction", page_code)
        self.assertIn("<legend>Payment Mode</legend>", page_code)
        self.assertIn('name="paymentmode"', page_code)
        self.assertIn(">Cash</span>", page_code)
        self.assertIn(">Cheque</span>", page_code)
        self.assertNotIn('data-field-id="frame1"', page_code)
        self.assertNotIn('data-field-id="label2"', page_code)
        self.assertNotIn('data-field-id="lblfirst"', page_code)
        self.assertNotIn(">Label 2<", page_code)
        self.assertIn(">First Name<", page_code)
        self.assertNotIn("Legacy display-only value.", page_code)
        self.assertNotIn("Legacy grouping container preserved for behavioral structure.", page_code)
        self.assertIn("GetValueOrDefault(\"lblaccount\", \"—\")", page_code)
        self.assertIn("OnPostEvtSave", page_model_code)
        self.assertIn("OnPostEvtCancel", page_model_code)
        self.assertIn("TODO: Inject IHttpClientFactory and call POST /transactions/deposit", page_model_code)
        self.assertNotIn("Errors[\"lblaccount\"]", page_model_code)
        self.assertNotIn("Pending lookup", page_model_code)

    def test_deterministic_scaffold_deduplicates_close_account_typo_variants(self):
        richer = self._synthetic_screen_contract("frmcloseacount")
        stub = self._synthetic_screen_contract("frmcloseaccount")
        stub["fields"] = []
        stub["structure"]["sections"][0]["field_ids"] = []
        handoff = self._synthetic_handoff(richer, stub)
        component = {"name": "CustomerPortal", "type": "frontend", "language": "C#"}

        artifact = build_deterministic_ui_scaffold_artifact(component, handoff, modernization_language="C#")

        self.assertIsNotNone(artifact)
        package_paths = [
            str(file_spec.get("path", ""))
            for file_spec in artifact.get("files", [])
            if isinstance(file_spec, dict) and str(file_spec.get("path", "")).endswith(".ui_scaffold_package.json")
        ]
        self.assertEqual(len(package_paths), 1)
        page_code = next(
            str(file_spec.get("code", ""))
            for file_spec in artifact.get("files", [])
            if isinstance(file_spec, dict) and str(file_spec.get("path", "")).endswith("Index.cshtml")
        )
        self.assertIn("SOURCE_TYPO_PRESERVED", page_code)

    def test_deterministic_ui_developer_respects_non_submittable_fields(self):
        contract = self._synthetic_screen_contract()
        handoff = self._synthetic_handoff(contract)
        component = {"name": "CustomerPortal", "type": "frontend", "language": "C#"}
        scaffold = build_deterministic_ui_scaffold_artifact(component, handoff, modernization_language="C#")

        artifact = build_deterministic_ui_developer_artifact(
            component,
            handoff,
            scaffold,
            modernization_language="C#",
        )

        self.assertIsNotNone(artifact)
        file_map = {
            str(file_spec.get("path", "")): str(file_spec.get("code", ""))
            for file_spec in artifact.get("files", [])
            if isinstance(file_spec, dict)
        }
        page_code = next(code for path, code in file_map.items() if path.endswith("Index.cshtml"))
        page_model_code = next(code for path, code in file_map.items() if path.endswith("Index.cshtml.cs"))
        registry_code = file_map["Services/UiScreenRegistry.cs"]
        asset_name = self._render_profile_asset_name()
        self.assertIn("RenderKind == \"display\"", page_code)
        self.assertIn("<nav class=\"ui-scaffold-navigation\"", page_code)
        self.assertIn(f'<link rel="stylesheet" href="/css/{asset_name}" />', page_code)
        self.assertNotIn("<style>", page_code)
        self.assertNotIn("Legacy grouping container preserved for UI scaffold fidelity.", page_code)
        self.assertNotIn("Legacy menu/navigation trigger.", page_code)
        self.assertIn("Date Of Transaction", registry_code)
        self.assertIn("<legend>@field.RadioGroupLabel</legend>", page_code)
        self.assertIn('name="@field.BindingName"', page_code)
        self.assertNotIn('data-field-id="optcheque"', page_code)
        self.assertNotIn('data-field-id="frame1"', page_code)
        self.assertNotIn('data-field-id="label2"', page_code)
        self.assertNotIn('data-field-id="lblfirst"', page_code)
        self.assertIn("if (!field.Submittable)", file_map["Services/ScreenValidationService.cs"])
        self.assertIn("IHttpClientFactory", file_map["Services/UiEventExecutionService.cs"])
        self.assertIn('GetDisplayValue(string fieldId) => DisplayValues.TryGetValue(fieldId, out var value) && !string.IsNullOrWhiteSpace(value) ? value : "—";', page_model_code)
        self.assertIn("BindingName", registry_code)
        self.assertIn("RadioGroupName", registry_code)
        self.assertNotIn('["label2"] = new UiFieldDescriptor', registry_code)
        self.assertNotIn('["frame1"] = new UiFieldDescriptor', registry_code)
        self.assertNotIn('["lblfirst"] = new UiFieldDescriptor', registry_code)
        self.assertIn('["lblfirstname"] = new UiFieldDescriptor', registry_code)
        self.assertIn("Account No is required.", registry_code)
        self.assertNotIn("Txtaccountno is required.", registry_code)


if __name__ == "__main__":
    unittest.main()
