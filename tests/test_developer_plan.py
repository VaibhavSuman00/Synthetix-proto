import json
import unittest
from unittest.mock import call
from unittest.mock import Mock

from agents.architect import ArchitectAgent
from agents.developer import DeveloperAgent, DeveloperSubAgent


class DeveloperPlanAlignmentTest(unittest.TestCase):
    def _llm(self):
        llm = Mock()
        llm.config = Mock()
        llm.config.developer_parallel_agents = 1
        llm.invoke_with_json_schema = Mock(
            return_value=Mock(content="", tool_calls=[], input_tokens=0, output_tokens=0, latency_ms=0.0)
        )
        return llm

    def _state(self):
        return {
            "run_id": "run_developer_plan",
            "use_case": "code_modernization",
            "modernization_language": "C#",
            "database_target": "PostgreSQL",
            "developer_plan_approved": True,
            "developer_plan": {
                "plan_summary": "Approved developer plan",
                "proposed_components": [
                    {
                        "name": "TransactionModule",
                        "service": "TransactionService",
                        "type": "shared-lib",
                        "language": "C#",
                        "framework": "ASP.NET Core",
                        "description": "Implements transaction workflows.",
                        "estimated_loc": 1200,
                        "dependencies": [],
                        "priority": "critical",
                    }
                ],
            },
            "analyst_output": {
                "project_name": "BANK_SYSTEM_Modernization",
                "executive_summary": "Modernize the VB6 bank system while preserving login, customer, and transaction behavior.",
                "legacy_code_inventory": {
                    "chunk_manifest_v1": {
                        "chunks": [
                            {"chunk_id": "chunk-auth", "files": ["frmLogin.frm"], "depends_on_chunks": []},
                            {"chunk_id": "chunk-customer", "files": ["frmcustomer.frm"], "depends_on_chunks": ["chunk-auth"]},
                            {"chunk_id": "chunk-txn", "files": ["frmdeposit.frm", "frmwithdraw.frm"], "depends_on_chunks": ["chunk-customer"]},
                        ]
                    }
                },
                "raw_artifacts": {
                    "form_dossier": {
                        "dossiers": [
                            {"form_name": "frmLogin", "purpose": "Authenticate users into the application.", "source_loc": 300, "db_tables": ["users"]},
                            {"form_name": "frmcustomer", "purpose": "Customer profile onboarding and maintenance workflow.", "source_loc": 1400, "db_tables": ["customers", "accounts"]},
                            {"form_name": "frmdeposit", "purpose": "Deposit capture and account balance update workflow.", "source_loc": 900, "db_tables": ["transactions", "accounts"]},
                            {"form_name": "frmwithdraw", "purpose": "Withdrawal processing and balance validation workflow.", "source_loc": 850, "db_tables": ["transactions", "accounts"]},
                        ]
                    },
                    "risk_register": {"risks": [{"risk_id": "RISK-001", "form": "frmdeposit"}]},
                    "business_rule_catalog": {
                        "rules": [
                            {"rule_id": "BR-001", "form": "frmcustomer", "statement": "Customer records require a unique account number."},
                            {"rule_id": "BR-002", "form": "frmdeposit", "statement": "Deposits must update balance and ledger atomically."},
                        ]
                    },
                    "sql_catalog": {
                        "statements": [
                            {"form": "frmdeposit", "tables": ["tbltransaction", "tblaccount"], "sql_id": "sql:01"},
                            {"form": "frmwithdraw", "tables": ["tbltransaction", "tblaccount"], "sql_id": "sql:02"},
                            {"form": "frmcustomer", "tables": ["tblcustomers", "tblaccount"], "sql_id": "sql:03"},
                        ]
                    },
                    "dependency_inventory": {"dependencies": [{"name": "MSCOMCT2.OCX"}]},
                    "golden_flows": {
                        "flows": [
                            {"description": "frmdeposit::cmdSave_Click records deposit and updates account balance."},
                        ]
                    },
                    "global_module_inventory": {
                        "variables": [
                            {"name": "gCurrentBalance", "used_in_modules": ["frmdeposit", "frmwithdraw"], "owning_service": "TransactionService"},
                        ]
                    },
                    "static_risk_detectors": {
                        "findings": [
                            {"signal": "missing_rollback_guard", "severity": "high", "message": "Deposit and withdrawal writes have no rollback guards."},
                        ]
                    },
                    "connection_string_variants": {
                        "variants": [
                            {"name": "bank-mdb", "provider": "OLEDB", "connection_string": "Provider=Microsoft.Jet.OLEDB.4.0;Data Source=bank.mdb;"},
                        ]
                    },
                },
            },
        }

    def _handoff(self):
        agent = ArchitectAgent(self._llm())
        normalized = agent._normalize_output(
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
            self._state(),
        )
        handoff = normalized.get("architect_handoff_package", {})
        for decision in handoff.get("system_context", {}).get("architectural_decisions", []):
            if "TransactionService" in (decision.get("target_services") or []):
                decision["status"] = "Approved"
        return handoff

    def test_anchor_decomposition_reuses_architect_component_names(self):
        handoff = self._handoff()
        decomposition = {
            "decomposition_strategy": "LLM invented component names",
            "components": [
                {
                    "name": "AuthenticationModule",
                    "service": "AuthenticationService",
                    "type": "shared-lib",
                    "language": "C#",
                    "framework": "ASP.NET Core",
                    "description": "Handles login.",
                    "estimated_loc": 600,
                    "dependencies": [],
                    "priority": "critical",
                },
                {
                    "name": "CustomerModule",
                    "service": "CustomerService",
                    "type": "shared-lib",
                    "language": "C#",
                    "framework": "ASP.NET Core",
                    "description": "Handles customers.",
                    "estimated_loc": 900,
                    "dependencies": [],
                    "priority": "high",
                },
            ],
        }

        anchored = DeveloperAgent._anchor_decomposition_to_handoff(decomposition, handoff, "C#")
        component_names = [row.get("name") for row in anchored.get("components", [])]

        self.assertIn("AuthenticationService", component_names)
        self.assertIn("CustomerService", component_names)
        self.assertNotIn("AuthenticationModule", component_names)
        self.assertNotIn("CustomerModule", component_names)

    def test_generate_plan_prefers_structured_output(self):
        handoff = self._handoff()
        llm = self._llm()
        llm.invoke_with_json_schema.return_value = Mock(
            content=json.dumps(
                {
                    "decomposition_strategy": "Architect-aligned service plan",
                    "components": [
                        {
                            "name": "TransactionService",
                            "service": "TransactionService",
                            "type": "api",
                            "language": "C#",
                            "framework": "ASP.NET Core",
                            "description": "Implements transaction workflows.",
                            "estimated_loc": 1200,
                            "dependencies": [],
                            "priority": "critical",
                        }
                    ],
                    "shared_libraries": [],
                    "development_order": ["TransactionService"],
                    "parallel_groups": [["TransactionService"]],
                }
            ),
            input_tokens=2,
            output_tokens=3,
            latency_ms=4.0,
            tool_calls=[],
        )
        state = self._state()
        state["architect_handoff_package"] = handoff

        plan, tokens_used, latency_ms, _ = DeveloperAgent(llm).generate_plan(state)

        self.assertEqual(plan.get("proposed_components", [])[0].get("name"), "TransactionService")
        self.assertEqual(tokens_used, 5)
        self.assertEqual(latency_ms, 4.0)
        llm.invoke_with_json_schema.assert_called_once()
        llm.invoke.assert_not_called()

    def test_run_aligns_approved_plan_to_architect_scoped_components(self):
        handoff = self._handoff()
        llm = self._llm()
        llm.invoke_with_tools.return_value = Mock(tool_calls=[], input_tokens=0, output_tokens=0, latency_ms=0.0)
        llm.invoke.return_value = Mock(
            content=json.dumps(
                {
                    "component_name": "TransactionService",
                    "language": "C#",
                    "framework": "ASP.NET Core",
                    "files": [
                        {
                            "path": "Program.cs",
                            "description": "App entrypoint",
                            "code": "\n".join(
                                [
                                    "var builder = WebApplication.CreateBuilder(args);",
                                    "builder.Services.AddScoped<ITransactionRepository, TransactionRepository>();",
                                    "builder.Services.AddScoped<TransactionService>();",
                                ]
                            ),
                            "lines_of_code": 3,
                        },
                        {
                            "path": "Dockerfile",
                            "description": "Container image",
                            "code": "\n".join(
                                [
                                    "FROM mcr.microsoft.com/dotnet/aspnet:8.0",
                                    "RUN adduser --disabled-password --gecos '' appuser",
                                    "USER appuser",
                                ]
                            ),
                            "lines_of_code": 3,
                        },
                        {
                            "path": ".dockerignore",
                            "description": "Docker exclusions",
                            "code": "**/bin/\n**/obj/\n",
                            "lines_of_code": 2,
                        },
                        {
                            "path": "README.md",
                            "description": "Run instructions",
                            "code": "# TransactionService",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Controllers/TransactionsController.cs",
                            "description": "Implements deposit and withdraw endpoints.",
                            "code": "\n".join(
                                [
                                    "[HttpPost(\"/transactions/deposit\")]",
                                    "public ActionResult<PostDepositResponse> Deposit(PostDepositRequest request) => Ok(new PostDepositResponse { transaction_id = \"1\", balance = 10m });",
                                    "[HttpPost(\"/transactions/withdraw\")]",
                                    "public ActionResult<PostWithdrawResponse> Withdraw(PostWithdrawRequest request) => Ok(new PostWithdrawResponse { transaction_id = \"2\", balance = 5m });",
                                ]
                            ),
                            "lines_of_code": 4,
                        },
                        {
                            "path": "Models/TransactionModels.cs",
                            "description": "DTOs for request and response models.",
                            "code": "\n".join(
                                [
                                    "public record PostDepositRequest(string account_no, decimal amount, string performed_by);",
                                    "public record PostDepositResponse(string transaction_id, decimal balance);",
                                    "public record PostWithdrawRequest(string account_no, decimal amount, string performed_by);",
                                    "public record PostWithdrawResponse(string transaction_id, decimal balance);",
                                ]
                            ),
                            "lines_of_code": 4,
                        },
                        {
                            "path": "Services/TransactionService.cs",
                            "description": "Application service layer.",
                            "code": "public sealed class TransactionService { }",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Data/TransactionRepository.cs",
                            "description": "Repository implementation for transactional writes.",
                            "code": "\n".join(
                                [
                                    "public interface ITransactionRepository {}",
                                    "public sealed class TransactionRepository : ITransactionRepository {",
                                    "  private readonly string _provider = \"Npgsql\";",
                                    "}",
                                ]
                            ),
                            "lines_of_code": 4,
                        },
                        {
                            "path": "TransactionService.csproj",
                            "description": "Project file",
                            "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Tests/TransactionService.Tests.csproj",
                            "description": "Test project",
                            "code": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Tests/TransactionService.Tests.cs",
                            "description": "Tests",
                            "code": "\n".join(
                                [
                                    "public class SmokeTest {",
                                    "  [Fact] public async Task Deposit_endpoint_supports_transactions_deposit() { await client.PostAsync(\"/transactions/deposit\", content); }",
                                    "}",
                                ]
                            ),
                            "lines_of_code": 3,
                        },
                    ],
                    "dependencies": [],
                    "environment_variables": ["PORT"],
                    "docker_support": True,
                    "total_loc": 20,
                    "notes": "Generated for parity testing.",
                }
            ),
            input_tokens=1,
            output_tokens=1,
            latency_ms=1.0,
        )
        state = self._state()
        state["architect_handoff_package"] = handoff

        result = DeveloperAgent(llm).run(state)
        self.assertEqual(result.status, "success")
        self.assertEqual(
            result.output.get("execution", {}).get("planner_selected_components"),
            ["TransactionService"],
        )
        self.assertEqual(
            result.output.get("execution", {}).get("component_dispatches", [])[0].get("component_name"),
            "TransactionService",
        )

    def test_subagent_rejects_placeholder_persistence_for_owned_data(self):
        llm = self._llm()
        llm.invoke.return_value = Mock(
            content=json.dumps(
                {
                    "component_name": "AuthenticationService",
                    "language": "C#",
                    "framework": "ASP.NET Core 8",
                    "files": [
                        {
                            "path": "Program.cs",
                            "description": "Entrypoint",
                            "code": "builder.Services.AddScoped<IAuthService, AuthService>(); <TargetFramework>net8.0</TargetFramework>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "AuthenticationService.csproj",
                            "description": "Project file",
                            "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Controllers/AuthController.cs",
                            "description": "Auth endpoint",
                            "code": "[HttpPost(\"/auth/login\")] public object Login(LoginRequest request) => new { token = \"dummy-token\" };",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Models/LoginModels.cs",
                            "description": "DTOs",
                            "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token);",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Services/AuthService.cs",
                            "description": "Auth logic",
                            "code": "if (request.Username == \"admin\" && request.Password == \"password\") { /* placeholder logic */ }",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Tests/SmokeTests.cs",
                            "description": "Tests",
                            "code": "await client.PostAsync(\"/auth/login\", content);",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Tests/AuthenticationService.Tests.csproj",
                            "description": "Test project",
                            "code": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Dockerfile",
                            "description": "Container",
                            "code": "FROM mcr.microsoft.com/dotnet/aspnet:8.0\nRUN adduser --disabled-password --gecos '' appuser\nUSER appuser",
                            "lines_of_code": 3,
                        },
                        {
                            "path": ".dockerignore",
                            "description": "Docker exclusions",
                            "code": "**/bin/\n**/obj/\n",
                            "lines_of_code": 2,
                        },
                    ],
                    "dependencies": [],
                    "environment_variables": ["PORT"],
                    "docker_support": True,
                    "total_loc": 6,
                    "notes": "Placeholder auth.",
                }
            ),
            input_tokens=1,
            output_tokens=1,
            latency_ms=1.0,
        )

        handoff = {
            "component_name": "AuthenticationService",
            "interface_contracts": [
                {
                    "method": "POST",
                    "path": "/auth/login",
                    "request_fields": [{"name": "username"}, {"name": "password"}],
                    "response_fields": [{"name": "token"}],
                }
            ],
            "data_ownership": [{"entity_name": "CredentialStore"}],
            "brownfield_context": {
                "regression_test_anchors": [{"target_endpoint": "/auth/login"}],
            },
        }

        subagent = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff=handoff,
            modernization_language="C#",
        )
        subagent._deterministic_fallback_generation = Mock(return_value=(None, None))
        result = subagent.run()

        self.assertIn("Semantic acceptance failed:", result.get("error", ""))
        self.assertIn("Missing persistence/repository layer for owned data", result.get("error", ""))
        self.assertIn("placeholder logic", result.get("error", ""))
        self.assertIn("Missing persistence/repository layer for owned data", result.get("error", ""))

    def test_subagent_enforces_nested_contract_response_fields(self):
        llm = self._llm()
        llm.invoke.return_value = Mock(
            content=json.dumps(
                {
                    "component_name": "AuthenticationService",
                    "language": "C#",
                    "framework": "ASP.NET Core 8",
                    "files": [
                        {
                            "path": "Program.cs",
                            "description": "Entrypoint",
                            "code": "builder.Services.AddControllers(); <TargetFramework>net8.0</TargetFramework>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "AuthenticationService.csproj",
                            "description": "Project file",
                            "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Controllers/AuthController.cs",
                            "description": "Auth endpoint",
                            "code": "[HttpPost(\"/auth/login\")] public LoginResponse Login(LoginRequest request) => new LoginResponse(\"token-only\");",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Models/LoginModels.cs",
                            "description": "DTOs",
                            "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token);",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Data/Repository.cs",
                            "description": "Repo",
                            "code": "public sealed class Repository { private string provider = \"Npgsql\"; }",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Tests/SmokeTests.cs",
                            "description": "Tests",
                            "code": "await client.PostAsync(\"/auth/login\", content);",
                            "lines_of_code": 1,
                        },
                    ],
                    "dependencies": [],
                    "environment_variables": ["PORT"],
                    "docker_support": True,
                    "total_loc": 6,
                    "notes": "Missing expires_at field.",
                }
            ),
            input_tokens=1,
            output_tokens=1,
            latency_ms=1.0,
        )

        handoff = {
            "component_name": "AuthenticationService",
            "interface_contracts": [
                {
                    "method": "POST",
                    "path": "/auth/login",
                    "spec_content": {
                        "request_body": {
                            "shape": {"fields": [{"name": "username"}, {"name": "password"}]}
                        },
                        "response_body": {
                            "shape": {"fields": [{"name": "token"}, {"name": "expires_at"}]}
                        },
                    },
                }
            ],
            "data_ownership": [{"entity_name": "CredentialStore"}],
            "brownfield_context": {
                "regression_test_anchors": [{"target_endpoint": "/auth/login"}],
            },
        }

        subagent = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff=handoff,
            modernization_language="C#",
        )
        subagent._deterministic_fallback_generation = Mock(return_value=(None, None))
        result = subagent.run()

        self.assertIn("Missing response field coverage for POST /auth/login: expires_at", result.get("error", ""))

    def test_subagent_rejects_shallow_csharp_api_without_runtime_layers(self):
        llm = self._llm()
        llm.invoke.return_value = Mock(
            content=json.dumps(
                {
                    "component_name": "TransactionService",
                    "language": "C#",
                    "framework": "ASP.NET Core 8",
                    "files": [
                        {
                            "path": "TransactionService.csproj",
                            "description": "Project file",
                            "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "Program.cs",
                            "description": "Entrypoint",
                            "code": "var builder = WebApplication.CreateBuilder(args); builder.Services.AddControllers();",
                            "lines_of_code": 1,
                        },
                        {
                            "path": "README.md",
                            "description": "Notes",
                            "code": "Transaction service scaffold",
                            "lines_of_code": 1,
                        },
                    ],
                    "dependencies": [],
                    "environment_variables": ["PORT"],
                    "docker_support": True,
                    "total_loc": 3,
                    "notes": "Too shallow.",
                }
            ),
            input_tokens=1,
            output_tokens=1,
            latency_ms=1.0,
        )

        handoff = {
            "component_name": "TransactionService",
            "interface_contracts": [
                {
                    "method": "POST",
                    "path": "/transactions/deposit",
                    "request_fields": [{"name": "account_no"}, {"name": "amount"}],
                    "response_fields": [{"name": "transaction_id"}, {"name": "updated_balance"}],
                }
            ],
            "data_ownership": [{"entity_name": "tbltransaction"}],
            "brownfield_context": {
                "regression_test_anchors": [{"target_endpoint": "/transactions/deposit"}],
            },
        }

        subagent = DeveloperSubAgent(
            llm=llm,
            component={"name": "TransactionService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize transaction processing."},
            component_handoff=handoff,
            modernization_language="C#",
        )
        subagent._auth_contract_profile = Mock(return_value=None)
        subagent._deterministic_fallback_generation = Mock(return_value=(None, None))
        result = subagent.run()

        error = result.get("error", "")
        self.assertIn("Missing implementation evidence for contract POST /transactions/deposit", error)
        self.assertIn("Missing Dockerfile for runnable component", error)
        self.assertIn("Missing Dockerfile for runnable component", error)

    def test_tool_planner_schema_requires_rationale(self):
        llm = self._llm()
        llm.invoke_with_tools.return_value = Mock(tool_calls=[], input_tokens=0, output_tokens=0, latency_ms=0.0)
        state = self._state()
        state["architect_handoff_package"] = self._handoff()

        DeveloperAgent(llm)._plan_sub_agent_spawns(
            state,
            [{"name": "AuthenticationService", "service": "AuthenticationService"}],
            state.get("analyst_output", {}),
        )

        _, kwargs = llm.invoke_with_tools.call_args
        tool_schema = kwargs["tools"][0]["function"]["parameters"]
        self.assertEqual(tool_schema["required"], ["component_name", "rationale"])

    def test_run_fails_when_subagent_returns_no_files(self):
        handoff = self._handoff()
        llm = self._llm()
        llm.invoke_with_tools.return_value = Mock(tool_calls=[], input_tokens=0, output_tokens=0, latency_ms=0.0)
        llm.invoke.return_value = Mock(
            content=json.dumps(
                {
                    "component_name": "TransactionService",
                    "language": "C#",
                    "framework": "ASP.NET Core",
                    "files": [],
                    "dependencies": [],
                    "environment_variables": ["PORT"],
                    "docker_support": True,
                    "total_loc": 0,
                    "notes": "No files emitted.",
                }
            ),
            input_tokens=1,
            output_tokens=1,
            latency_ms=1.0,
        )
        state = self._state()
        state["architect_handoff_package"] = handoff

        result = DeveloperAgent(llm).run(state)

        self.assertEqual(result.status, "error")
        self.assertEqual(result.output.get("error"), "Developer sub-agent generation failed")
        self.assertEqual(
            result.output.get("subagent_failure_report", {}).get("component_failures", [])[0].get("error"),
            "No implementation files generated",
        )
        self.assertTrue(
            result.output.get("implementations", [])[0].get("generation_diagnostics", {}).get("attempt_trace")
        )

    def test_run_fails_when_subagent_returns_invalid_file_payload(self):
        handoff = self._handoff()
        llm = self._llm()
        llm.invoke_with_tools.return_value = Mock(tool_calls=[], input_tokens=0, output_tokens=0, latency_ms=0.0)
        llm.invoke.return_value = Mock(
            content=json.dumps(
                {
                    "component_name": "TransactionService",
                    "language": "C#",
                    "framework": "ASP.NET Core",
                    "files": [
                        {
                            "path": "Program.cs",
                            "description": "Broken payload",
                            "code": "",
                            "lines_of_code": 0,
                        }
                    ],
                    "dependencies": [],
                    "environment_variables": ["PORT"],
                    "docker_support": True,
                    "total_loc": 0,
                    "notes": "Malformed file entry.",
                }
            ),
            input_tokens=1,
            output_tokens=1,
            latency_ms=1.0,
        )
        state = self._state()
        state["architect_handoff_package"] = handoff

        result = DeveloperAgent(llm).run(state)

        self.assertEqual(result.status, "error")
        self.assertEqual(result.output.get("error"), "Developer sub-agent generation failed")
        self.assertEqual(
            result.output.get("subagent_failure_report", {}).get("component_failures", [])[0].get("error"),
            "Generated file payload is invalid",
        )
        self.assertTrue(
            result.output.get("implementations", [])[0].get("generation_diagnostics", {}).get("attempt_trace")
        )

    def test_subagent_retries_after_empty_response_and_succeeds(self):
        llm = self._llm()
        llm.invoke.side_effect = [
            Mock(content="", input_tokens=1, output_tokens=1, latency_ms=1.0),
            Mock(
                content=json.dumps(
                    {
                        "component_name": "AuthenticationService",
                        "language": "C#",
                        "framework": "ASP.NET Core 8",
                        "files": [
                            {
                                "path": "Program.cs",
                                "description": "Entrypoint",
                                "code": "var builder = WebApplication.CreateBuilder(args);",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "AuthenticationService.csproj",
                                "description": "Project file",
                                "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Controllers/HealthController.cs",
                                "description": "Health controller",
                                "code": "public class HealthController {}",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Dockerfile",
                                "description": "Container",
                                "code": "FROM mcr.microsoft.com/dotnet/aspnet:8.0\nRUN adduser --disabled-password --gecos '' appuser\nUSER appuser",
                                "lines_of_code": 3,
                            },
                            {
                                "path": ".dockerignore",
                                "description": "Docker exclusions",
                                "code": "**/bin/\n**/obj/\n",
                                "lines_of_code": 2,
                            },
                            {
                                "path": "README.md",
                                "description": "Docs",
                                "code": "# AuthenticationService",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Tests/SmokeTests.cs",
                                "description": "Smoke test",
                                "code": "public class SmokeTests {}",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Tests/AuthenticationService.Tests.csproj",
                                "description": "Test project",
                                "code": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                "lines_of_code": 1,
                            },
                        ],
                        "dependencies": [],
                        "environment_variables": ["PORT"],
                        "docker_support": True,
                        "total_loc": 6,
                        "notes": "Recovered on retry.",
                    }
                ),
                input_tokens=2,
                output_tokens=2,
                latency_ms=2.0,
            ),
        ]

        result = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff={"component_name": "AuthenticationService"},
            modernization_language="C#",
        ).run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "AuthenticationService")
        self.assertEqual(len(result.get("files", [])), 8)
        self.assertEqual(result.get("_llm_metrics", {}).get("tokens_used"), 6)

    def test_subagent_repairs_wrapped_json_response(self):
        llm = self._llm()
        llm.invoke_with_tools.side_effect = RuntimeError("tool path unavailable")
        llm.invoke.side_effect = [
            Mock(content="Here is the implementation you asked for.", input_tokens=1, output_tokens=1, latency_ms=1.0),
            Mock(
                content=json.dumps(
                    {
                        "component_name": "ExperienceShell",
                        "language": "C#",
                        "framework": "ASP.NET Core 8",
                        "files": [
                            {
                                "path": "Program.cs",
                                "description": "Entrypoint",
                                "code": "var builder = WebApplication.CreateBuilder(args);",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "ExperienceShell.csproj",
                                "description": "Project file",
                                "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Pages/Index.cshtml",
                                "description": "UI shell",
                                "code": "<h1>ExperienceShell</h1>",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Pages/_ViewImports.cshtml",
                                "description": "Razor imports",
                                "code": "@addTagHelper *, Microsoft.AspNetCore.Mvc.TagHelpers",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Dockerfile",
                                "description": "Container",
                                "code": "FROM mcr.microsoft.com/dotnet/aspnet:8.0\nRUN adduser --disabled-password --gecos '' appuser\nUSER appuser",
                                "lines_of_code": 3,
                            },
                            {
                                "path": ".dockerignore",
                                "description": "Docker exclusions",
                                "code": "**/bin/\n**/obj/\n",
                                "lines_of_code": 2,
                            },
                            {
                                "path": "README.md",
                                "description": "Docs",
                                "code": "# ExperienceShell",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Tests/SmokeTests.cs",
                                "description": "Smoke test",
                                "code": "public class SmokeTests {}",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Tests/ExperienceShell.Tests.csproj",
                                "description": "Test project",
                                "code": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                "lines_of_code": 1,
                            },
                        ],
                        "dependencies": [],
                        "environment_variables": ["PORT"],
                        "docker_support": True,
                        "total_loc": 7,
                        "notes": "Recovered via repair.",
                    }
                ),
                input_tokens=2,
                output_tokens=2,
                latency_ms=2.0,
            ),
        ]

        result = DeveloperSubAgent(
            llm=llm,
            component={"name": "ExperienceShell", "type": "frontend", "language": "C#"},
            requirements={"executive_summary": "Modernize shell."},
            component_handoff={"component_name": "ExperienceShell"},
            modernization_language="C#",
        ).run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "ExperienceShell")
        self.assertEqual(len(result.get("files", [])), 9)

    def test_subagent_accepts_tool_payload_with_empty_message_content(self):
        llm = self._llm()
        llm.invoke_with_tools.return_value = Mock(
            content="",
            tool_calls=[
                {
                    "name": "emit_component_artifact",
                    "arguments": {
                        "component_name": "AuthenticationService",
                        "language": "C#",
                        "framework": "ASP.NET Core 8",
                        "files": [
                            {
                                "path": "Program.cs",
                                "description": "Entrypoint",
                                "code": "var builder = WebApplication.CreateBuilder(args);",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "AuthenticationService.csproj",
                                "description": "Project file",
                                "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Controllers/HealthController.cs",
                                "description": "Health controller",
                                "code": "public class HealthController {}",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Dockerfile",
                                "description": "Container",
                                "code": "FROM mcr.microsoft.com/dotnet/aspnet:8.0\nRUN adduser --disabled-password --gecos '' appuser\nUSER appuser",
                                "lines_of_code": 3,
                            },
                            {
                                "path": ".dockerignore",
                                "description": "Docker exclusions",
                                "code": "**/bin/\n**/obj/\n",
                                "lines_of_code": 2,
                            },
                            {
                                "path": "README.md",
                                "description": "Docs",
                                "code": "# AuthenticationService",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Tests/SmokeTests.cs",
                                "description": "Smoke test",
                                "code": "public class SmokeTests {}",
                                "lines_of_code": 1,
                            },
                            {
                                "path": "Tests/AuthenticationService.Tests.csproj",
                                "description": "Test project",
                                "code": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                "lines_of_code": 1,
                            },
                        ],
                        "dependencies": [],
                        "environment_variables": ["PORT"],
                        "docker_support": True,
                        "total_loc": 6,
                        "notes": "Generated through tool call.",
                    },
                }
            ],
            input_tokens=2,
            output_tokens=2,
            latency_ms=2.0,
        )

        result = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff={"component_name": "AuthenticationService"},
            modernization_language="C#",
        ).run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "AuthenticationService")
        self.assertEqual(len(result.get("files", [])), 8)

    def test_subagent_falls_back_to_secondary_model_when_primary_is_empty(self):
        llm = self._llm()
        llm.config.provider = "openai"
        llm.config.get_model = Mock(return_value="gpt-5")
        llm.invoke_with_tools.side_effect = [
            Mock(content="", tool_calls=[], input_tokens=1, output_tokens=1, latency_ms=1.0),
            Mock(
                content="",
                tool_calls=[
                    {
                        "name": "emit_component_artifact",
                        "arguments": {
                            "component_name": "AuthenticationService",
                            "language": "C#",
                            "framework": "ASP.NET Core 8",
                            "files": [
                                {
                                    "path": "Program.cs",
                                    "description": "Entrypoint",
                                    "code": "var builder = WebApplication.CreateBuilder(args);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "AuthenticationService.csproj",
                                    "description": "Project file",
                                    "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Controllers/HealthController.cs",
                                    "description": "Health controller",
                                    "code": "public class HealthController {}",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Dockerfile",
                                    "description": "Container",
                                    "code": "FROM mcr.microsoft.com/dotnet/aspnet:8.0\nRUN adduser --disabled-password --gecos '' appuser\nUSER appuser",
                                    "lines_of_code": 3,
                                },
                                {
                                    "path": ".dockerignore",
                                    "description": "Docker exclusions",
                                    "code": "**/bin/\n**/obj/\n",
                                    "lines_of_code": 2,
                                },
                                {
                                    "path": "README.md",
                                    "description": "Docs",
                                    "code": "# AuthenticationService",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Tests/SmokeTests.cs",
                                    "description": "Smoke test",
                                    "code": "public class SmokeTests {}",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Tests/AuthenticationService.Tests.csproj",
                                    "description": "Test project",
                                    "code": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                    "lines_of_code": 1,
                                },
                            ],
                            "dependencies": [],
                            "environment_variables": ["PORT"],
                            "docker_support": True,
                            "total_loc": 6,
                            "notes": "Fallback model output.",
                        },
                    }
                ],
                input_tokens=2,
                output_tokens=2,
                latency_ms=2.0,
            ),
        ]
        llm.invoke.return_value = Mock(content="", input_tokens=1, output_tokens=1, latency_ms=1.0)

        result = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff={"component_name": "AuthenticationService"},
            modernization_language="C#",
        ).run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "AuthenticationService")
        self.assertEqual(len(result.get("files", [])), 8)
        self.assertTrue(
            any(
                candidate.kwargs.get("model_override") == "gpt-4o"
                for candidate in llm.invoke_with_tools.call_args_list
            )
        )

    def test_subagent_retries_with_invalid_tool_payload_excerpt(self):
        llm = self._llm()
        llm.invoke_with_tools.side_effect = [
            Mock(
                content="",
                tool_calls=[
                    {
                        "name": "emit_component_artifact",
                        "arguments": {
                            "component_name": "AuthenticationService",
                            "language": "C#",
                            "framework": "ASP.NET Core 8",
                            "files": [
                                {
                                    "path": "Program.cs",
                                    "description": "Entrypoint",
                                    "code": "var builder = WebApplication.CreateBuilder(args);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "AuthenticationService.csproj",
                                    "description": "Project file",
                                    "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"></Project>",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Controllers/AuthController.cs",
                                    "description": "Auth endpoint",
                                    "code": "[HttpPost(\"/auth/login\")] public object Login(LoginRequest request) => new { token = \"dummy-token\" };",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Models/LoginModels.cs",
                                    "description": "DTOs",
                                    "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Data/Repository.cs",
                                    "description": "Repo",
                                    "code": "public sealed class Repository { }",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Tests/SmokeTests.cs",
                                    "description": "Tests",
                                    "code": "await client.PostAsync(\"/auth/login\", content);",
                                    "lines_of_code": 1,
                                },
                            ],
                            "dependencies": [],
                            "environment_variables": ["PORT"],
                            "docker_support": True,
                            "total_loc": 6,
                            "notes": "Invalid first pass.",
                        },
                    }
                ],
                input_tokens=1,
                output_tokens=1,
                latency_ms=1.0,
            ),
            Mock(
                content="",
                tool_calls=[
                    {
                        "name": "emit_component_artifact",
                        "arguments": {
                            "component_name": "AuthenticationService",
                            "language": "C#",
                            "framework": "ASP.NET Core 8",
                            "files": [
                                {
                                    "path": "Program.cs",
                                    "description": "Entrypoint",
                                    "code": "builder.Services.AddScoped<IRepository, Repository>();",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "AuthenticationService.csproj",
                                    "description": "Project file",
                                    "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Controllers/AuthController.cs",
                                    "description": "Auth endpoint",
                                    "code": "[HttpPost(\"/auth/login\")] public LoginResponse Login(LoginRequest request) => new LoginResponse(\"jwt\", DateTime.UtcNow);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Models/LoginModels.cs",
                                    "description": "DTOs",
                                    "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token, DateTime expires_at);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Data/Repository.cs",
                                    "description": "Repo",
                                    "code": "public sealed class Repository { private string provider = \"Npgsql\"; }",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Tests/SmokeTests.cs",
                                    "description": "Tests",
                                    "code": "await client.PostAsync(\"/auth/login\", content);",
                                    "lines_of_code": 1,
                                },
                            ],
                            "dependencies": [],
                            "environment_variables": ["PORT"],
                            "docker_support": True,
                            "total_loc": 6,
                            "notes": "Recovered on retry.",
                        },
                    }
                ],
                input_tokens=2,
                output_tokens=2,
                latency_ms=2.0,
            ),
        ]
        llm.invoke.return_value = Mock(content="", input_tokens=0, output_tokens=0, latency_ms=0.0)

        handoff = {
            "component_name": "AuthenticationService",
            "interface_contracts": [
                {
                    "method": "POST",
                    "path": "/auth/login",
                    "spec_content": {
                        "request_body": {"shape": {"fields": [{"name": "username"}, {"name": "password"}]}},
                        "response_body": {"shape": {"fields": [{"name": "token"}, {"name": "expires_at"}]}},
                    },
                }
            ],
            "data_ownership": [{"entity_name": "CredentialStore"}],
            "brownfield_context": {
                "regression_test_anchors": [{"target_endpoint": "/auth/login"}],
            },
        }

        subagent = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff=handoff,
            modernization_language="C#",
        )

        real_deterministic = subagent._deterministic_fallback_generation
        deterministic_calls = {"count": 0}

        def _stage_deterministic(reason):
            deterministic_calls["count"] += 1
            if deterministic_calls["count"] == 1:
                return None, "Deterministic auth primary bypassed for retry test"
            return real_deterministic(reason)

        subagent._deterministic_fallback_generation = Mock(side_effect=_stage_deterministic)
        result = subagent.run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "AuthenticationService")
        self.assertGreaterEqual(len(result.get("files", [])), 16)
        self.assertTrue(
            any(
                trace.get("attempt") == "deterministic_auth_slice"
                for trace in result.get("generation_diagnostics", {}).get("attempt_trace", [])
            )
        )
        retry_prompt = llm.invoke_with_tools.call_args_list[1].args[1]
        self.assertIn("Invalid first pass.", retry_prompt)
        self.assertIn("Semantic acceptance failed:", retry_prompt)

    def test_subagent_runs_semantic_remediation_retry_after_semantic_failure(self):
        llm = self._llm()
        llm.invoke_with_tools.side_effect = [
            Mock(
                content="",
                tool_calls=[
                    {
                        "name": "emit_component_artifact",
                        "arguments": {
                            "component_name": "AuthenticationService",
                            "language": "C#",
                            "framework": "ASP.NET Core 8",
                            "files": [
                                {
                                    "path": "AuthenticationService.csproj",
                                    "description": "Project file",
                                    "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Controllers/AuthController.cs",
                                    "description": "Auth endpoint",
                                    "code": "[HttpPost(\"/auth/login\")] public LoginResponse Login(LoginRequest request) => new LoginResponse(\"jwt\");",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Models/LoginModels.cs",
                                    "description": "DTOs",
                                    "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Program.cs",
                                    "description": "Entrypoint",
                                    "code": "builder.Services.AddControllers();",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Data/Repository.cs",
                                    "description": "Repo",
                                    "code": "public sealed class Repository { private string provider = \"Npgsql\"; }",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Tests/SmokeTests.cs",
                                    "description": "Tests",
                                    "code": "await client.PostAsync(\"/auth/login\", content);",
                                    "lines_of_code": 1,
                                },
                            ],
                            "dependencies": [],
                            "environment_variables": ["PORT"],
                            "docker_support": True,
                            "total_loc": 6,
                            "notes": "Still missing expires_at.",
                        },
                    }
                ],
                input_tokens=1,
                output_tokens=1,
                latency_ms=1.0,
            ),
            Mock(
                content="",
                tool_calls=[
                    {
                        "name": "emit_component_artifact",
                        "arguments": {
                            "component_name": "AuthenticationService",
                            "language": "C#",
                            "framework": "ASP.NET Core 8",
                            "files": [
                                {
                                    "path": "AuthenticationService.csproj",
                                    "description": "Project file",
                                    "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Controllers/AuthController.cs",
                                    "description": "Auth endpoint",
                                    "code": "[HttpPost(\"/auth/login\")] public LoginResponse Login(LoginRequest request) => new LoginResponse(\"jwt\");",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Models/LoginModels.cs",
                                    "description": "DTOs",
                                    "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Program.cs",
                                    "description": "Entrypoint",
                                    "code": "builder.Services.AddControllers();",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Data/Repository.cs",
                                    "description": "Repo",
                                    "code": "public sealed class Repository { private string provider = \"Npgsql\"; }",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Tests/SmokeTests.cs",
                                    "description": "Tests",
                                    "code": "await client.PostAsync(\"/auth/login\", content);",
                                    "lines_of_code": 1,
                                },
                            ],
                            "dependencies": [],
                            "environment_variables": ["PORT"],
                            "docker_support": True,
                            "total_loc": 6,
                            "notes": "Retry still missing expires_at.",
                        },
                    }
                ],
                input_tokens=2,
                output_tokens=2,
                latency_ms=2.0,
            ),
            Mock(
                content="",
                tool_calls=[
                    {
                        "name": "emit_component_artifact",
                        "arguments": {
                            "component_name": "AuthenticationService",
                            "language": "C#",
                            "framework": "ASP.NET Core 8",
                            "files": [
                                {
                                    "path": "AuthenticationService.csproj",
                                    "description": "Project file",
                                    "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Program.cs",
                                    "description": "Entrypoint",
                                    "code": "builder.Services.AddScoped<IRepository, Repository>();",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Controllers/AuthController.cs",
                                    "description": "Auth endpoint",
                                    "code": "[HttpPost(\"/auth/login\")] public LoginResponse Login(LoginRequest request) => new LoginResponse(\"jwt\", DateTime.UtcNow);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Models/LoginModels.cs",
                                    "description": "DTOs",
                                    "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token, DateTime expires_at);",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Data/Repository.cs",
                                    "description": "Repo",
                                    "code": "public sealed class Repository { private string provider = \"Npgsql\"; }",
                                    "lines_of_code": 1,
                                },
                                {
                                    "path": "Tests/SmokeTests.cs",
                                    "description": "Tests",
                                    "code": "await client.PostAsync(\"/auth/login\", content);",
                                    "lines_of_code": 1,
                                },
                            ],
                            "dependencies": [],
                            "environment_variables": ["PORT"],
                            "docker_support": True,
                            "total_loc": 6,
                            "notes": "Semantic remediation retry fixed the field.",
                        },
                    }
                ],
                input_tokens=3,
                output_tokens=3,
                latency_ms=3.0,
            ),
        ]
        llm.invoke.return_value = Mock(content="", input_tokens=0, output_tokens=0, latency_ms=0.0)

        handoff = {
            "component_name": "AuthenticationService",
            "interface_contracts": [
                {
                    "method": "POST",
                    "path": "/auth/login",
                    "spec_content": {
                        "request_body": {"shape": {"fields": [{"name": "username"}, {"name": "password"}]}},
                        "response_body": {"shape": {"fields": [{"name": "token"}, {"name": "expires_at"}]}},
                    },
                }
            ],
            "data_ownership": [{"entity_name": "CredentialStore"}],
            "brownfield_context": {
                "regression_test_anchors": [{"target_endpoint": "/auth/login"}],
            },
        }

        subagent = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff=handoff,
            modernization_language="C#",
        )

        real_deterministic = subagent._deterministic_fallback_generation
        deterministic_calls = {"count": 0}

        def _stage_deterministic(reason):
            deterministic_calls["count"] += 1
            if deterministic_calls["count"] == 1:
                return None, "Deterministic auth primary bypassed for semantic retry test"
            return real_deterministic(reason)

        subagent._deterministic_fallback_generation = Mock(side_effect=_stage_deterministic)
        result = subagent.run()

        self.assertNotIn("error", result)
        self.assertGreaterEqual(len(result.get("files", [])), 16)
        self.assertTrue(
            any(
                trace.get("attempt") == "deterministic_auth_slice"
                for trace in result.get("generation_diagnostics", {}).get("attempt_trace", [])
            )
        )
        semantic_retry_prompt = llm.invoke_with_tools.call_args_list[2].args[1]
        self.assertIn("SEMANTIC ACCEPTANCE FAILURE TO FIX", semantic_retry_prompt)
        self.assertIn("expires_at", semantic_retry_prompt)

    def test_subagent_prefers_deterministic_auth_generation_before_llm(self):
        llm = self._llm()

        handoff = {
            "component_name": "AuthenticationService",
            "interface_contracts": [
                {
                    "method": "POST",
                    "path": "/auth/login",
                    "spec_content": {
                        "request_body": {"shape": {"fields": [{"name": "username"}, {"name": "password"}]}},
                        "response_body": {"shape": {"fields": [{"name": "token"}, {"name": "expires_at"}]}},
                    },
                }
            ],
            "data_ownership": [{"entity_name": "CredentialStore"}],
            "brownfield_context": {
                "business_rules": [
                    {
                        "rule_id": "BR-001",
                        "statement": "Authenticate credentials and initiate secure application sessions.",
                    },
                    {
                        "rule_id": "BR-005",
                        "statement": "Deny access and apply lockout policy before entering customer workflows.",
                    },
                ],
                "regression_test_anchors": [{"target_endpoint": "/auth/login"}],
            },
        }

        result = DeveloperSubAgent(
            llm=llm,
            component={"name": "AuthenticationService", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize auth."},
            component_handoff=handoff,
            modernization_language="C#",
        ).run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "AuthenticationService")
        self.assertGreaterEqual(len(result.get("files", [])), 20)
        self.assertEqual(llm.invoke_with_tools.call_count, 0)
        self.assertEqual(llm.invoke_with_json_schema.call_count, 0)
        self.assertEqual(llm.invoke.call_count, 0)
        self.assertTrue(
            any(
                trace.get("attempt") == "deterministic_auth_slice_primary"
                for trace in result.get("generation_diagnostics", {}).get("attempt_trace", [])
            )
        )
        combined_code = "\n".join(str(file.get("code", "")) for file in result.get("files", []))
        repo_file = next(
            file for file in result.get("files", []) if str(file.get("path", "")).endswith("Data/PostgresUserCredentialRepository.cs")
        )
        repo_code = str(repo_file.get("code", ""))
        self.assertIn("JwtSecurityTokenHandler", combined_code)
        self.assertIn("IncrementFailedAttemptsAsync", combined_code)
        self.assertIn("DeactivateUserAsync", combined_code)
        self.assertIn("AUTH_TOKEN_SIGNING_KEY must be at least 32 bytes", combined_code)
        self.assertIn("ValidTableName", combined_code)
        self.assertIn("Invalid table name", combined_code)
        self.assertNotIn("update 0", repo_code)

    def test_subagent_prefers_deterministic_experience_shell_generation_before_llm(self):
        llm = self._llm()

        handoff = {
            "component_name": "ExperienceShell",
            "interface_contracts": [
                {"method": "GET", "path": "/experienceshell/splash"},
                {"method": "GET", "path": "/experienceshell/menu"},
                {"method": "GET", "path": "/experienceshell/mdi"},
            ],
            "brownfield_context": {
                "regression_test_anchors": [
                    {"target_endpoint": "/experienceshell/splash"},
                    {"target_endpoint": "/experienceshell/menu"},
                    {"target_endpoint": "/experienceshell/mdi"},
                ]
            },
        }

        result = DeveloperSubAgent(
            llm=llm,
            component={"name": "ExperienceShell", "type": "frontend", "language": "C#"},
            requirements={"executive_summary": "Modernize shell."},
            component_handoff=handoff,
            modernization_language="C#",
        ).run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "ExperienceShell")
        self.assertGreaterEqual(len(result.get("files", [])), 12)
        self.assertEqual(llm.invoke_with_tools.call_count, 0)
        self.assertEqual(llm.invoke_with_json_schema.call_count, 0)
        self.assertEqual(llm.invoke.call_count, 0)
        self.assertTrue(
            any(
                trace.get("attempt") == "deterministic_experience_shell_primary"
                for trace in result.get("generation_diagnostics", {}).get("attempt_trace", [])
            )
        )
        combined_code = "\n".join(str(file.get("code", "")) for file in result.get("files", []))
        self.assertIn("ExperienceShellRoutes", combined_code)
        self.assertIn("/experienceshell/splash", combined_code)
        self.assertIn("ExperienceShellService", combined_code)

    def test_subagent_prefers_deterministic_screen_scaffold_generation_before_llm(self):
        llm = self._llm()

        handoff = {
            "component_name": "CustomerPortal",
            "screen_contracts": [
                {
                    "screen_id": "frmcustomer",
                    "screen_name": "Customer Maintenance",
                    "contract_version": "1.0.0",
                    "fields": [
                        {
                            "id": "account_number",
                            "label": "Account Number",
                            "required": True,
                            "binding": {"path": "accountNumber"},
                        },
                        {
                            "id": "first_name",
                            "label": "First Name",
                            "required": False,
                            "binding": {"path": "firstName"},
                        },
                    ],
                    "events": [
                        {
                            "id": "evt_save",
                            "name": "Save Customer",
                            "trigger": {"source_element_id": "action_save", "event_type": "on_click"},
                            "steps": [
                                {"order": 1, "kind": "validate"},
                                {"order": 2, "kind": "call_api", "target": "POST /api/customers"},
                            ],
                        }
                    ],
                    "navigation": {
                        "default_route": "/ui/frmcustomer",
                        "opens": [{"screen_id": "customer_list", "route": "/customers"}],
                    },
                    "structure": {
                        "actions": [
                            {"id": "action_save", "label": "Save", "event_id": "evt_save"},
                        ]
                    },
                    "accessibility": {
                        "keyboard_navigation": True,
                        "label_association": True,
                        "tab_order_defined": True,
                    },
                }
            ],
            "ui_scaffold_contracts": [
                {
                    "screen_id": "frmcustomer",
                    "route": "/ui/frmcustomer",
                    "target_view_path": "Pages/Frmcustomer/Index.cshtml",
                    "state_model": {
                        "screen_state_type": "FrmcustomerState",
                        "field_ids": ["account_number", "first_name"],
                        "action_ids": ["action_save"],
                    },
                    "validation_wiring": [
                        {"field_id": "account_number", "rule_ids": ["VR-account_number-REQUIRED"]},
                    ],
                    "api_bindings": [
                        {"event_id": "evt_save", "targets": ["POST /api/customers"]},
                    ],
                    "annotations": ["UI_SCAFFOLD", "VISUAL_DESIGN_OUT_OF_SCOPE"],
                    "accessibility": {
                        "keyboard_navigation": True,
                        "label_association": True,
                        "tab_order_defined": True,
                    },
                    "source_contract_ref": "frmcustomer",
                }
            ],
        }

        result = DeveloperSubAgent(
            llm=llm,
            component={"name": "CustomerPortal", "type": "frontend", "language": "C#"},
            requirements={"executive_summary": "Generate customer maintenance UI scaffold."},
            component_handoff=handoff,
            modernization_language="C#",
        ).run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "CustomerPortal")
        self.assertEqual(llm.invoke_with_tools.call_count, 0)
        self.assertEqual(llm.invoke_with_json_schema.call_count, 0)
        self.assertEqual(llm.invoke.call_count, 0)
        self.assertTrue(
            any(
                trace.get("attempt") == "deterministic_screen_scaffold_primary"
                for trace in result.get("generation_diagnostics", {}).get("attempt_trace", [])
            )
        )
        combined_code = "\n".join(str(file.get("code", "")) for file in result.get("files", []))
        self.assertIn("UI_SCAFFOLD", combined_code)
        self.assertIn("/ui/frmcustomer", combined_code)
        self.assertIn("Pages/Frmcustomer/Index.cshtml", "\n".join(str(file.get("path", "")) for file in result.get("files", [])))
        self.assertIn(".ui_scaffold_package.json", "\n".join(str(file.get("path", "")) for file in result.get("files", [])))

    def test_subagent_uses_deterministic_auth_fallback_after_semantic_failures(self):
        llm = self._llm()
        llm.invoke_with_tools.return_value = Mock(
            content="",
            tool_calls=[],
            input_tokens=0,
            output_tokens=0,
            latency_ms=0.0,
        )
        invalid_payload = json.dumps(
            {
                "component_name": "IdentityGateway",
                "language": "C#",
                "framework": "ASP.NET Core 8",
                "files": [
                    {
                        "path": "IdentityGateway.csproj",
                        "description": "Project file",
                        "code": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                        "lines_of_code": 1,
                    },
                    {
                        "path": "Controllers/AuthController.cs",
                        "description": "Auth endpoint",
                        "code": "[HttpPost(\"/auth/login\")] public object Login(LoginRequest request) => new { token = \"dummy-token\" };",
                        "lines_of_code": 1,
                    },
                    {
                        "path": "Models/LoginModels.cs",
                        "description": "DTOs",
                        "code": "public record LoginRequest(string username, string password); public record LoginResponse(string token);",
                        "lines_of_code": 1,
                    },
                    {
                        "path": "Services/AuthService.cs",
                        "description": "Auth logic",
                        "code": "if (request.Username == \"admin\" && request.Password == \"password\") { return true; }",
                        "lines_of_code": 1,
                    },
                    {
                        "path": "Tests/LoginParityTests.cs",
                        "description": "Tests",
                        "code": "await client.PostAsync(\"/auth/login\", content);",
                        "lines_of_code": 1,
                    },
                ],
                "dependencies": [],
                "environment_variables": ["PORT"],
                "docker_support": True,
                "total_loc": 5,
                "notes": "Still shallow.",
            }
        )
        llm.invoke.side_effect = [
            Mock(content=invalid_payload, input_tokens=1, output_tokens=1, latency_ms=1.0),
            Mock(content="", input_tokens=1, output_tokens=1, latency_ms=1.0),
            Mock(content=invalid_payload, input_tokens=1, output_tokens=1, latency_ms=1.0),
            Mock(content="", input_tokens=1, output_tokens=1, latency_ms=1.0),
            Mock(content=invalid_payload, input_tokens=1, output_tokens=1, latency_ms=1.0),
        ]

        handoff = {
            "component_name": "IdentityGateway",
            "interface_contracts": [
                {
                    "method": "POST",
                    "path": "/auth/login",
                    "spec_content": {
                        "request_body": {
                            "shape": {"fields": [{"name": "username"}, {"name": "password"}]}
                        },
                        "response_body": {
                            "shape": {"fields": [{"name": "token"}, {"name": "expires_at"}]}
                        },
                    },
                }
            ],
            "brownfield_context": {
                "business_rules": [
                    {
                        "rule_id": "BR-LOGIN-001",
                        "statement": "Authenticate credentials and initiate a secure application session.",
                    }
                ],
                "regression_test_anchors": [
                    {
                        "target_endpoint": "/auth/login",
                        "expected_output": "Returns a token and expires_at for valid credentials.",
                    }
                ],
            },
            "data_ownership": [{"entity_name": "CredentialStore"}],
        }

        subagent = DeveloperSubAgent(
            llm=llm,
            component={"name": "IdentityGateway", "type": "api", "language": "C#"},
            requirements={"executive_summary": "Modernize the authentication login flow."},
            component_handoff=handoff,
            modernization_language="C#",
        )

        real_deterministic = subagent._deterministic_fallback_generation
        deterministic_calls = {"count": 0}

        def _stage_deterministic(reason):
            deterministic_calls["count"] += 1
            if deterministic_calls["count"] == 1:
                return None, "Deterministic auth primary bypassed for fallback test"
            return real_deterministic(reason)

        subagent._deterministic_fallback_generation = Mock(side_effect=_stage_deterministic)
        result = subagent.run()

        self.assertNotIn("error", result)
        self.assertEqual(result.get("component_name"), "IdentityGateway")
        self.assertTrue(any(file.get("path") == "Data/PostgresUserCredentialRepository.cs" for file in result.get("files", [])))
        self.assertTrue(any(file.get("path") == "Services/JwtTokenIssuer.cs" for file in result.get("files", [])))
        self.assertTrue(any(file.get("path") == ".dockerignore" for file in result.get("files", [])))
        combined_code = "\n".join(str(file.get("code", "")) for file in result.get("files", []))
        repo_file = next(
            file for file in result.get("files", []) if str(file.get("path", "")).endswith("Data/PostgresUserCredentialRepository.cs")
        )
        repo_code = str(repo_file.get("code", ""))
        self.assertIn("expires_at", combined_code)
        self.assertNotIn("dummy-token", combined_code)
        self.assertIn("JwtSecurityTokenHandler", combined_code)
        self.assertIn("IncrementFailedAttemptsAsync", combined_code)
        self.assertIn("DeactivateUserAsync", combined_code)
        self.assertIn("AUTH_TOKEN_SIGNING_KEY must be at least 32 bytes", combined_code)
        self.assertIn("ValidTableName", combined_code)
        self.assertIn("Invalid table name", combined_code)
        self.assertNotIn("update 0", repo_code)
        self.assertTrue(
            any(
                trace.get("attempt") == "deterministic_auth_slice"
                for trace in result.get("generation_diagnostics", {}).get("attempt_trace", [])
            )
        )


if __name__ == "__main__":
    unittest.main()
