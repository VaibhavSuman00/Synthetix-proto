import json
import unittest
from unittest.mock import Mock

from agents.database_engineer import DatabaseEngineerAgent


class DatabaseEngineerAgentTest(unittest.TestCase):
    def _state(self):
        return {
            "use_case": "database_conversion",
            "database_source": "Access",
            "database_target": "PostgreSQL",
            "database_schema": "CREATE TABLE Customers (Id INT, Name TEXT);",
            "analyst_output": {"executive_summary": "Modernize the legacy database."},
            "architect_output": {"overview": "Move to PostgreSQL with service boundaries."},
        }

    def _payload(self):
        return {
            "migration_summary": "Migrate the legacy customer table to PostgreSQL with validation gates.",
            "source_engine": "Access",
            "target_engine": "PostgreSQL",
            "schema_assessment": {
                "tables": 1,
                "indexes": 0,
                "constraints": 1,
                "risk_notes": ["Legacy schema lacks explicit foreign keys."],
            },
            "migration_plan": [
                {
                    "step": "Extract source schema",
                    "description": "Export the current Access schema and normalize identifiers.",
                    "risk": "medium",
                }
            ],
            "generated_scripts": [
                {
                    "name": "001_create_customers.sql",
                    "type": "ddl",
                    "sql": "CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);",
                }
            ],
            "data_validation_checks": ["Compare row counts before and after migration."],
            "rollback_strategy": "Restore from pre-migration snapshot and replay validation checks.",
        }

    def test_run_prefers_structured_schema_output(self):
        llm = Mock()
        llm.invoke_with_json_schema.return_value = Mock(
            content=json.dumps(self._payload()),
            input_tokens=9,
            output_tokens=11,
            latency_ms=12.0,
        )
        agent = DatabaseEngineerAgent(llm)

        result = agent.run(self._state())

        self.assertEqual(result.status, "success")
        self.assertEqual(result.output.get("target_engine"), "PostgreSQL")
        llm.invoke_with_json_schema.assert_called_once()
        llm.invoke.assert_not_called()

    def test_run_falls_back_to_plain_invoke_when_schema_generation_fails(self):
        llm = Mock()
        llm.invoke_with_json_schema.side_effect = RuntimeError("schema unavailable")
        llm.invoke.return_value = Mock(
            content=json.dumps(self._payload()),
            input_tokens=3,
            output_tokens=4,
            latency_ms=5.0,
        )
        agent = DatabaseEngineerAgent(llm)

        result = agent.run(self._state())

        self.assertEqual(result.status, "success")
        self.assertEqual(result.tokens_used, 7)
        llm.invoke_with_json_schema.assert_called_once()
        llm.invoke.assert_called_once()


if __name__ == "__main__":
    unittest.main()
