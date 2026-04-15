import json
import unittest
from unittest.mock import Mock

from agents.system_intelligence import SystemIntelligenceAgent


class SystemIntelligenceAgentTest(unittest.TestCase):
    def test_output_schema_is_strict_compatible(self):
        def _walk(node):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIn("additionalProperties", node)
                    self.assertFalse(node.get("additionalProperties"))
                for value in node.values():
                    _walk(value)
            elif isinstance(node, list):
                for value in node:
                    _walk(value)

        _walk(SystemIntelligenceAgent.OUTPUT_SCHEMA)

    def _state(self):
        return {
            "business_objectives": "Modernize the system with minimal regression risk.",
            "use_case": "code_modernization",
            "modernization_language": "C#",
            "database_source": "Access",
            "database_target": "PostgreSQL",
            "database_schema": "CREATE TABLE users(id INT);",
            "sil_discovery": {
                "repo_root": "/tmp/repo",
                "scanned_files": 12,
                "language_counts": {"vb6": 8, "bas": 4},
            },
        }

    def _structured_payload(self):
        return {
            "system_context_model": {
                "version": "1.0",
                "summary": "Detected one module and one database table dependency.",
                "nodes": [
                    {
                        "id": "module:frmLogin1",
                        "type": "Module",
                        "name": "frmLogin1",
                        "metadata": {},
                        "confidence": 0.92,
                        "provenance": [{"file": "frmLogin1.frm", "line": 1, "evidence": "Form declaration"}],
                    }
                ],
                "edges": [],
                "unknowns": ["Runtime COM registrations were not available from static analysis."],
            },
            "convention_profile": {
                "version": "1.0",
                "summary": "Forms use VB6 event handlers and imperative error handling.",
                "rules": [],
                "lint_recommendations": ["Introduce explicit exception handling boundaries."],
                "scaffold_templates": ["aspnet-minimal-api"],
            },
            "health_assessment": {
                "version": "1.0",
                "summary": "Legacy code has moderate modernization risk.",
                "scores": {
                    "maintainability": 45,
                    "security": 50,
                    "reliability": 48,
                    "testability": 35,
                },
                "hotspots": [],
                "risks": [],
            },
            "remediation_backlog": [],
        }

    def test_run_prefers_structured_schema_output(self):
        llm = Mock()
        llm.invoke_with_json_schema.return_value = Mock(
            content=json.dumps(self._structured_payload()),
            input_tokens=10,
            output_tokens=20,
            latency_ms=30.0,
        )
        agent = SystemIntelligenceAgent(llm)

        result = agent.run(self._state())

        self.assertEqual(result.status, "success")
        self.assertEqual(result.output.get("system_context_model", {}).get("summary"), self._structured_payload()["system_context_model"]["summary"])
        llm.invoke_with_json_schema.assert_called_once()
        llm.invoke.assert_not_called()

    def test_run_falls_back_to_plain_invoke_when_schema_path_fails(self):
        llm = Mock()
        llm.invoke_with_json_schema.side_effect = RuntimeError("schema unavailable")
        llm.invoke.return_value = Mock(
            content=json.dumps(self._structured_payload()),
            input_tokens=4,
            output_tokens=6,
            latency_ms=8.0,
        )
        agent = SystemIntelligenceAgent(llm)

        result = agent.run(self._state())

        self.assertEqual(result.status, "success")
        self.assertEqual(result.tokens_used, 10)
        llm.invoke_with_json_schema.assert_called_once()
        llm.invoke.assert_called_once()


if __name__ == "__main__":
    unittest.main()
