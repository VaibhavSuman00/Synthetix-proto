from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
from referencing import Registry, Resource


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
SCHEMA_FILE = SCHEMA_DIR / "ui_scaffold_package_v1.schema.json"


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


def validate_ui_scaffold_package(payload: dict[str, Any]) -> None:
    schema = _load_json(SCHEMA_FILE)
    validator = jsonschema.Draft202012Validator(schema, registry=_schema_registry())
    errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        path = ".".join(str(part) for part in first.absolute_path) or "<root>"
        raise jsonschema.ValidationError(f"ui scaffold package invalid at {path}: {first.message}")


def build_ui_scaffold_package(
    screen_contract: dict[str, Any],
    ui_scaffold_contract: dict[str, Any],
    *,
    framework_target: str = "ASP.NET Core Razor Pages",
) -> dict[str, Any]:
    route = str(ui_scaffold_contract.get("route", "")).strip() or str(_as_dict(screen_contract.get("navigation")).get("default_route", "")).strip()
    target_view_path = str(ui_scaffold_contract.get("target_view_path", "")).strip() or "Pages/Screen/Index.cshtml"
    structure = _as_dict(screen_contract.get("structure"))
    events = _as_list(screen_contract.get("events"))
    payload = {
        "artifact_type": "ui_scaffold_package_v1",
        "artifact_version": "1.0",
        "screen_id": str(screen_contract.get("screen_id", "")).strip(),
        "screen_name": str(screen_contract.get("screen_name", "")).strip(),
        "source_screen_contract_id": str(ui_scaffold_contract.get("source_contract_ref", "")).strip() or str(screen_contract.get("screen_id", "")).strip(),
        "contract_version": str(screen_contract.get("contract_version", "")).strip(),
        "framework_target": framework_target,
        "route": route,
        "target_view_path": target_view_path,
        "state_model": _as_dict(ui_scaffold_contract.get("state_model")),
        "validation_map": _as_list(ui_scaffold_contract.get("validation_wiring")),
        "event_wiring": [
            {
                "event_id": str(event.get("id", "")).strip(),
                "trigger": f"{_as_dict(event.get('trigger')).get('source_element_id', '')}:{_as_dict(event.get('trigger')).get('event_type', '')}",
                "step_count": len(_as_list(event.get("steps"))),
            }
            for event in events
            if isinstance(event, dict) and str(event.get("id", "")).strip()
        ],
        "navigation_map": {
            "default_route": route,
            "opens": _as_list(_as_dict(screen_contract.get("navigation")).get("opens")),
        },
        "api_binding_map": _as_list(ui_scaffold_contract.get("api_bindings")),
        "accessibility_hooks": {
            "keyboard_navigation": bool(_as_dict(screen_contract.get("accessibility")).get("keyboard_navigation")),
            "label_association": bool(_as_dict(screen_contract.get("accessibility")).get("label_association")),
            "tab_order_defined": bool(_as_dict(screen_contract.get("accessibility")).get("tab_order_defined")),
        },
        "annotations": _as_list(ui_scaffold_contract.get("annotations")) or [
            "UI_SCAFFOLD",
            "VISUAL_DESIGN_OUT_OF_SCOPE",
        ],
        "files": [
            {"path": target_view_path, "kind": "view", "purpose": "Screen view scaffold"},
            {"path": target_view_path + ".cs", "kind": "page_model", "purpose": "Screen state and event wiring"},
            {
                "path": f"Scaffolds/{str(screen_contract.get('screen_id', '')).strip()}.ui_scaffold_package.json",
                "kind": "artifact",
                "purpose": "Serialized scaffold package for conformance checks",
            },
        ],
    }
    if _as_list(structure.get("actions")):
        payload["files"].append(
            {
                "path": f"Models/{str(screen_contract.get('screen_id', '')).strip()}Actions.json",
                "kind": "metadata",
                "purpose": "Action metadata derived from the Screen Contract",
            }
        )
    validate_ui_scaffold_package(payload)
    return payload


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []
