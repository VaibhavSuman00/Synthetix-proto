"""
Agent 2: Planning Agent
Transforms Analyst output into epics, stories, sprint plans, and downstream tracker payloads.
"""

from __future__ import annotations

from typing import Any
import copy

from .base import AgentResult, BaseAgent
from utils.planning_artifact import build_deterministic_planning_output, finalize_planning_output


def _close_object_schemas(node: Any) -> Any:
    if isinstance(node, dict):
        if node.get("type") == "object":
            node["additionalProperties"] = False
        for value in node.values():
            _close_object_schemas(value)
    elif isinstance(node, list):
        for value in node:
            _close_object_schemas(value)
    return node


PLANNING_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["metadata", "epics", "stories", "sprint_plan", "linear_payload"],
    "properties": {
        "schema_version": {"type": "string"},
        "engagement_id": {"type": "string"},
        "generated_at": {"type": "string"},
        "metadata": {
            "type": "object",
            "required": ["project_name", "epic_count", "story_count", "sprint_count"],
            "properties": {
                "project_name": {"type": "string"},
                "source_stage": {"type": "integer"},
                "epic_count": {"type": "integer"},
                "story_count": {"type": "integer"},
                "sprint_count": {"type": "integer"},
                "open_question_count": {"type": "integer"},
                "risk_count": {"type": "integer"},
                "planning_mode": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "epics": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["epic_id", "title", "story_ids"],
                "properties": {
                    "epic_id": {"type": "string"},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                    "goal": {"type": "string"},
                    "service_domain": {"type": ["string", "null"]},
                    "story_ids": {"type": "array", "items": {"type": "string"}},
                    "source_requirement_ids": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "string"},
                    "story_count": {"type": "integer"},
                    "total_points": {"type": "integer"},
                },
                "additionalProperties": False,
            },
        },
        "stories": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["story_id", "epic_id", "title"],
                "properties": {
                    "story_id": {"type": "string"},
                    "epic_id": {"type": "string"},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                    "priority": {"type": "string"},
                    "story_points": {"type": "integer"},
                    "source_requirement_ids": {"type": "array", "items": {"type": "string"}},
                    "dependencies": {"type": "array", "items": {"type": "string"}},
                    "risk_flags": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "string"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                    "sprint_assignment": {"type": ["string", "null"]},
                },
                "additionalProperties": False,
            },
        },
        "sprint_plan": {
            "type": "object",
            "required": ["selected_sprint_id", "sprints"],
            "properties": {
                "planning_horizon": {"type": "string"},
                "cadence": {"type": "string"},
                "selected_sprint_id": {"type": "string"},
                "sprints": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["sprint_id", "name", "story_ids", "hitl_gate"],
                        "properties": {
                            "sprint_id": {"type": "string"},
                            "name": {"type": "string"},
                            "goal": {"type": "string"},
                            "story_ids": {"type": "array", "items": {"type": "string"}},
                            "epic_ids": {"type": "array", "items": {"type": "string"}},
                            "total_story_points": {"type": "integer"},
                            "total_points": {"type": "integer"},
                            "capacity_story_points": {"type": "integer"},
                            "capacity_points": {"type": "integer"},
                            "duration_weeks": {"type": "integer"},
                            "dependency_sprint_ids": {"type": "array", "items": {"type": "string"}},
                            "confidence": {"type": "string"},
                            "hitl_gate": {
                                "type": "object",
                                "required": ["status"],
                                "properties": {
                                    "status": {"type": "string"},
                                    "decision": {"type": ["string", "null"]},
                                    "decided_by": {"type": ["string", "null"]},
                                    "decided_at": {"type": ["string", "null"]},
                                    "reviewer_notes": {"type": ["string", "null"]},
                                },
                                "additionalProperties": False,
                            },
                        },
                        "additionalProperties": False,
                    },
                },
            },
            "additionalProperties": False,
        },
        "linear_payload": {
            "type": "object",
            "properties": {
                "workspace_key": {"type": "string"},
                "visibility_labels": {"type": "array", "items": {"type": "string"}},
                "selected_cycle_id": {"type": ["string", "null"]},
                "selected_cycle_gate_status": {"type": ["string", "null"]},
                "projects": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "project_id": {"type": "string"},
                            "external_id": {"type": "string"},
                            "name": {"type": "string"},
                            "title": {"type": "string"},
                            "description": {"type": "string"},
                            "story_count": {"type": "integer"},
                            "total_points": {"type": "integer"},
                        },
                        "additionalProperties": False,
                    },
                },
                "issues": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "issue_id": {"type": "string"},
                            "external_id": {"type": "string"},
                            "identifier": {"type": "string"},
                            "title": {"type": "string"},
                            "description": {"type": "string"},
                            "project_id": {"type": "string"},
                            "project_name": {"type": "string"},
                            "cycle_id": {"type": "string"},
                            "sprint_assignment": {"type": ["string", "null"]},
                            "labels": {"type": "array", "items": {"type": "string"}},
                            "estimate": {"type": "integer"},
                            "story_points": {"type": "integer"},
                            "priority": {"type": "integer"},
                            "state": {"type": "string"},
                        },
                        "additionalProperties": False,
                    },
                },
                "cycles": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "cycle_id": {"type": "string"},
                            "external_id": {"type": "string"},
                            "name": {"type": "string"},
                            "goal": {"type": "string"},
                            "issue_ids": {"type": "array", "items": {"type": "string"}},
                            "total_story_points": {"type": "integer"},
                            "total_points": {"type": "integer"},
                            "capacity_story_points": {"type": "integer"},
                            "capacity_points": {"type": "integer"},
                        },
                        "additionalProperties": False,
                    },
                },
            },
            "additionalProperties": False,
        },
        "plan_version": {"type": "string"},
        "payload_hash": {"type": "string"},
    },
    "additionalProperties": False,
}

PLANNING_OUTPUT_SCHEMA = _close_object_schemas(PLANNING_OUTPUT_SCHEMA)


class PlanningAgent(BaseAgent):
    def _has_existing_engagement_context(self, state: dict[str, Any]) -> bool:
        planning_output = state.get("planning_output", {}) if isinstance(state.get("planning_output", {}), dict) else {}
        has_plan = bool(planning_output.get("stories")) and bool(
            isinstance(planning_output.get("sprint_plan", {}), dict) and planning_output.get("sprint_plan", {}).get("sprints")
        )
        if not has_plan:
            return False
        architect_handoff = state.get("architect_handoff_package", {}) if isinstance(state.get("architect_handoff_package", {}), dict) else {}
        architect_output = state.get("architect_output", {}) if isinstance(state.get("architect_output", {}), dict) else {}
        return bool(architect_handoff) or bool(architect_output.get("architect_handoff_package")) or bool(architect_output.get("architect_package"))

    @property
    def name(self) -> str:
        return "Planning Agent"

    @property
    def stage(self) -> int:
        return 2

    @property
    def system_prompt(self) -> str:
        return """You are the Synthetix Planning Agent.
You convert Analyst output into a structured sprint-planning package that becomes the gated handoff to Architect.

Return valid JSON only with this shape:
{
  "schema_version": "1.1",
  "engagement_id": "string",
  "generated_at": "ISO-8601 string",
  "metadata": {
    "project_name": "string",
    "source_stage": 1,
    "epic_count": 0,
    "story_count": 0,
    "sprint_count": 0,
    "open_question_count": 0,
    "risk_count": 0,
    "planning_mode": "core_planning_agent"
  },
  "epics": [
    {
      "epic_id": "EPIC-001",
      "title": "string",
      "summary": "string",
      "goal": "string",
      "story_ids": ["STORY-001"],
      "source_requirement_ids": ["FR-001"],
      "confidence": "HIGH|MEDIUM|LOW"
    }
  ],
  "stories": [
    {
      "story_id": "STORY-001",
      "epic_id": "EPIC-001",
      "title": "string",
      "description": "string",
      "acceptance_criteria": ["string"],
      "priority": "P0|P1|P2",
      "story_points": 5,
      "source_requirement_ids": ["FR-001"],
      "dependencies": ["STORY-000"],
      "risk_flags": ["HIGH"],
      "confidence": "HIGH|MEDIUM|LOW",
      "labels": ["synthetix", "planning"],
      "sprint_assignment": "SPRINT-01|null"
    }
  ],
  "sprint_plan": {
    "planning_horizon": "string",
    "cadence": "2wk_sprints",
    "selected_sprint_id": "SPRINT-01",
    "sprints": [
      {
        "sprint_id": "SPRINT-01",
        "name": "Sprint 1",
        "goal": "string",
        "story_ids": ["STORY-001"],
        "epic_ids": ["EPIC-001"],
        "total_story_points": 10,
        "capacity_story_points": 24,
        "duration_weeks": 2,
        "dependency_sprint_ids": [],
        "confidence": "HIGH|MEDIUM|LOW",
        "hitl_gate": {
          "status": "PENDING|APPROVED|MODIFICATION_REQUESTED|ON_HOLD",
          "decision": "GO|MODIFY|HOLD|null",
          "decided_by": "string|null",
          "decided_at": "string|null",
          "reviewer_notes": "string|null"
        }
      }
    ]
  },
  "linear_payload": {
    "workspace_key": "string",
    "visibility_labels": ["string"],
    "selected_cycle_id": "SPRINT-01|null",
    "selected_cycle_gate_status": "PENDING|APPROVED|null",
    "projects": [{"project_id":"EPIC-001","external_id":"EPIC-001","name":"string","title":"string","description":"string"}],
    "issues": [{"issue_id":"STORY-001","external_id":"STORY-001","identifier":"STORY-001","title":"string","description":"string","project_id":"EPIC-001","project_name":"string","cycle_id":"SPRINT-01","sprint_assignment":"SPRINT-01|null","labels":["synthetix"],"estimate":5,"story_points":5,"priority":1,"state":"planned"}],
    "cycles": [{"cycle_id":"SPRINT-01","external_id":"SPRINT-01","name":"Sprint 1","goal":"string","issue_ids":["STORY-001"],"total_story_points":10,"capacity_story_points":24}]
  }
}

Rules:
- Preserve every approved Analyst requirement in at least one story.
- The Planning artifact is the system-of-record for sprint HITL state; default every sprint gate to PENDING.
- Keep the first sprint architect-ready: it should be a coherent slice Architect can design against.
- Do not invent delivery authorization; only propose scope and sequencing.
- Prefer concrete epics/stories over generic buckets.
Respond only with JSON."""

    def build_user_message(self, state: dict[str, Any]) -> str:
        analyst_output = state.get("analyst_output", {}) if isinstance(state.get("analyst_output", {}), dict) else {}
        prior_planning = state.get("planning_output", {}) if isinstance(state.get("planning_output", {}), dict) else {}
        architect_handoff = state.get("architect_handoff_package", {}) if isinstance(state.get("architect_handoff_package", {}), dict) else {}
        if not architect_handoff:
            architect_output = state.get("architect_output", {}) if isinstance(state.get("architect_output", {}), dict) else {}
            architect_handoff = architect_output.get("architect_handoff_package", {}) if isinstance(architect_output.get("architect_handoff_package", {}), dict) else {}
        deterministic = build_deterministic_planning_output(state)
        analyst_compact = self._json_for_prompt(
            analyst_output,
            max_chars=10000,
            max_depth=4,
            max_items=20,
            max_str=420,
        )
        draft_compact = self._json_for_prompt(
            deterministic,
            max_chars=9000,
            max_depth=4,
            max_items=20,
            max_str=420,
        )
        prior_planning_compact = self._json_for_prompt(
            prior_planning,
            max_chars=7000,
            max_depth=4,
            max_items=16,
            max_str=360,
        )
        architect_compact = self._json_for_prompt(
            architect_handoff,
            max_chars=7000,
            max_depth=4,
            max_items=16,
            max_str=360,
        )
        if self._has_existing_engagement_context(state):
            return (
                "Refresh the planning artifact for an existing engagement.\n\n"
                "Do not reintroduce discovery or architecture-definition stories that have already been completed.\n"
                "Preserve grounded sprint/story scope unless there is explicit evidence to refine naming, sprint goals, or tracker fields.\n"
                "Carry forward unresolved analyst open questions unless they are explicitly resolved in the provided context.\n\n"
                f"ANALYST OUTPUT:\n{analyst_compact}\n\n"
                f"PRIOR PLANNING OUTPUT:\n{prior_planning_compact}\n\n"
                f"ARCHITECT HANDOFF CONTEXT:\n{architect_compact}\n\n"
                f"ENGAGEMENT-AWARE DRAFT:\n{draft_compact}"
            )
        return (
            "Generate the core planning artifact from the Analyst output.\n\n"
            f"ANALYST OUTPUT:\n{analyst_compact}\n\n"
            "Use the deterministic draft as a structural baseline. You may improve naming, grouping, and sprint goals, "
            "but do not drop requirements or fabricate approval state.\n\n"
            f"DETERMINISTIC DRAFT:\n{draft_compact}"
        )

    def parse_output(self, raw: str) -> dict[str, Any]:
        return self.extract_json(raw)

    def _normalize_output(self, parsed: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        baseline = build_deterministic_planning_output(state)
        if not isinstance(parsed, dict):
            return baseline
        merged = copy.deepcopy(baseline)
        for key in ("metadata", "epics", "stories", "sprint_plan", "linear_payload"):
            if key in parsed:
                merged[key] = parsed.get(key)
        merged["schema_version"] = str(parsed.get("schema_version") or merged.get("schema_version") or "1.1")
        merged["engagement_id"] = str(parsed.get("engagement_id") or merged.get("engagement_id") or "")
        merged["generated_at"] = str(parsed.get("generated_at") or merged.get("generated_at") or "")
        merged["plan_version"] = str(parsed.get("plan_version") or merged.get("plan_version") or "")
        merged["payload_hash"] = str(parsed.get("payload_hash") or merged.get("payload_hash") or "")
        if not merged.get("stories"):
            return baseline
        return finalize_planning_output(merged, state.get("analyst_output", {}) if isinstance(state.get("analyst_output", {}), dict) else {})

    def run(self, state: dict[str, Any]) -> AgentResult:
        self._logs = []
        self.log(f"[{self.name}] Starting execution...")
        raw_response = ""
        deterministic = build_deterministic_planning_output(state)
        if self._has_existing_engagement_context(state):
            self.log(f"[{self.name}] Existing engagement planning + architect context detected; refreshing deterministic plan instead of regenerating scope.")
            summary = self._build_summary(deterministic)
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="success",
                summary=summary,
                output=deterministic,
                raw_response="",
                logs=self._logs.copy(),
            )
        model_override = self._openai_model_override("PLANNING_OPENAI_MODEL", "gpt-5")
        active_model = model_override or self.llm.config.get_model()
        self.log(f"[{self.name}] Sending request to LLM ({active_model})...")
        try:
            response = self.llm.invoke_with_json_schema(
                self.effective_system_prompt(state),
                self.build_user_message(state),
                schema_name="planning_agent_output",
                schema=PLANNING_OUTPUT_SCHEMA,
                schema_description="Core sprint planning artifact with epics, stories, sprint slices, and tracker payload.",
                model_override=model_override,
            )
            raw_response = str(response.content or "")
            self.log(f"[{self.name}] Received response ({response.output_tokens} tokens, {response.latency_ms:.0f}ms)")
            try:
                parsed = self._normalize_output(self.parse_output(raw_response), state)
            except Exception as parse_exc:
                self.log(f"[{self.name}] Structured parse failed; using deterministic planning fallback: {parse_exc}")
                parsed = deterministic
            summary = self._build_summary(parsed)
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="success",
                summary=summary,
                output=parsed,
                raw_response=raw_response,
                tokens_used=response.input_tokens + response.output_tokens,
                latency_ms=response.latency_ms,
                logs=self._logs.copy(),
            )
        except Exception as exc:
            self.log(f"[{self.name}] Falling back to deterministic planning output: {exc}")
            parsed = deterministic
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="warning",
                summary=self._build_summary(parsed),
                output=parsed,
                raw_response=raw_response,
                logs=self._logs.copy(),
            )

    def _build_summary(self, output: dict[str, Any]) -> str:
        epics = len(output.get("epics", [])) if isinstance(output.get("epics", []), list) else 0
        stories = len(output.get("stories", [])) if isinstance(output.get("stories", []), list) else 0
        sprint_plan = output.get("sprint_plan", {}) if isinstance(output.get("sprint_plan", {}), dict) else {}
        sprints = len(sprint_plan.get("sprints", [])) if isinstance(sprint_plan.get("sprints", []), list) else 0
        selected = str(sprint_plan.get("selected_sprint_id", "")).strip()
        return f"Generated plan with {epics} epics, {stories} stories, and {sprints} sprints. Selected sprint: {selected or 'n/a'}."
