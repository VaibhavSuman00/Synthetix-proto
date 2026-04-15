"""
Agent 4: UI Scaffold Agent

Synthesizes deterministic structural UI scaffolds from Screen Contracts before
general Developer implementation runs.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .base import AgentResult, BaseAgent
from utils.developer_dispatch import build_component_scoped_handoff
from utils.developer_templates import build_deterministic_ui_scaffold_artifact
from utils.render_profiles import build_ui_render_agent_prompt, load_default_render_profile, summarize_render_profile


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


class UIScaffoldAgent(BaseAgent):
    @property
    def name(self) -> str:
        return "UI Scaffold Agent"

    @property
    def stage(self) -> int:
        return 4

    @property
    def system_prompt(self) -> str:
        return build_ui_render_agent_prompt(load_default_render_profile())

    def build_user_message(self, state: dict[str, Any]) -> str:
        package = self._architect_handoff_from_state(state)
        profile = load_default_render_profile()
        return (
            "Generate deterministic UI scaffolds from architect handoff Screen Contracts.\n"
            f"Available component specs: {len(_as_list(package.get('component_specs')))}\n"
            f"Render profile: {summarize_render_profile(profile)}"
        )

    def parse_output(self, raw: str) -> dict[str, Any]:
        return {}

    @staticmethod
    def _architect_handoff_from_state(state: dict[str, Any]) -> dict[str, Any]:
        if isinstance(state.get("architect_handoff_package", {}), dict) and state.get("architect_handoff_package"):
            return state.get("architect_handoff_package", {})
        architect_output = _as_dict(state.get("architect_output"))
        if isinstance(architect_output.get("architect_handoff_package", {}), dict):
            return architect_output.get("architect_handoff_package", {})
        return {}

    @staticmethod
    def _eligible_frontend_specs(package: dict[str, Any]) -> list[dict[str, Any]]:
        specs = _as_list(package.get("component_specs"))
        eligible: list[dict[str, Any]] = []
        for spec in specs:
            if not isinstance(spec, dict):
                continue
            component_name = str(spec.get("component_name", "")).strip()
            if not component_name:
                continue
            scoped = build_component_scoped_handoff(package, component_name)
            if _as_list(scoped.get("screen_contracts")) and _as_list(scoped.get("ui_scaffold_contracts")):
                eligible.append(spec)
        return eligible

    def run(self, state: dict[str, Any]) -> AgentResult:
        self._logs = []
        package = self._architect_handoff_from_state(state)
        if not package:
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="error",
                summary="UI scaffolding failed: architect handoff package is missing",
                output={"error": "architect_handoff_package missing"},
                raw_response="",
                logs=self._logs.copy(),
            )

        modernization_language = str(state.get("modernization_language", "")).strip()
        implementations: list[dict[str, Any]] = []
        component_summaries: list[dict[str, Any]] = []
        skipped_components: list[dict[str, Any]] = []
        total_loc = 0
        total_files = 0
        total_screens = 0

        eligible_specs = self._eligible_frontend_specs(package)
        if not eligible_specs:
            output = {
                "scaffold_summary": "No screen-driven frontend components required scaffolding.",
                "implementations": [],
                "total_components": 0,
                "total_files": 0,
                "total_loc": 0,
                "total_screens": 0,
                "execution": {
                    "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "eligible_components": [],
                    "skipped_components": [],
                },
            }
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="success",
                summary=output["scaffold_summary"],
                output=output,
                raw_response="",
                logs=self._logs.copy(),
            )

        self.log(f"[{self.name}] Evaluating {len(eligible_specs)} frontend component(s) for screen scaffolding...")
        for spec in eligible_specs:
            component_name = str(spec.get("component_name", "")).strip()
            component_handoff = build_component_scoped_handoff(package, component_name)
            component = {
                "name": component_name,
                "service": component_name,
                "type": "frontend",
                "language": modernization_language or "C#",
                "framework": "ASP.NET Core Razor Pages",
                "description": str(spec.get("responsibility", "")).strip(),
            }
            artifact = build_deterministic_ui_scaffold_artifact(
                component,
                component_handoff,
                modernization_language=modernization_language,
            )
            if not isinstance(artifact, dict):
                skipped_components.append(
                    {
                        "component_name": component_name,
                        "reason": "No deterministic screen scaffold profile matched the scoped handoff.",
                    }
                )
                self.log(f"[{self.name}] Skipped {component_name}: no screen scaffold profile detected.")
                continue

            file_count = len(_as_list(artifact.get("files")))
            screen_count = len(_as_list(component_handoff.get("screen_contracts")))
            total_files += file_count
            total_loc += int(artifact.get("total_loc", 0) or 0)
            total_screens += screen_count
            implementations.append(artifact)
            component_summaries.append(
                {
                    "component_name": component_name,
                    "screen_count": screen_count,
                    "file_count": file_count,
                    "generation_trace": str(artifact.get("generation_trace", "")).strip(),
                }
            )
            self.log(
                f"[{self.name}] Scaffolded {component_name} "
                f"({screen_count} screens, {file_count} files, {artifact.get('total_loc', 0)} LOC)"
            )

        if not implementations:
            output = {
                "error": "No screen-driven frontend components produced scaffold output",
                "implementations": [],
                "total_components": 0,
                "total_files": 0,
                "total_loc": 0,
                "total_screens": 0,
                "execution": {
                    "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "eligible_components": [str(spec.get("component_name", "")).strip() for spec in eligible_specs],
                    "skipped_components": skipped_components,
                },
            }
            return AgentResult(
                agent_name=self.name,
                stage=self.stage,
                status="error",
                summary="UI scaffolding failed: no eligible screen-driven frontend scaffolds were produced",
                output=output,
                raw_response="",
                logs=self._logs.copy(),
            )

        output = {
            "scaffold_summary": (
                f"Generated UI scaffolds for {len(implementations)} component(s) "
                f"covering {total_screens} screen contract(s)."
            ),
            "render_profile": {
                "profile_id": str(load_default_render_profile().get("profile_id", "")).strip(),
                "profile_version": str(load_default_render_profile().get("profile_version", "")).strip(),
            },
            "implementations": implementations,
            "total_components": len(implementations),
            "total_files": total_files,
            "total_loc": total_loc,
            "total_screens": total_screens,
            "execution": {
                "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "eligible_components": [str(spec.get("component_name", "")).strip() for spec in eligible_specs],
                "component_summaries": component_summaries,
                "skipped_components": skipped_components,
            },
        }
        return AgentResult(
            agent_name=self.name,
            stage=self.stage,
            status="success",
            summary=(
                f"Generated {total_loc} LOC of UI scaffolds across "
                f"{total_files} files for {len(implementations)} component(s)"
            ),
            output=output,
            raw_response="",
            logs=self._logs.copy(),
        )
