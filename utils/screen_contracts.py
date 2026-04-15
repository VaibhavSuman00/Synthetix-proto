from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

import jsonschema
from referencing import Registry, Resource


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
SCHEMA_FILE = SCHEMA_DIR / "screen_contract_v1.schema.json"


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


def validate_screen_contract_json(payload: dict[str, Any]) -> None:
    schema = _load_json(SCHEMA_FILE)
    validator = jsonschema.Draft202012Validator(schema, registry=_schema_registry())
    errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        path = ".".join(str(part) for part in first.absolute_path) or "<root>"
        raise jsonschema.ValidationError(f"screen contract invalid at {path}: {first.message}")
    _semantic_validate_screen_contract(payload)


def _semantic_validate_screen_contract(payload: dict[str, Any]) -> None:
    fields = _as_list(payload.get("fields"))
    field_ids = {
        str(field.get("id", "")).strip()
        for field in fields
        if isinstance(field, dict) and str(field.get("id", "")).strip()
    }
    events = _as_list(payload.get("events"))
    event_ids = {
        str(event.get("id", "")).strip()
        for event in events
        if isinstance(event, dict) and str(event.get("id", "")).strip()
    }
    structure = _as_dict(payload.get("structure"))
    for section in _as_list(structure.get("sections")):
        if not isinstance(section, dict):
            continue
        missing = [
            field_id for field_id in _as_list(section.get("field_ids"))
            if str(field_id).strip() and str(field_id).strip() not in field_ids
        ]
        if missing:
            raise jsonschema.ValidationError(
                f"screen contract invalid: section {section.get('id', '')} references unknown fields {missing}"
            )
    for action in _as_list(structure.get("actions")):
        if not isinstance(action, dict):
            continue
        event_id = str(action.get("event_id", "")).strip()
        if event_id and event_id not in event_ids:
            raise jsonschema.ValidationError(
                f"screen contract invalid: action {action.get('id', '')} references unknown event {event_id}"
            )


def build_screen_contracts(
    raw: dict[str, Any],
    traceability: dict[str, Any],
    *,
    interface_contracts: list[dict[str, Any]] | None = None,
    brownfield_context: dict[str, Any] | None = None,
    system_name: str = "",
) -> list[dict[str, Any]]:
    dossiers = _as_list(_as_dict(raw.get("form_dossier")).get("dossiers"))
    contracts = interface_contracts if isinstance(interface_contracts, list) else []
    brownfield = brownfield_context if isinstance(brownfield_context, dict) else {}
    service_by_source = _traceability_service_by_source(traceability)
    known_modules = _traceability_known_modules(traceability)
    results: list[dict[str, Any]] = []
    for idx, dossier in enumerate(dossiers, start=1):
        if not isinstance(dossier, dict):
            continue
        form_name = (
            str(dossier.get("form_name", "")).strip()
            or str(dossier.get("base_form_name", "")).strip()
            or str(dossier.get("name", "")).strip()
        )
        if not form_name:
            continue
        source_module = _resolve_module_name(form_name, known_modules) or form_name
        service_name = service_by_source.get(_normalize_name(source_module), "") or _infer_service_from_text(
            " ".join(
                [
                    source_module,
                    str(dossier.get("purpose", "")).strip(),
                    str(dossier.get("business_use", "")).strip(),
                ]
            )
        )
        scoped_contracts = _screen_contracts_for_service(contracts, service_name, source_module)
        contract = _build_screen_contract(
            dossier=dossier,
            source_module=source_module,
            system_name=system_name or "Legacy Modernization",
            service_name=service_name,
            scoped_contracts=scoped_contracts,
            brownfield_context=brownfield,
            screen_index=idx,
        )
        validate_screen_contract_json(contract)
        results.append(contract)
    return results


def build_ui_scaffold_contract(screen_contract: dict[str, Any]) -> dict[str, Any]:
    structure = _as_dict(screen_contract.get("structure"))
    navigation = _as_dict(screen_contract.get("navigation"))
    events = _as_list(screen_contract.get("events"))
    fields = _as_list(screen_contract.get("fields"))
    return {
        "screen_id": str(screen_contract.get("screen_id", "")).strip(),
        "screen_name": str(screen_contract.get("screen_name", "")).strip(),
        "contract_version": str(screen_contract.get("contract_version", "")).strip(),
        "route": str(navigation.get("default_route", "")).strip() or f"/ui/{screen_contract.get('screen_id', '')}",
        "target_view_path": f"Pages/{_pascal_case(screen_contract.get('screen_id', 'Screen'))}/Index.cshtml",
        "state_model": {
            "screen_state_type": f"{_pascal_case(screen_contract.get('screen_id', 'Screen'))}State",
            "field_ids": [str(field.get("id", "")).strip() for field in fields if isinstance(field, dict)],
            "action_ids": [
                str(action.get("id", "")).strip()
                for action in _as_list(structure.get("actions"))
                if isinstance(action, dict) and str(action.get("id", "")).strip()
            ],
        },
        "validation_wiring": [
            {
                "field_id": str(field.get("id", "")).strip(),
                "rule_ids": [
                    str(rule.get("id", "")).strip()
                    for rule in _as_list(field.get("validation"))
                    if isinstance(rule, dict) and str(rule.get("id", "")).strip()
                ],
            }
            for field in fields
            if isinstance(field, dict) and _as_list(field.get("validation"))
        ],
        "api_bindings": [
            {
                "event_id": str(event.get("id", "")).strip(),
                "targets": [
                    str(step.get("target", "")).strip()
                    for step in _as_list(event.get("steps"))
                    if isinstance(step, dict) and str(step.get("kind", "")).strip() == "call_api" and str(step.get("target", "")).strip()
                ],
            }
            for event in events
            if isinstance(event, dict)
        ],
        "navigation_bindings": {
            "opens": _as_list(navigation.get("opens")),
            "opened_by": _as_list(navigation.get("opened_by")),
        },
        "accessibility": _as_dict(screen_contract.get("accessibility")),
        "annotations": ["UI_SCAFFOLD", "VISUAL_DESIGN_OUT_OF_SCOPE"],
        "source_contract_ref": str(screen_contract.get("screen_id", "")).strip(),
    }


def _build_screen_contract(
    *,
    dossier: dict[str, Any],
    source_module: str,
    system_name: str,
    service_name: str,
    scoped_contracts: list[dict[str, Any]],
    brownfield_context: dict[str, Any],
    screen_index: int,
) -> dict[str, Any]:
    screen_id = _slug_identifier(source_module)
    source_refs = _build_source_refs(dossier, source_module)
    fields = _build_fields(dossier, scoped_contracts, source_refs)
    actions = _build_actions(dossier, scoped_contracts)
    events = _build_events(dossier, scoped_contracts, actions, source_refs)
    primary_entity = _infer_primary_entity(dossier, service_name)
    golden_flows = _screen_golden_flows(source_module, service_name, brownfield_context)
    traceability = _build_traceability(dossier, source_refs, fields, events, golden_flows, screen_id, screen_index)
    fidelity = _build_fidelity(dossier, scoped_contracts, fields, events)
    risk = _build_risk(service_name, source_module, fidelity)
    structure = {
        "container_type": _infer_container_type(dossier, source_module),
        "sections": [
            {
                "id": "sec_main",
                "label": _screen_label(source_module),
                "order": 1,
                "field_ids": [str(field.get("id", "")).strip() for field in fields if isinstance(field, dict)],
            }
        ],
        "actions": actions,
    }
    route = f"/ui/{_route_slug(source_module)}"
    contract = {
        "contract_schema_version": "1.0.0",
        "contract_version": "1.0.0",
        "screen_id": screen_id,
        "screen_name": _screen_title(dossier, source_module),
        "screen_category": _infer_screen_category(dossier, source_module),
        "module": service_name.removesuffix("Service") or service_name or _screen_label(source_module),
        "description": _screen_description(dossier, service_name),
        "status": "candidate",
        "legacy_origin": {
            "system_name": system_name,
            "artifact_type": "form",
            "artifact_id": source_module,
            "artifact_name": _screen_title(dossier, source_module),
            "file_path": str(dossier.get("source_file", "")).strip() or f"{source_module}.frm",
            "notes": str(dossier.get("purpose", "")).strip(),
        },
        "source_refs": source_refs,
        "traceability": traceability,
        "fidelity": fidelity,
        "risk": risk,
        "data_context": {
            "primary_entity": primary_entity,
            "secondary_entities": _secondary_entities(dossier, primary_entity),
            "service_refs": [f"{service_name}.{_service_operation_name(contract_row)}" for contract_row in scoped_contracts if service_name],
            "api_contract_refs": [
                f"{str(contract_row.get('method', '')).strip().upper()} {str(contract_row.get('path', '')).strip()}"
                for contract_row in scoped_contracts
                if isinstance(contract_row, dict)
            ],
        },
        "structure": structure,
        "fields": fields,
        "events": events,
        "navigation": {
            "opened_by": [],
            "opens": _build_navigation_targets(actions, route),
            "default_route": route,
            "breadcrumbs": ["Home", _screen_label(source_module)],
            "guards": _navigation_guards(risk),
        },
        "permissions": _build_permissions(service_name, fields, actions),
        "ui_behavior": _build_ui_behavior(actions, service_name),
        "accessibility": {
            "keyboard_navigation": True,
            "label_association": True,
            "tab_order_defined": any(isinstance(field, dict) and field.get("tab_order") is not None for field in fields),
            "focus_management": "standard",
            "aria_landmarks": True,
            "screen_reader_notes": "Generate structural labels and control names from the Screen Contract. Visual design remains out of scope.",
            "wcag_target": "WCAG 2.1 AA baseline",
            "color_dependency_review_required": False,
        },
        "deviations": _build_deviations(dossier, scoped_contracts, fidelity),
        "render_handoff": {
            "visual_out_of_scope": True,
            "design_todos": [
                "Apply approved design system styling after behavioral scaffold is accepted.",
            ],
            "scaffold_annotations": [
                {
                    "marker": "UI_SCAFFOLD",
                    "description": "Generate structural UI only: state, validation, event wiring, navigation, and accessibility baseline.",
                    "required": True,
                }
            ],
            "recommended_tool_inputs": [
                "Generate view/component file",
                "Wire form state from fields[]",
                "Wire validation from validation rules",
                "Wire API calls from event call_api steps",
            ],
        },
        "test_assets": _build_test_assets(screen_id, source_module, scoped_contracts, golden_flows, events),
        "extensions": {
            "target_service": service_name,
            "scaffold_only": True,
        },
    }
    return contract


def _build_source_refs(dossier: dict[str, Any], source_module: str) -> list[dict[str, Any]]:
    refs = [
        {
            "id": f"SRC-{_slug_identifier(source_module)}-DOSSIER",
            "type": "analyst_dossier",
            "ref": str(dossier.get("dossier_id", "")).strip() or f"form_dossier:{source_module}",
            "description": f"Analyst form dossier for {source_module}",
            "confidence_score": float(dossier.get("confidence_score", 0.8) or 0.8),
            "required_for_compile": True,
        }
    ]
    source_file = str(dossier.get("source_file", "")).strip()
    if source_file:
        refs.append(
            {
                "id": f"SRC-{_slug_identifier(source_module)}-LEGACY",
                "type": "legacy_form",
                "ref": source_module,
                "path": source_file,
                "description": f"Legacy source file for {source_module}",
                "confidence_score": 1.0,
                "required_for_compile": True,
            }
        )
    for event_name in _as_list(dossier.get("event_handlers"))[:8]:
        event_text = str(event_name).strip()
        if not event_text:
            continue
        refs.append(
            {
                "id": f"SRC-{_slug_identifier(source_module)}-{_slug_identifier(event_text)}",
                "type": "event_map",
                "ref": event_text,
                "description": f"Legacy event handler {event_text}",
                "confidence_score": float(dossier.get("coverage_score", 0.75) or 0.75),
                "required_for_compile": False,
            }
        )
    return refs


def _build_traceability(
    dossier: dict[str, Any],
    source_refs: list[dict[str, Any]],
    fields: list[dict[str, Any]],
    events: list[dict[str, Any]],
    golden_flows: list[dict[str, Any]],
    screen_id: str,
    screen_index: int,
) -> dict[str, Any]:
    coverage = float(dossier.get("coverage_score", 0.75) or 0.75)
    gaps: list[dict[str, Any]] = []
    if not fields:
        gaps.append(
            {
                "id": f"TG-{screen_id}-FIELDS",
                "description": "Field inventory was inferred from downstream contracts because the analyst dossier did not contain explicit control metadata.",
                "severity": "medium",
                "resolution_status": "open",
                "source_ref_ids": [source_refs[0]["id"]],
            }
        )
    if not events:
        gaps.append(
            {
                "id": f"TG-{screen_id}-EVENTS",
                "description": "Event coverage is partial; scaffold generation should preserve placeholder event hooks for human review.",
                "severity": "high",
                "resolution_status": "open",
                "source_ref_ids": [source_refs[0]["id"]],
            }
        )
    return {
        "manifest_id": f"TRACE-{screen_id}-v1",
        "coverage_status": "gap_present" if gaps else ("complete" if coverage >= 0.9 else "partial"),
        "coverage_percent": round(min(100.0, max(0.0, coverage * 100.0)), 2),
        "gaps": gaps,
        "evidence_ref_ids": [str(ref.get("id", "")).strip() for ref in source_refs if str(ref.get("id", "")).strip()],
        "last_reviewed_by": "architect.handoff",
        "last_reviewed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "extensions": {
            "screen_index": screen_index,
            "golden_flow_count": len(golden_flows),
        },
    }


def _build_fidelity(
    dossier: dict[str, Any],
    scoped_contracts: list[dict[str, Any]],
    fields: list[dict[str, Any]],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    confidence = max(
        0.45,
        min(
            0.98,
            float(dossier.get("confidence_score", 0.72) or 0.72)
            + (0.06 if fields else 0.0)
            + (0.04 if events else 0.0)
            + (0.05 if scoped_contracts else 0.0),
        ),
    )
    if confidence >= 0.86:
        level = "high"
    elif confidence >= 0.7:
        level = "medium"
    else:
        level = "low"
    review_required = level != "high"
    return {
        "level": level,
        "confidence_score": round(confidence, 2),
        "review_required": review_required,
        "rationale": "Derived from analyst form dossier coverage, scoped API contracts, and available event/control evidence.",
        "derivation_basis": ["form dossier", "interface contracts", "golden flow anchors"],
        "known_ambiguities": [] if not review_required else ["Human review recommended before production UX completion."],
    }


def _build_risk(service_name: str, source_module: str, fidelity: dict[str, Any]) -> dict[str, Any]:
    text = " ".join([service_name, source_module]).lower()
    criticality = "medium"
    regulatory = "medium"
    operational = "medium"
    if any(token in text for token in ("auth", "login", "customer", "deposit", "withdraw", "transaction")):
        criticality = "high"
        regulatory = "high"
    if any(token in text for token in ("report", "shell", "menu", "splash")):
        operational = "low"
    hitl_gate = "review_required" if fidelity.get("review_required") else "auto"
    return {
        "business_criticality": criticality,
        "regulatory_sensitivity": regulatory,
        "operational_impact": operational,
        "hitl_gate": hitl_gate,
        "rationale": f"Screen modernization risk derived from {service_name or source_module} scope and brownfield fidelity.",
    }


def _build_fields(
    dossier: dict[str, Any],
    scoped_contracts: list[dict[str, Any]],
    source_refs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    fields = _fields_from_controls(dossier, source_refs)
    if fields:
        return fields
    return _fields_from_contracts(dossier, scoped_contracts, source_refs)


def _fields_from_controls(dossier: dict[str, Any], source_refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for index, raw_control in enumerate(_as_list(dossier.get("controls")), start=1):
        control_name = str(raw_control).strip()
        if not control_name:
            continue
        parsed = _parse_control(control_name)
        if parsed["kind"] == "action":
            continue
        field_id = parsed["field_id"]
        label = parsed["label"]
        required = parsed["required"]
        control_type = parsed["control_type"]
        binding_direction = _binding_direction_for_control_type(control_type)
        rule_ids: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        if required and binding_direction == "read_write":
            rule_ids.append(
                {
                    "id": f"VR-{field_id}-REQUIRED",
                    "kind": "required",
                    "message": f"{label} is required.",
                    "scope": "both",
                    "trigger": ["on_blur", "on_submit"],
                    "source_ref_ids": [source_refs[0]["id"]],
                }
            )
            errors.append(
                {
                    "code": f"{field_id.upper()}_REQUIRED",
                    "message": f"{label} is required.",
                    "blocking": True,
                }
            )
        if binding_direction == "read_write" and parsed["data_type"] in {"integer", "number", "currency", "identifier"}:
            rule_ids.append(
                {
                    "id": f"VR-{field_id}-NUMERIC",
                    "kind": "numeric",
                    "message": f"{label} must be numeric.",
                    "scope": "both",
                    "trigger": ["on_blur", "on_submit"],
                    "source_ref_ids": [source_refs[0]["id"]],
                }
            )
        fields.append(
            {
                "id": field_id,
                "label": label,
                "control_type": control_type,
                "data_type": parsed["data_type"],
                "required": required,
                "section_id": "sec_main",
                "tab_order": index,
                "pii_classification": "pii" if any(token in field_id for token in ("name", "email", "phone", "address", "customer")) else "none",
                "binding": {
                    "entity": _screen_label(str(dossier.get("form_name", "")).strip() or "Screen").replace(" ", ""),
                    "path": parsed["binding_path"],
                    "direction": binding_direction,
                    "api_field": parsed["binding_path"],
                },
                "validation": rule_ids,
                "errors": errors,
                "source_ref_ids": [source_refs[0]["id"]],
            }
        )
    return fields


def _fields_from_contracts(
    dossier: dict[str, Any],
    scoped_contracts: list[dict[str, Any]],
    source_refs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    field_rows: dict[str, dict[str, Any]] = {}
    order = 1
    entity = _infer_primary_entity(dossier, "")
    for contract in scoped_contracts:
        if not isinstance(contract, dict):
            continue
        for direction_key, direction in (("request_fields", "read_write"), ("response_fields", "read")):
            for field in _as_list(contract.get(direction_key)):
                if not isinstance(field, dict):
                    continue
                name = str(field.get("name", "")).strip()
                if not name:
                    continue
                field_id = _slug_identifier(name)
                row = field_rows.setdefault(
                    field_id,
                    {
                        "id": field_id,
                        "label": _screen_label(name),
                        "control_type": _control_type_for_field(name),
                        "data_type": _data_type_for_field(name),
                        "required": bool(field.get("required")) if direction_key == "request_fields" else False,
                        "section_id": "sec_main",
                        "tab_order": order,
                        "pii_classification": "pii" if any(token in field_id for token in ("name", "email", "phone", "address", "customer")) else "none",
                        "binding": {
                            "entity": entity,
                            "path": _camel_path(name),
                            "direction": direction,
                            "api_field": name,
                        },
                        "validation": [],
                        "errors": [],
                        "source_ref_ids": [source_refs[0]["id"]],
                    },
                )
                if direction == "read_write":
                    row["binding"]["direction"] = "read_write"
                if bool(field.get("required")):
                    row["required"] = True
                    if not any(str(rule.get("kind", "")).strip() == "required" for rule in _as_list(row.get("validation")) if isinstance(rule, dict)):
                        row["validation"].append(
                            {
                                "id": f"VR-{field_id}-REQUIRED",
                                "kind": "required",
                                "message": f"{row['label']} is required.",
                                "scope": "both",
                                "trigger": ["on_blur", "on_submit"],
                                "source_ref_ids": [source_refs[0]["id"]],
                            }
                        )
                if row["data_type"] in {"identifier", "number", "integer", "currency"} and not any(
                    str(rule.get("kind", "")).strip() == "numeric"
                    for rule in _as_list(row.get("validation"))
                    if isinstance(rule, dict)
                ):
                    row["validation"].append(
                        {
                            "id": f"VR-{field_id}-NUMERIC",
                            "kind": "numeric",
                            "message": f"{row['label']} must be numeric.",
                            "scope": "both",
                            "trigger": ["on_blur", "on_submit"],
                            "source_ref_ids": [source_refs[0]["id"]],
                        }
                    )
                order += 1
    return list(field_rows.values())


def _build_actions(dossier: dict[str, Any], scoped_contracts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    handlers = [str(handler).strip() for handler in _as_list(dossier.get("event_handlers")) if str(handler).strip()]
    has_write_contract = any(_is_write_contract(contract) for contract in scoped_contracts)
    has_read_contract = any(not _is_write_contract(contract) for contract in scoped_contracts)
    for handler in handlers:
        lower = handler.lower()
        if "save" in lower or "submit" in lower or ("ok" in lower and has_write_contract):
            actions.append({"id": "action_save", "label": "Save", "kind": "primary", "placement": "footer", "event_id": "evt_save"})
        elif ("search" in lower or "find" in lower or "lookup" in lower or ("check" in lower and has_read_contract) or ("ok" in lower and has_read_contract and not has_write_contract)):
            actions.append({"id": "action_search", "label": "Search", "kind": "secondary", "placement": "header", "event_id": "evt_search"})
        elif "cancel" in lower or "close" in lower or "exit" in lower:
            actions.append({"id": "action_cancel", "label": "Cancel", "kind": "secondary", "placement": "footer", "event_id": "evt_cancel"})
        elif "search" in lower or "find" in lower or "lookup" in lower:
            actions.append({"id": "action_search", "label": "Search", "kind": "secondary", "placement": "header", "event_id": "evt_search"})
    if not actions:
        if has_write_contract:
            actions.append({"id": "action_save", "label": "Save", "kind": "primary", "placement": "footer", "event_id": "evt_save"})
        elif has_read_contract:
            actions.append({"id": "action_search", "label": "Search", "kind": "secondary", "placement": "header", "event_id": "evt_search"})
        actions.append({"id": "action_cancel", "label": "Cancel", "kind": "secondary", "placement": "footer", "event_id": "evt_cancel"})
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for action in actions:
        action_id = str(action.get("id", "")).strip()
        if not action_id or action_id in seen:
            continue
        seen.add(action_id)
        deduped.append(action)
    return deduped


def _build_events(
    dossier: dict[str, Any],
    scoped_contracts: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    source_refs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    action_map = {str(action.get("id", "")).strip(): action for action in actions if isinstance(action, dict)}
    save_contract = next((contract for contract in scoped_contracts if _is_write_contract(contract)), None)
    read_contract = next((contract for contract in scoped_contracts if not _is_write_contract(contract)), None)
    if "action_save" in action_map:
        events.append(
            {
                "id": "evt_save",
                "name": "Save Screen Data",
                "description": "Validate the screen and submit its primary write contract.",
                "trigger": {"source_element_id": "action_save", "event_type": "on_click"},
                "steps": _event_steps_for_contract(save_contract, route_hint="list", include_validate=True),
                "success_messages": [{"text": "Changes saved successfully.", "channel": "inline", "severity": "success"}] if save_contract else [],
                "failure_messages": [{"text": "Save failed. Review validation and API errors.", "channel": "inline", "severity": "error"}],
                "source_handler": _select_handler(dossier, "save", "ok", "submit"),
                "source_ref_ids": [source_refs[0]["id"]],
            }
        )
    if "action_search" in action_map:
        events.append(
            {
                "id": "evt_search",
                "name": "Load Screen Data",
                "description": "Call the primary read contract and bind the response into screen state.",
                "trigger": {"source_element_id": "action_search", "event_type": "on_click"},
                "steps": _event_steps_for_contract(read_contract, route_hint="", include_validate=True),
                "failure_messages": [{"text": "No records were found for the requested criteria.", "channel": "inline", "severity": "warning"}],
                "source_handler": _select_handler(dossier, "search", "find", "lookup"),
                "source_ref_ids": [source_refs[0]["id"]],
            }
        )
    if "action_cancel" in action_map:
        events.append(
            {
                "id": "evt_cancel",
                "name": "Cancel Screen",
                "description": "Exit the current screen without applying additional mutations.",
                "trigger": {"source_element_id": "action_cancel", "event_type": "on_click"},
                "steps": [
                    {"order": 1, "kind": "navigate", "target": "previous", "description": "Return to the prior reachable screen."}
                ],
                "source_handler": _select_handler(dossier, "cancel", "close", "exit"),
                "source_ref_ids": [source_refs[0]["id"]],
            }
        )
    if not events and read_contract:
        events.append(
            {
                "id": "evt_load",
                "name": "Load Screen",
                "description": "Load initial screen state.",
                "trigger": {"source_element_id": "screen", "event_type": "on_load"},
                "steps": _event_steps_for_contract(read_contract, route_hint="", include_validate=False),
                "source_ref_ids": [source_refs[0]["id"]],
            }
        )
    return events


def _event_steps_for_contract(contract: dict[str, Any] | None, route_hint: str, include_validate: bool) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    order = 1
    if include_validate:
        steps.append({"order": order, "kind": "validate", "description": "Validate screen state against contract field rules.", "blocking": True})
        order += 1
    if isinstance(contract, dict):
        path = str(contract.get("path", "")).strip()
        method = str(contract.get("method", "")).strip().upper()
        steps.append(
            {
                "order": order,
                "kind": "call_api",
                "target": f"{method} {path}",
                "description": f"Invoke scoped contract {method} {path}.",
                "parameters": {
                    "request_fields": [str(field.get("name", "")).strip() for field in _as_list(contract.get("request_fields")) if isinstance(field, dict)],
                    "response_fields": [str(field.get("name", "")).strip() for field in _as_list(contract.get("response_fields")) if isinstance(field, dict)],
                },
                "blocking": True,
            }
        )
        order += 1
    if route_hint:
        steps.append({"order": order, "kind": "navigate", "target": route_hint, "description": "Navigate according to successful legacy workflow completion."})
    return steps


def _build_navigation_targets(actions: list[dict[str, Any]], default_route: str) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    for action in actions:
        if not isinstance(action, dict):
            continue
        action_id = str(action.get("id", "")).strip()
        if action_id == "action_cancel":
            targets.append({"screen_id": "previous", "route": "", "trigger_event_id": "evt_cancel", "mode": "same_tab"})
        if action_id == "action_save":
            targets.append({"screen_id": f"{default_route.strip('/').replace('/', '_')}_list", "route": default_route, "trigger_event_id": "evt_save", "mode": "same_tab"})
    return targets


def _navigation_guards(risk: dict[str, Any]) -> list[dict[str, Any]]:
    gate = str(risk.get("hitl_gate", "")).strip()
    if gate != "review_required":
        return []
    return [{"expression": "screen_contract.review_required == false", "description": "Human review required before automatic promotion.", "source": "inferred", "confidence_score": 0.9}]


def _build_permissions(service_name: str, fields: list[dict[str, Any]], actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    roles = ["teller", "manager", "admin"]
    results: list[dict[str, Any]] = []
    sensitive = any("customer" in str(field.get("id", "")).lower() for field in fields if isinstance(field, dict))
    for role in roles:
        results.append(
            {
                "role": role,
                "field_access": [
                    {
                        "field_id": str(field.get("id", "")).strip(),
                        "visibility": "visible",
                        "editability": "editable" if role != "teller" or not sensitive else "readonly",
                    }
                    for field in fields
                    if isinstance(field, dict) and str(field.get("id", "")).strip()
                ],
                "action_access": [
                    {
                        "action_id": str(action.get("id", "")).strip(),
                        "allowed": role in {"manager", "admin"} if str(action.get("id", "")).strip() == "action_save" and sensitive else True,
                    }
                    for action in actions
                    if isinstance(action, dict) and str(action.get("id", "")).strip()
                ],
                "data_scope": service_name or "screen",
                "notes": "Indicative RBAC baseline derived from brownfield screen behavior; confirm with client security policy.",
            }
        )
    return results


def _build_ui_behavior(actions: list[dict[str, Any]], service_name: str) -> dict[str, Any]:
    return {
        "validation_mode": "hybrid",
        "unsaved_changes_warning": any(str(action.get("id", "")).strip() == "action_save" for action in actions if isinstance(action, dict)),
        "auto_save": False,
        "blocking_error_policy": "field_inline",
        "modal_behavior": "n_a",
        "loading_states": [{"id": "loading_primary", "when": "primary_api_pending", "message": f"Loading {service_name or 'screen'} data..."}],
        "notifications": [{"text": "UI_SCAFFOLD: visual design decisions remain out of scope for this artifact.", "channel": "banner", "severity": "info"}],
    }


def _build_deviations(
    dossier: dict[str, Any],
    scoped_contracts: list[dict[str, Any]],
    fidelity: dict[str, Any],
) -> list[dict[str, Any]]:
    deviations: list[dict[str, Any]] = []
    if str(fidelity.get("level", "")).strip() != "high":
        deviations.append(
            {
                "id": f"DEV-{_slug_identifier(dossier.get('form_name', 'screen'))}-REVIEW",
                "legacy_behavior": "Legacy UI behavior is partially inferred from analyst evidence.",
                "target_behavior": "Emit explicit review_required markers and scaffold-only annotations until human confirmation.",
                "rationale": "Brownfield confidence is not high enough to silently finalize visual or behavioral details.",
                "approval_status": "proposed",
                "severity": "medium",
            }
        )
    if not scoped_contracts:
        deviations.append(
            {
                "id": f"DEV-{_slug_identifier(dossier.get('form_name', 'screen'))}-API-GAP",
                "legacy_behavior": "Legacy form likely calls data access routines directly.",
                "target_behavior": "UI scaffold emits placeholder integration hooks pending explicit service contracts.",
                "rationale": "No scoped API contracts were available during synthesis.",
                "approval_status": "proposed",
                "severity": "high",
            }
        )
    return deviations


def _build_test_assets(
    screen_id: str,
    source_module: str,
    scoped_contracts: list[dict[str, Any]],
    golden_flows: list[dict[str, Any]],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    event_ids = [str(event.get("id", "")).strip() for event in events if isinstance(event, dict) and str(event.get("id", "")).strip()]
    return {
        "unit_tests": [
            {
                "id": f"UT-{screen_id}-VALIDATION",
                "description": f"Validates contract rules for {source_module}.",
                "automation_level": "generated",
                "priority": "P1",
                "mapped_requirements": ["screen_contract.fields", "screen_contract.validation"],
            }
        ],
        "contract_tests": [
            {
                "id": f"CT-{screen_id}-{index:02d}",
                "description": f"Confirms UI payload binding for {str(contract.get('method', '')).upper()} {str(contract.get('path', '')).strip()}.",
                "automation_level": "generated",
                "priority": "P1",
                "mapped_requirements": [f"api:{str(contract.get('path', '')).strip()}"],
            }
            for index, contract in enumerate(scoped_contracts, start=1)
            if isinstance(contract, dict)
        ],
        "integration_tests": [
            {
                "id": f"IT-{screen_id}-{event_id}",
                "description": f"Exercises event wiring for {event_id}.",
                "automation_level": "generated",
                "priority": "P1",
                "mapped_requirements": [event_id],
            }
            for event_id in event_ids
        ],
        "golden_flows": golden_flows,
        "accessibility_tests": [
            {
                "id": f"AT-{screen_id}-A11Y",
                "description": "Checks keyboard navigation, label association, and tab order metadata.",
                "automation_level": "generated",
                "priority": "P2",
                "mapped_requirements": ["accessibility"],
            }
        ],
        "ci_gates": [
            "screen_contract_schema_validation",
            "ui_contract_conformance",
            "accessibility_smoke",
        ],
        "manual_uat_notes": ["Visual styling and final UX polish remain explicitly out of scope for Screen Contract validation."],
    }


def _screen_golden_flows(source_module: str, service_name: str, brownfield_context: dict[str, Any]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for anchor in _as_list(brownfield_context.get("regression_test_anchors")):
        if not isinstance(anchor, dict):
            continue
        source = str(anchor.get("source_module", "")).strip()
        target_service = str(anchor.get("target_service", "")).strip()
        if _normalize_name(source) != _normalize_name(source_module) and _normalize_name(target_service) != _normalize_name(service_name):
            continue
        flow_id = str(anchor.get("golden_flow_ref", "")).strip() or str(anchor.get("anchor_id", "")).strip()
        if not flow_id:
            continue
        results.append(
            {
                "id": flow_id,
                "description": str(anchor.get("description", "")).strip() or f"Parity flow for {source_module}.",
                "automation_level": "generated",
                "priority": "P0",
                "mapped_requirements": [str(anchor.get("target_endpoint", "")).strip() or source_module],
            }
        )
    return results


def _screen_contracts_for_service(
    interface_contracts: list[dict[str, Any]],
    service_name: str,
    source_module: str,
) -> list[dict[str, Any]]:
    if not service_name:
        return []
    names = {_normalize_name(service_name), _normalize_name(source_module)}
    results: list[dict[str, Any]] = []
    for contract in interface_contracts:
        if not isinstance(contract, dict):
            continue
        owner = _normalize_name(contract.get("owner_component"))
        if owner == _normalize_name(service_name):
            results.append(contract)
            continue
        refs = " ".join(
            str(value).strip()
            for value in [
                contract.get("name"),
                contract.get("path"),
                contract.get("operation"),
                contract.get("contract_id"),
                " ".join(str(item).strip() for item in _as_list(_as_dict(contract.get("spec_content")).get("replaces"))),
            ]
        )
        if any(name and name in _normalize_name(refs) for name in names):
            results.append(contract)
    return results


def _traceability_service_by_source(traceability: dict[str, Any]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for row in _as_list(traceability.get("mappings")):
        if not isinstance(row, dict):
            continue
        source = _as_dict(row.get("source"))
        target = _as_dict(row.get("target"))
        module = str(source.get("module", "")).strip()
        service = str(target.get("service", "")).strip()
        if module and service:
            mapping[_normalize_name(module)] = service
    return mapping


def _traceability_known_modules(traceability: dict[str, Any]) -> set[str]:
    modules: set[str] = set()
    for row in _as_list(traceability.get("mappings")):
        if not isinstance(row, dict):
            continue
        source = _as_dict(row.get("source"))
        module = str(source.get("module", "")).strip()
        if module:
            modules.add(module)
    return modules


def _resolve_module_name(candidate: str, known_modules: set[str]) -> str:
    text = str(candidate or "").strip()
    if not text:
        return ""
    normalized = _normalize_name(text)
    for module in known_modules:
        if _normalize_name(module) == normalized:
            return module
    return text


def _infer_service_from_text(text: str) -> str:
    lowered = str(text or "").lower()
    if any(token in lowered for token in ("login", "auth", "credential", "session")):
        return "AuthenticationService"
    if any(token in lowered for token in ("customer", "reference", "setting")):
        return "CustomerService"
    if any(token in lowered for token in ("deposit", "withdraw", "transaction", "balance")):
        return "TransactionService"
    if any(token in lowered for token in ("report", "statement", "print")):
        return "ReportingService"
    if any(token in lowered for token in ("menu", "mdi", "splash", "shell")):
        return "ExperienceShell"
    return ""


def _infer_primary_entity(dossier: dict[str, Any], service_name: str) -> str:
    tables = [str(item).strip() for item in _as_list(dossier.get("db_tables")) if str(item).strip()]
    if tables:
        return _screen_label(tables[0].removeprefix("tbl"))
    if service_name:
        return _screen_label(service_name.removesuffix("Service"))
    form_name = str(dossier.get("form_name", "")).strip()
    return _screen_label(form_name.removeprefix("frm")) or "Record"


def _secondary_entities(dossier: dict[str, Any], primary_entity: str) -> list[str]:
    entities = [_screen_label(str(item).strip().removeprefix("tbl")) for item in _as_list(dossier.get("db_tables")) if str(item).strip()]
    return [entity for entity in entities if entity and entity != primary_entity]


def _screen_title(dossier: dict[str, Any], source_module: str) -> str:
    purpose = str(dossier.get("purpose", "")).strip() or str(dossier.get("business_use", "")).strip()
    if purpose:
        return _screen_label(source_module) if len(purpose) > 96 else purpose.rstrip(".")
    return _screen_label(source_module)


def _screen_description(dossier: dict[str, Any], service_name: str) -> str:
    purpose = str(dossier.get("purpose", "")).strip() or str(dossier.get("business_use", "")).strip()
    if purpose:
        return purpose.rstrip(".") + "."
    if service_name:
        return f"Behavioral screen contract for {service_name} modernization."
    return "Behavioral screen contract synthesized from analyst artifacts."


def _screen_label(value: Any) -> str:
    text = str(value or "").strip()
    original = text
    text = re.sub(
        r"^(label|frame|txt|lbl|cmd|btn|cbo|cmb|dtp|dtpicker|grd|opt|chk|frm|fra|mnu|lst|rdo|mdl|cls|rpt)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"[_-]+", " ", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = " ".join(part for part in text.split() if part).strip()
    if text and " " not in text and text.islower():
        text = " ".join(_split_compound_identifier(text))
    if text.isdigit():
        lowered = original.lower()
        if lowered.startswith(("lbl", "label")):
            return f"Label {text}"
        if lowered.startswith(("frame", "fra")):
            return f"Group {text}"
    words: list[str] = []
    for part in text.split():
        words.append("ID" if part.lower() == "id" else part.title())
    return " ".join(words) or "Screen"


def _split_compound_identifier(value: Any) -> list[str]:
    text = str(value or "").strip().lower()
    if not text:
        return []
    lexicon = [
        "transaction",
        "customer",
        "account",
        "balance",
        "cheque",
        "issued",
        "search",
        "interest",
        "monthly",
        "details",
        "reports",
        "statement",
        "payment",
        "mode",
        "first",
        "last",
        "type",
        "date",
        "from",
        "to",
        "bank",
        "name",
        "field",
        "label",
        "settings",
        "close",
        "give",
        "view",
        "add",
        "sex",
        "cash",
        "yes",
        "no",
        "ext",
        "group",
        "of",
        "id",
    ]
    words: list[str] = []
    remaining = text
    while remaining:
        match = next((token for token in lexicon if remaining.startswith(token)), "")
        if match:
            words.append(match)
            remaining = remaining[len(match):]
            continue
        if len(remaining) <= 3:
            words.append(remaining)
            break
        words.append(remaining[:1])
        remaining = remaining[1:]
    merged: list[str] = []
    for word in words:
        if merged and len(word) == 1 and (len(merged[-1]) <= 2 or word == "s"):
            merged[-1] = merged[-1] + word
        else:
            merged.append(word)
    return merged


def _infer_screen_category(dossier: dict[str, Any], source_module: str) -> str:
    lowered = " ".join(
        [
            str(source_module).lower(),
            str(dossier.get("purpose", "")).lower(),
            str(dossier.get("business_use", "")).lower(),
        ]
    )
    if "report" in lowered or str(source_module).lower().startswith("rpt"):
        return "report"
    if any(token in lowered for token in ("deposit", "withdraw", "transaction", "payment")):
        return "transaction"
    if any(token in lowered for token in ("list", "browse", "grid", "search", "lookup")):
        return "list"
    if any(token in lowered for token in ("modal", "dialog")):
        return "modal"
    return "form"


def _infer_container_type(dossier: dict[str, Any], source_module: str) -> str:
    category = _infer_screen_category(dossier, source_module)
    return "report" if category == "report" else "page"


def _route_slug(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-") or "screen"


def _slug_identifier(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9._:-]+", "_", str(value or "").strip()) or "screen"


def _pascal_case(value: Any) -> str:
    parts = re.findall(r"[A-Za-z0-9]+", str(value or ""))
    return "".join(part[:1].upper() + part[1:] for part in parts) or "Screen"


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _normalize_name(value: Any) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def _camel_path(value: str) -> str:
    label = _screen_label(value).split()
    if not label:
        return "value"
    return label[0].lower() + "".join(part for part in label[1:])


def _parse_control(control_name: str) -> dict[str, Any]:
    raw = str(control_name or "").strip()
    token = raw.split(":", 1)[-1].strip() if ":" in raw else raw
    normalized = _normalize_name(token)
    if normalized.startswith("cmd") or normalized.startswith("btn"):
        return {"kind": "action", "field_id": normalized, "label": _screen_label(token), "control_type": "custom", "data_type": "string", "required": False, "binding_path": _camel_path(token)}
    if normalized.startswith("mnu"):
        return {"kind": "field", "field_id": normalized, "label": _screen_label(token), "control_type": "nav", "data_type": "string", "required": False, "binding_path": _camel_path(token)}
    if any(normalized.startswith(prefix) for prefix in ("fra", "frame")):
        return {"kind": "field", "field_id": normalized, "label": _screen_label(token), "control_type": "fieldset", "data_type": "string", "required": False, "binding_path": _camel_path(token)}
    if normalized.startswith("lbl") or normalized.startswith("label"):
        return {"kind": "field", "field_id": normalized, "label": _screen_label(token), "control_type": "output", "data_type": _data_type_for_field(token), "required": False, "binding_path": _camel_path(token)}
    if any(normalized.startswith(prefix) for prefix in ("chk", "opt", "rdo")):
        control_type = "checkbox" if normalized.startswith("chk") else "radio"
        return {"kind": "field", "field_id": normalized, "label": _screen_label(token), "control_type": control_type, "data_type": "boolean", "required": False, "binding_path": _camel_path(token)}
    if any(normalized.startswith(prefix) for prefix in ("cbo", "cmb", "lst")):
        return {"kind": "field", "field_id": normalized, "label": _screen_label(token), "control_type": "select", "data_type": "string", "required": False, "binding_path": _camel_path(token)}
    if normalized.startswith("dtp") or "date" in normalized or normalized.startswith("dt"):
        return {"kind": "field", "field_id": normalized, "label": _screen_label(token), "control_type": "date", "data_type": "date", "required": False, "binding_path": _camel_path(token)}
    data_type = _data_type_for_field(token)
    return {
        "kind": "field",
        "field_id": normalized or _slug_identifier(token),
        "label": _screen_label(token),
        "control_type": _control_type_for_field(token),
        "data_type": data_type,
        "required": any(word in normalized for word in ("account", "customer", "amount", "name", "password")),
        "binding_path": _camel_path(token),
    }


def _control_type_for_field(field_name: str) -> str:
    lowered = str(field_name or "").lower()
    normalized = _normalize_name(field_name)
    if normalized.startswith("mnu"):
        return "nav"
    if normalized.startswith("lbl") or normalized.startswith("label"):
        return "output"
    if any(normalized.startswith(prefix) for prefix in ("fra", "frame")):
        return "fieldset"
    if any(normalized.startswith(prefix) for prefix in ("opt", "rdo")):
        return "radio"
    if normalized.startswith("chk"):
        return "checkbox"
    if any(normalized.startswith(prefix) for prefix in ("cbo", "cmb", "lst")):
        return "select"
    if normalized.startswith("dtp"):
        return "date"
    if "password" in lowered:
        return "password"
    if any(token in lowered for token in ("date", "dob", "dt")):
        return "date"
    if any(token in lowered for token in ("amount", "balance", "rate", "total")):
        return "currency"
    if any(token in lowered for token in ("email",)):
        return "email"
    if any(token in lowered for token in ("phone", "mobile", "tel")):
        return "phone"
    return "text"


def _binding_direction_for_control_type(control_type: str) -> str:
    lowered = str(control_type or "").strip().lower()
    if lowered in {"output", "fieldset", "nav"}:
        return "read"
    return "read_write"


def _data_type_for_field(field_name: str) -> str:
    lowered = str(field_name or "").lower()
    if any(token in lowered for token in ("amount", "balance", "rate", "total")):
        return "currency"
    if any(token in lowered for token in ("id", "account", "number", "qty", "count")):
        return "identifier"
    if "date" in lowered or lowered.startswith("dt"):
        return "date"
    return "string"


def _is_write_contract(contract: dict[str, Any]) -> bool:
    method = str(contract.get("method", "")).strip().upper()
    return method in {"POST", "PUT", "PATCH", "DELETE"}


def _service_operation_name(contract: dict[str, Any]) -> str:
    name = str(contract.get("name", "")).strip()
    if name:
        return _camel_path(name)
    path = str(contract.get("path", "")).strip().split("/")[-1] or "operation"
    return _camel_path(path)


def _select_handler(dossier: dict[str, Any], *tokens: str) -> str:
    handlers = [str(handler).strip() for handler in _as_list(dossier.get("event_handlers")) if str(handler).strip()]
    for handler in handlers:
        lowered = handler.lower()
        if any(token in lowered for token in tokens):
            return handler
    return handlers[0] if handlers else ""
