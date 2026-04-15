"""
Agent 6: Database Engineer Agent
Designs and generates migration artifacts for database modernization tasks.
"""

from __future__ import annotations

import json
from typing import Any

from .base import AgentResult, BaseAgent


class DatabaseEngineerAgent(BaseAgent):
    OUTPUT_SCHEMA = {
        "type": "object",
        "properties": {
            "migration_summary": {"type": "string"},
            "source_engine": {"type": "string"},
            "target_engine": {"type": "string"},
            "schema_assessment": {
                "type": "object",
                "properties": {
                    "tables": {"type": "number"},
                    "indexes": {"type": "number"},
                    "constraints": {"type": "number"},
                    "risk_notes": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["tables", "indexes", "constraints", "risk_notes"],
                "additionalProperties": False,
            },
            "migration_plan": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "step": {"type": "string"},
                        "description": {"type": "string"},
                        "risk": {"type": "string"},
                    },
                    "required": ["step", "description", "risk"],
                    "additionalProperties": False,
                },
            },
            "generated_scripts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "type": {"type": "string"},
                        "sql": {"type": "string"},
                    },
                    "required": ["name", "type", "sql"],
                    "additionalProperties": False,
                },
            },
            "data_validation_checks": {"type": "array", "items": {"type": "string"}},
            "rollback_strategy": {"type": "string"},
        },
        "required": [
            "migration_summary",
            "source_engine",
            "target_engine",
            "schema_assessment",
            "migration_plan",
            "generated_scripts",
            "data_validation_checks",
            "rollback_strategy",
        ],
        "additionalProperties": False,
    }

    @property
    def name(self) -> str:
        return "Database Engineer Agent"

    @property
    def stage(self) -> int:
        return 6

    @property
    def system_prompt(self) -> str:
        return """You are a Senior Database Engineer Agent in a software modernization pipeline.
Your job is to produce concrete migration artifacts and schema recommendations.

You MUST respond with valid JSON in this exact structure:
{
  "migration_summary": "string",
  "source_engine": "string",
  "target_engine": "string",
  "schema_assessment": {
    "tables": number,
    "indexes": number,
    "constraints": number,
    "risk_notes": ["string", ...]
  },
  "migration_plan": [
    {
      "step": "string",
      "description": "string",
      "risk": "low|medium|high"
    }
  ],
  "generated_scripts": [
    {
      "name": "string",
      "type": "ddl|dml|validation|rollback",
      "sql": "string"
    }
  ],
  "data_validation_checks": ["string", ...],
  "rollback_strategy": "string"
}

Prefer executable SQL scripts and pragmatic migration sequencing.
Respond ONLY with JSON, no additional text."""

    def build_user_message(self, state: dict[str, Any]) -> str:
        analyst = state.get("analyst_output", {})
        architect = state.get("architect_output", {})
        source_engine = str(state.get("database_source", "")).strip() or "legacy_db"
        target_engine = str(state.get("database_target", "")).strip() or "target_db"
        schema_input = str(state.get("database_schema", "")).strip()
        use_case = str(state.get("use_case", "business_objectives")).strip().lower()
        schema_excerpt = self._truncate_text(schema_input, max_chars=2400)

        return f"""Generate database migration artifacts for this task.

USE CASE:
{use_case}

SOURCE ENGINE:
{source_engine}

TARGET ENGINE:
{target_engine}

LEGACY SCHEMA / SQL INPUT:
```sql
{schema_excerpt}
```

ANALYST REQUIREMENTS:
{self._json_for_prompt(analyst, max_chars=3000, max_depth=3, max_items=12, max_str=260)}

ARCHITECTURE CONTEXT:
{self._json_for_prompt(architect, max_chars=3000, max_depth=3, max_items=12, max_str=260)}

If use_case is not database_conversion, still provide database hardening/migration guidance for persistence layers."""

    def parse_output(self, raw: str) -> dict[str, Any]:
        return self.extract_json(raw)

    def run(self, state: dict[str, Any]) -> AgentResult:
        self._logs = []
        self.log(f"[{self.name}] Starting execution...")
        user_msg = self.build_user_message(state)
        raw_response = ""

        try:
            response = self.llm.invoke_with_json_schema(
                self.effective_system_prompt(state),
                user_msg,
                schema_name="database_engineer_output",
                schema=self.OUTPUT_SCHEMA,
                schema_description="Database migration plan with schema assessment, scripts, validation checks, and rollback strategy.",
            )
            raw_response = str(response.content or "")
            self.log(f"[{self.name}] Received structured response ({response.output_tokens} tokens, {response.latency_ms:.0f}ms)")
        except Exception as schema_exc:
            self.log(f"[{self.name}] Structured response failed, retrying plain response path: {schema_exc}")
            try:
                response = self.llm.invoke(self.effective_system_prompt(state), user_msg)
                raw_response = str(response.content or "")
                self.log(f"[{self.name}] Received fallback response ({response.output_tokens} tokens, {response.latency_ms:.0f}ms)")
            except Exception as exc:
                self.log(f"[{self.name}] ERROR: {exc}")
                return AgentResult(
                    agent_name=self.name,
                    stage=self.stage,
                    status="error",
                    summary=f"Agent failed: {exc}",
                    output={"error": str(exc)},
                    raw_response=raw_response,
                    logs=self._logs.copy(),
                )

        try:
            parsed = self.parse_output(raw_response)
            self.log(f"[{self.name}] Output parsed successfully")
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="success",
                summary=self._build_summary(parsed),
                output=parsed,
                raw_response=raw_response,
                tokens_used=response.input_tokens + response.output_tokens,
                latency_ms=response.latency_ms,
                logs=self._logs.copy(),
            )
        except Exception as exc:
            self.log(f"[{self.name}] ERROR: {exc}")
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="error",
                summary=f"Agent failed: {exc}",
                output={"error": str(exc)},
                raw_response=raw_response,
                logs=self._logs.copy(),
            )

    def _build_summary(self, parsed: dict[str, Any]) -> str:
        scripts = len(parsed.get("generated_scripts", []))
        steps = len(parsed.get("migration_plan", []))
        source = parsed.get("source_engine", "source")
        target = parsed.get("target_engine", "target")
        return f"Prepared DB migration plan ({steps} steps, {scripts} scripts) {source} -> {target}"
