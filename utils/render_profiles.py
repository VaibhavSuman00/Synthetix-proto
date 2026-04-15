from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import jsonschema
from referencing import Registry, Resource


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
PROFILE_DIR = ROOT / "contracts" / "render_profiles"
PROMPT_DIR = ROOT / "prompts"
ASSET_DIR = ROOT / "assets" / "ui"
SCHEMA_FILE = SCHEMA_DIR / "render_profile_v1.schema.json"
DEFAULT_RENDER_PROFILE_ID = "enterprise-neutral"


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _schema_registry() -> Registry:
    registry = Registry()
    for schema_file in SCHEMA_DIR.glob("*.json"):
        payload = _load_json(schema_file)
        resource = Resource.from_contents(payload)
        registry = registry.with_resource(schema_file.resolve().as_uri(), resource)
        schema_id = payload.get("$id")
        if schema_id:
            registry = registry.with_resource(str(schema_id), resource)
    return registry


def validate_render_profile_json(payload: dict[str, Any]) -> None:
    schema = _load_json(SCHEMA_FILE)
    validator = jsonschema.Draft202012Validator(schema, registry=_schema_registry())
    errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        path = ".".join(str(part) for part in first.absolute_path) or "<root>"
        raise jsonschema.ValidationError(f"render profile invalid at {path}: {first.message}")


@lru_cache(maxsize=8)
def load_render_profile(profile_id: str = DEFAULT_RENDER_PROFILE_ID) -> dict[str, Any]:
    safe_id = str(profile_id or DEFAULT_RENDER_PROFILE_ID).strip() or DEFAULT_RENDER_PROFILE_ID
    profile_path = PROFILE_DIR / f"render_profile.{safe_id}.v1.json"
    payload = _load_json(profile_path)
    validate_render_profile_json(payload)
    return payload


def load_default_render_profile() -> dict[str, Any]:
    return load_render_profile(DEFAULT_RENDER_PROFILE_ID)


def summarize_render_profile(profile: dict[str, Any]) -> str:
    payload = profile if isinstance(profile, dict) else {}
    profile_id = str(payload.get("profile_id", "")).strip() or DEFAULT_RENDER_PROFILE_ID
    stack = payload.get("render_stack", {}) if isinstance(payload.get("render_stack", {}), dict) else {}
    component_library = str(stack.get("component_library", "")).strip() or "unspecified"
    css_strategy = str(stack.get("css_strategy", "")).strip() or "unspecified"
    return (
        f"profile={profile_id} | component_library={component_library} | css_strategy={css_strategy}"
    )


def render_profile_css_asset(profile: dict[str, Any]) -> tuple[str, str] | None:
    payload = profile if isinstance(profile, dict) else {}
    for asset in payload.get("preloaded_assets", []):
        if not isinstance(asset, dict):
            continue
        if str(asset.get("type", "")).strip().lower() != "css":
            continue
        raw_path = str(asset.get("path", "")).strip()
        if not raw_path:
            continue
        filename = Path(raw_path).name
        repo_path = ASSET_DIR / filename
        if repo_path.exists():
            return filename, repo_path.read_text(encoding="utf-8")
    return None


@lru_cache(maxsize=8)
def load_render_agent_prompt(profile_id: str = DEFAULT_RENDER_PROFILE_ID) -> str:
    prompt_path = PROMPT_DIR / f"ui-render-agent-{profile_id}.prompt.md"
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8").strip()
    profile = load_render_profile(profile_id)
    return (
        "You are the UI Render Agent.\n\n"
        f"Consume a validated Screen Contract and the `{profile.get('profile_id', profile_id)}` Render Profile.\n"
        "Render a richer, contract-faithful UI without changing business behavior."
    )


def build_ui_render_agent_prompt(profile: dict[str, Any] | None = None) -> str:
    payload = profile if isinstance(profile, dict) else load_default_render_profile()
    prompt_body = load_render_agent_prompt(str(payload.get("profile_id", DEFAULT_RENDER_PROFILE_ID)))
    return (
        f"{prompt_body}\n\n"
        "Selected Render Profile Summary:\n"
        f"- {summarize_render_profile(payload)}"
    )
