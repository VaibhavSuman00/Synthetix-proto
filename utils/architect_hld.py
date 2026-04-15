from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _slug(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", _clean(value).lower())
    return text.strip("-") or "artifact"


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, default=str, separators=(",", ":"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _artifact_hashes(architect_package: dict[str, Any]) -> dict[str, str]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    hashes: dict[str, str] = {}
    for key, value in sorted(artifacts.items()):
        hashes[key] = _sha256_text(_stable_json(value))
    return hashes


def _codebase_id(state: dict[str, Any], parsed: dict[str, Any]) -> str:
    integration_context = _as_dict(state.get("integration_context"))
    brownfield = _as_dict(integration_context.get("brownfield"))
    repo_url = _clean(state.get("repo_url")) or _clean(brownfield.get("repo_url"))
    if repo_url:
        name = repo_url.rstrip("/").rsplit("/", 1)[-1]
        if name.endswith(".git"):
            name = name[:-4]
        return _slug(name)
    analyst = _as_dict(state.get("analyst_output"))
    project_name = _clean(analyst.get("project_name")) or _clean(parsed.get("architecture_name")) or "legacy-modernization"
    return _slug(project_name)


def _service_replacements(traceability: dict[str, Any]) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for mapping in _as_list(traceability.get("mappings")):
        if not isinstance(mapping, dict):
            continue
        source = _as_dict(mapping.get("source"))
        target = _as_dict(mapping.get("target"))
        service_name = _clean(target.get("service"))
        module_name = _clean(source.get("module"))
        if service_name and module_name:
            rows.setdefault(service_name, []).append(module_name)
    return {key: sorted(set(value)) for key, value in rows.items()}


def _module_loc_map(state: dict[str, Any]) -> dict[str, int]:
    analyst = _as_dict(state.get("analyst_output"))
    legacy = _as_dict(analyst.get("legacy_code_inventory"))
    loc_rows = _as_list(legacy.get("source_loc_by_file"))
    loc_map: dict[str, int] = {}
    for row in loc_rows:
        if not isinstance(row, dict):
            continue
        path = _clean(row.get("path"))
        if not path:
            continue
        module_name = Path(path.replace("\\", "/")).stem
        loc_map[module_name] = int(row.get("loc", 0) or 0)
    raw = _as_dict(analyst.get("raw_artifacts"))
    dossiers = _as_list(_as_dict(raw.get("form_dossier")).get("dossiers"))
    for row in dossiers:
        if not isinstance(row, dict):
            continue
        module_name = _clean(row.get("form_name") or row.get("base_form_name"))
        if module_name:
            loc_map[module_name] = int(row.get("source_loc", 0) or loc_map.get(module_name, 0))
    return loc_map


def _module_purpose_map(state: dict[str, Any]) -> dict[str, str]:
    analyst = _as_dict(state.get("analyst_output"))
    raw = _as_dict(analyst.get("raw_artifacts"))
    dossiers = _as_list(_as_dict(raw.get("form_dossier")).get("dossiers"))
    purposes: dict[str, str] = {}
    for row in dossiers:
        if not isinstance(row, dict):
            continue
        module_name = _clean(row.get("form_name") or row.get("base_form_name"))
        purpose = _clean(row.get("purpose") or row.get("business_use"))
        if module_name and purpose:
            purposes[module_name] = purpose
    return purposes


def _global_state_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    analyst = _as_dict(state.get("analyst_output"))
    raw = _as_dict(analyst.get("raw_artifacts"))
    variables = _as_list(_as_dict(raw.get("global_module_inventory")).get("variables"))
    if not variables:
        legacy_inventory = _as_dict(analyst.get("legacy_code_inventory"))
        variables = _as_list(legacy_inventory.get("module_global_declarations"))
    rows: list[dict[str, Any]] = []
    for row in variables:
        if not isinstance(row, dict):
            continue
        variable_name = _clean(row.get("name") or row.get("symbol"))
        used_in_modules = _as_list(row.get("used_in_modules"))
        if not used_in_modules and _clean(row.get("source_file")):
            used_in_modules = [_clean(Path(_clean(row.get("source_file"))).stem)]
        rows.append(
            {
                "name": variable_name,
                "used_in_modules": ", ".join(str(value).strip() for value in used_in_modules if str(value).strip()),
                "owning_service": _clean(row.get("owning_service")) or "TBD",
                "migration_blocker": "Yes" if len(used_in_modules) >= 2 else "No",
            }
        )
    return rows


def _known_unknowns(state: dict[str, Any], architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    technical_debt = _as_dict(_as_dict(architect_handoff.get("brownfield_context")).get("technical_debt_policy"))
    connection_patterns = _as_list(technical_debt.get("connection_patterns"))
    dependencies = [str(value).strip() for value in _as_list(technical_debt.get("eliminate")) if str(value).strip()]
    unknowns: list[dict[str, str]] = []
    if dependencies:
        unknowns.append(
            {
                "item": "Runtime dependency registration outside the repository",
                "detail": f"Static analysis found external dependencies such as {', '.join(dependencies[:3])}, but deployment-time registration and version pinning cannot be confirmed from source alone.",
                "blocks_phase": "Phase 1",
                "resolution_path": "Validate runtime images / installer manifests before finalizing shell and authentication cutover.",
            }
        )
    if connection_patterns:
        unknowns.append(
            {
                "item": "Connection string secret resolution",
                "detail": "Connection variants were extracted from code, but secret material and environment-specific overrides cannot be confirmed from static analysis.",
                "blocks_phase": "Phase 2",
                "resolution_path": "Confirm production secret source and runtime configuration path with client operations.",
            }
        )
    unknowns.append(
        {
            "item": "External batch or scheduler orchestration",
            "detail": "The repository does not prove whether reporting, reconciliation, or end-of-day workflows are triggered by external schedulers outside the codebase.",
            "blocks_phase": "Phase 4",
            "resolution_path": "Confirm production job schedule and operator runbooks before finalizing migration constraints.",
        }
    )
    unknowns.append(
        {
            "item": "Production data volume and concurrency baseline",
            "detail": "Static analysis identifies write paths and concurrency risks, but not live transaction volume, peak user load, or data retention size.",
            "blocks_phase": "Phase 3",
            "resolution_path": "Collect production telemetry / DBA baselines before setting final performance and scaling targets.",
        }
    )
    return unknowns[:4]


def _legacy_component_inventory(state: dict[str, Any], architect_package: dict[str, Any]) -> list[dict[str, Any]]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    traceability = _as_dict(artifacts.get("traceability_matrix"))
    coupling = _as_dict(artifacts.get("coupling_heatmap"))
    loc_by_module = _module_loc_map(state)
    purpose_by_module = _module_purpose_map(state)
    coupling_by_module = {
        _clean(row.get("name")): row
        for row in _as_list(coupling.get("modules"))
        if isinstance(row, dict) and _clean(row.get("name"))
    }
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for mapping in _as_list(traceability.get("mappings")):
        if not isinstance(mapping, dict):
            continue
        source = _as_dict(mapping.get("source"))
        target = _as_dict(mapping.get("target"))
        module_name = _clean(source.get("module"))
        if not module_name or module_name in seen:
            continue
        seen.add(module_name)
        coupling_row = _as_dict(coupling_by_module.get(module_name))
        rows.append(
            {
                "module": module_name,
                "purpose": purpose_by_module.get(module_name) or "Legacy workflow module.",
                "loc": str(loc_by_module.get(module_name, 0)),
                "service": _clean(target.get("service")),
                "instability": str(coupling_row.get("instability", "")),
                "risk_tier": _clean(coupling_row.get("risk_tier")) or "Unknown",
            }
        )
    return rows


def _dependency_matrix_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    analyst = _as_dict(state.get("analyst_output"))
    legacy = _as_dict(analyst.get("legacy_code_inventory"))
    chunks = _as_list(_as_dict(legacy.get("chunk_manifest_v1")).get("chunks"))
    rows: list[dict[str, str]] = []
    for row in chunks:
        if not isinstance(row, dict):
            continue
        files = [Path(str(value)).stem for value in _as_list(row.get("files")) if str(value).strip()]
        if not files:
            continue
        rows.append(
            {
                "module_group": ", ".join(files),
                "depends_on": ", ".join(str(value).strip() for value in _as_list(row.get("depends_on_chunks")) if str(value).strip()) or "None",
                "observation": "Dependency grouping extracted from chunk manifest adjacency.",
            }
        )
    return rows


def _legacy_diagram_spec(state: dict[str, Any]) -> dict[str, Any]:
    analyst = _as_dict(state.get("analyst_output"))
    legacy = _as_dict(analyst.get("legacy_code_inventory"))
    chunks = _as_list(_as_dict(legacy.get("chunk_manifest_v1")).get("chunks"))
    chunk_labels: dict[str, str] = {}
    nodes: list[dict[str, str]] = []
    edges: list[dict[str, str]] = []
    for idx, row in enumerate(chunks, start=1):
        if not isinstance(row, dict):
            continue
        chunk_id = _clean(row.get("chunk_id")) or f"chunk-{idx}"
        files = [Path(str(value)).stem for value in _as_list(row.get("files")) if str(value).strip()]
        label = ", ".join(files[:2]) or chunk_id
        chunk_labels[chunk_id] = label
        nodes.append({"id": chunk_id, "label": label, "group": "legacy"})
    for row in chunks:
        if not isinstance(row, dict):
            continue
        chunk_id = _clean(row.get("chunk_id"))
        for dep in _as_list(row.get("depends_on_chunks")):
            dep_id = _clean(dep)
            if chunk_id and dep_id and dep_id in chunk_labels:
                edges.append({"from": dep_id, "to": chunk_id})
    if not nodes:
        inventory = _legacy_component_inventory(state, {"artifacts": {"traceability_matrix": {"mappings": []}, "coupling_heatmap": {"modules": []}}})
        nodes = [{"id": row.get("module", ""), "label": row.get("module", ""), "group": "legacy"} for row in inventory[:8] if _clean(row.get("module"))]
    return {"nodes": nodes[:10], "edges": edges[:12]}


def _loc_analysis_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    loc_map = _module_loc_map(state)
    rows = sorted(loc_map.items(), key=lambda item: int(item[1] or 0), reverse=True)
    return [
        {
            "module": module,
            "loc": str(loc),
            "classification": "Large" if int(loc) >= 1000 else "Medium" if int(loc) >= 400 else "Small",
        }
        for module, loc in rows[:12]
    ]


def _business_capability_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    purpose_map = _module_purpose_map(state)
    rows: list[dict[str, str]] = []
    for idx, (module, purpose) in enumerate(sorted(purpose_map.items()), start=1):
        rows.append(
            {
                "capability": f"Capability {idx}",
                "legacy_module": module,
                "description": purpose,
            }
        )
    return rows[:10]


def _target_diagram_spec(services: list[dict[str, Any]], architect_package: dict[str, Any]) -> dict[str, Any]:
    nodes = []
    for service in services:
        if not isinstance(service, dict):
            continue
        name = _clean(service.get("name"))
        if name:
            nodes.append({"id": name, "label": name, "group": "target"})
    edges: list[dict[str, str]] = []
    ownership = _as_dict(_as_dict(architect_package.get("artifacts")).get("data_ownership_matrix"))
    for row in _as_list(ownership.get("entities")):
        if not isinstance(row, dict):
            continue
        owner = _clean(row.get("owning_service"))
        for reader in _as_list(row.get("read_services")):
            reader_name = _clean(reader)
            if owner and reader_name and owner != reader_name:
                edge = {"from": reader_name, "to": owner}
                if edge not in edges:
                    edges.append(edge)
    if not edges and len(nodes) > 1:
        for left, right in zip(nodes, nodes[1:]):
            edges.append({"from": _clean(left.get("id")), "to": _clean(right.get("id"))})
    return {"nodes": nodes[:10], "edges": edges[:12]}


def _legacy_technical_debt(architect_package: dict[str, Any], architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    risk_register = _as_dict(artifacts.get("component_risk_register"))
    handoff_debt = _as_dict(_as_dict(architect_handoff.get("brownfield_context")).get("technical_debt_policy"))
    detector_rows = [row for row in _as_list(handoff_debt.get("risk_detector_findings")) if isinstance(row, dict)]
    debt_rows: list[dict[str, str]] = []
    for row in _as_list(risk_register.get("services")):
        if not isinstance(row, dict):
            continue
        tier = _clean(row.get("risk_tier"))
        if tier not in {"High", "Critical"}:
            continue
        mitigations = _as_list(row.get("mitigation_recommendations"))
        debt_rows.append(
            {
                "item": f"{_clean(row.get('service'))} migration risk",
                "severity": tier,
                "migration_impact": f"Affects {(_clean(row.get('service')) or 'service')} delivery sequencing and review gates.",
                "affected_phase": "See migration plan",
                "evidence": "; ".join(str(value).strip() for value in mitigations[:2] if str(value).strip()) or "Risk register mitigation required.",
            }
        )
    for row in detector_rows[:4]:
        debt_rows.append(
            {
                "item": _clean(row.get("signal")) or "legacy-detector-finding",
                "severity": _clean(row.get("severity")).upper() or "MEDIUM",
                "migration_impact": _clean(row.get("detail")) or "Static detector finding requires mitigation during migration.",
                "affected_phase": "Phase 3" if "transaction" in _clean(row.get("detail")).lower() else "Phase 2",
                "evidence": _clean(row.get("detail")) or "Detector output",
            }
        )
    return debt_rows[:8]


def _service_inventory(architect_package: dict[str, Any], services: list[dict[str, Any]]) -> list[dict[str, Any]]:
    traceability = _as_dict(_as_dict(architect_package.get("artifacts")).get("traceability_matrix"))
    replacements = _service_replacements(traceability)
    rows: list[dict[str, Any]] = []
    for service in services:
        if not isinstance(service, dict):
            continue
        service_name = _clean(service.get("name"))
        if not service_name:
            continue
        rows.append(
            {
                "service": service_name,
                "responsibility": _clean(service.get("responsibility")),
                "replaces": ", ".join(replacements.get(service_name, [])),
                "database": _clean(service.get("database")),
                "api_type": _clean(service.get("api_type")) or "REST",
            }
        )
    return rows


def _list_sentence(values: list[str], *, fallback: str = "No source evidence was available.") -> str:
    cleaned = [str(value).strip() for value in values if str(value).strip()]
    if not cleaned:
        return fallback
    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) == 2:
        return f"{cleaned[0]} and {cleaned[1]}"
    return f"{', '.join(cleaned[:-1])}, and {cleaned[-1]}"


def _architect_services(architect_handoff: dict[str, Any], services: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates = _as_list(_as_dict(architect_handoff.get("system_context")).get("services"))
    rows = [row for row in candidates if isinstance(row, dict) and _clean(row.get("name"))]
    if rows:
        return rows
    return [row for row in services if isinstance(row, dict) and _clean(row.get("name"))]


def _legacy_external_dependencies(state: dict[str, Any], architect_handoff: dict[str, Any]) -> list[str]:
    analyst = _as_dict(state.get("analyst_output"))
    raw = _as_dict(analyst.get("raw_artifacts"))
    deps = [
        _clean(row.get("name"))
        for row in _as_list(_as_dict(raw.get("dependency_inventory")).get("dependencies"))
        if isinstance(row, dict) and _clean(row.get("name"))
    ]
    if deps:
        return deps
    return [
        _clean(value)
        for value in _as_list(_as_dict(_as_dict(architect_handoff.get("brownfield_context")).get("technical_debt_policy")).get("eliminate"))
        if _clean(value)
    ]


def _legacy_connection_pattern_rows(state: dict[str, Any], architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    analyst = _as_dict(state.get("analyst_output"))
    raw = _as_dict(analyst.get("raw_artifacts"))
    variants = _as_list(_as_dict(raw.get("connection_string_variants")).get("variants"))
    rows: list[dict[str, str]] = []
    for row in variants:
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "name": _clean(row.get("name")) or "legacy-connection",
                "provider": _clean(row.get("provider")) or "TBD",
                "detail": _clean(row.get("connection_string")) or "Connection string present in source evidence.",
            }
        )
    if rows:
        return rows
    for row in _as_list(_as_dict(_as_dict(architect_handoff.get("brownfield_context")).get("technical_debt_policy")).get("connection_patterns")):
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "name": _clean(row.get("name")) or "legacy-connection",
                "provider": _clean(row.get("provider")) or "TBD",
                "detail": _clean(row.get("detail")) or "Connection pattern extracted from technical debt policy.",
            }
        )
    return rows


def _risk_detector_rows(state: dict[str, Any], architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    analyst = _as_dict(state.get("analyst_output"))
    raw = _as_dict(analyst.get("raw_artifacts"))
    findings = _as_list(_as_dict(raw.get("static_risk_detectors")).get("findings"))
    rows: list[dict[str, str]] = []
    for row in findings:
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "signal": _clean(row.get("signal")) or "legacy-risk",
                "severity": _clean(row.get("severity")).upper() or "MEDIUM",
                "detail": _clean(row.get("message")) or _clean(row.get("detail")) or "Detector finding requires migration review.",
            }
        )
    if rows:
        return rows
    findings = _as_list(_as_dict(_as_dict(architect_handoff.get("brownfield_context")).get("technical_debt_policy")).get("risk_detector_findings"))
    for row in findings:
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "signal": _clean(row.get("signal")) or "legacy-risk",
                "severity": _clean(row.get("severity")).upper() or "MEDIUM",
                "detail": _clean(row.get("detail")) or "Detector finding requires migration review.",
            }
        )
    return rows


def _golden_flow_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    analyst = _as_dict(state.get("analyst_output"))
    raw = _as_dict(analyst.get("raw_artifacts"))
    flows = _as_list(_as_dict(raw.get("golden_flows")).get("flows"))
    rows: list[dict[str, str]] = []
    for idx, row in enumerate(flows, start=1):
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "flow": _clean(row.get("id")) or f"GF-{idx:03d}",
                "description": _clean(row.get("description")) or _clean(row.get("name")) or "Legacy golden flow.",
            }
        )
    return rows


def _legacy_tech_stack_rows(state: dict[str, Any], architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    loc_map = _module_loc_map(state)
    dependencies = _legacy_external_dependencies(state, architect_handoff)
    connection_patterns = _legacy_connection_pattern_rows(state, architect_handoff)
    rows = [
        {"layer": "Presentation", "technology": "VB6 Forms / MDI", "notes": f"{len(loc_map)} mapped modules in legacy UI flow inventory."},
        {"layer": "Data Access", "technology": "ADO / inline SQL", "notes": f"{len(_legacy_connection_pattern_rows(state, architect_handoff))} connection pattern(s) extracted from source evidence."},
        {"layer": "Dependencies", "technology": _list_sentence(dependencies[:3], fallback="Legacy COM/OCX dependencies require confirmation."), "notes": "External binary/runtime dependencies extracted from static analysis."},
    ]
    if connection_patterns:
        rows.append(
            {
                "layer": "Database Connectivity",
                "technology": _clean(connection_patterns[0].get("provider")) or "Legacy provider",
                "notes": _clean(connection_patterns[0].get("detail")),
            }
        )
    return rows


def _target_technology_rows(services: list[dict[str, Any]], architect_handoff: dict[str, Any], state: dict[str, Any]) -> list[dict[str, str]]:
    target_language = _clean(state.get("modernization_language")) or "C#"
    infra = _as_dict(_as_dict(architect_handoff.get("system_context")).get("infrastructure"))
    runtime = _clean(infra.get("container_orchestration")) or "Docker-local / cloud-portable"
    persistence = _list_sentence(
        [_clean(row.get("database")) for row in services if isinstance(row, dict) and _clean(row.get("database"))],
        fallback="Persistence strategy to be confirmed from data ownership matrix.",
    )
    return [
        {"domain": "Application Runtime", "target_stack": f"{target_language} services", "notes": f"{len([row for row in services if isinstance(row, dict) and _clean(row.get('name'))])} service boundary(ies) in target architecture."},
        {"domain": "API Strategy", "target_stack": "RESTful APIs", "notes": f"{len(_as_list(architect_handoff.get('interface_contracts')))} draft operation(s) in current contract inventory."},
        {"domain": "Deployment", "target_stack": runtime, "notes": "Migration-period dual run remains a required constraint."},
        {"domain": "Persistence", "target_stack": persistence, "notes": "Target data ownership is derived from the architect data ownership matrix."},
    ]


def _deployment_component_rows(architect_handoff: dict[str, Any], services: list[dict[str, Any]]) -> list[dict[str, str]]:
    infra = _as_dict(_as_dict(architect_handoff.get("system_context")).get("infrastructure"))
    runtime = _clean(infra.get("container_orchestration")) or "Docker-local / cloud-portable"
    cicd = _clean(infra.get("ci_cd")) or "TBD"
    rows = [
        {"component": "Runtime Platform", "role": runtime, "notes": "Primary execution surface for target services."},
        {"component": "Delivery Pipeline", "role": cicd, "notes": "CI/CD expectation from architect infrastructure context."},
    ]
    for service in services:
        if not isinstance(service, dict) or not _clean(service.get("name")):
            continue
        rows.append(
            {
                "component": _clean(service.get("name")),
                "role": _clean(service.get("api_type")) or "REST service",
                "notes": _clean(service.get("database")) or "Stateless/API-facing service boundary.",
            }
        )
    return rows[:10]


def _service_architecture_summary(services: list[dict[str, Any]], architect_package: dict[str, Any]) -> str:
    inventory = _service_inventory(architect_package, services)
    names = [_clean(row.get("service")) for row in inventory if _clean(row.get("service"))]
    return (
        f"The target estate is decomposed into {len(names)} bounded service contexts: "
        f"{_list_sentence(names, fallback='no service boundaries were synthesized')}."
    )


def _content_words(text: str) -> set[str]:
    stop_words = {
        "the", "and", "for", "with", "that", "this", "from", "into", "must", "will",
        "have", "has", "are", "was", "were", "their", "than", "then", "them", "across",
        "where", "while", "after", "before", "during", "because", "service", "services",
        "legacy", "target", "migration", "architecture", "architectural", "principle",
    }
    return {
        token for token in re.findall(r"[a-z0-9]+", _clean(text).lower())
        if len(token) > 2 and token not in stop_words
    }


def _overlap_ratio(left: str, right: str) -> float:
    left_words = _content_words(left)
    right_words = _content_words(right)
    if not left_words or not right_words:
        return 0.0
    return len(left_words.intersection(right_words)) / float(max(len(left_words), len(right_words)))


def _adr_theme_label(adr: dict[str, Any], idx: int) -> str:
    target_services = {
        _clean(value)
        for value in _as_list(_as_dict(adr.get("traceability")).get("target_services"))
        if _clean(value)
    }
    if "AuthenticationService" in target_services:
        return "Identity and Session Boundary"
    if "ReferenceDataService" in target_services:
        return "Reference Data and Settings Isolation"
    if "TransactionService" in target_services:
        return "Transactional Consistency"
    if "ReportingService" in target_services:
        return "Reporting Isolation"
    if "ExperienceShell" in target_services:
        return "Presentation Shell Separation"
    if "CustomerService" in target_services:
        return "Customer and Reference Ownership"
    lowered = " ".join(
        [
            _clean(adr.get("title")).lower(),
            _clean(adr.get("decision")).lower(),
            " ".join(value.lower() for value in target_services),
        ]
    )
    if any(token in lowered for token in ("auth", "identity", "session", "token")):
        return "Identity and Session Boundary"
    if any(token in lowered for token in ("customer", "profile", "account opening", "reference")):
        return "Customer and Reference Ownership"
    if any(token in lowered for token in ("transaction", "deposit", "withdraw", "ledger")):
        return "Transactional Consistency"
    if any(token in lowered for token in ("report", "statement", "daily", "within")):
        return "Reporting Isolation"
    if any(token in lowered for token in ("experience", "shell", "menu", "splash", "mdi")):
        return "Presentation Shell Separation"
    return f"Architectural Principle {idx}"


def _build_principle_rows(adrs: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    prior_rationales: list[str] = []
    for idx, adr in enumerate(adrs, start=1):
        if not isinstance(adr, dict):
            continue
        title = _clean(adr.get("title")) or f"ADR {idx}"
        decision = _clean(adr.get("decision")) or title
        context = _clean(_as_dict(adr.get("context")).get("narrative"))
        traceability = _as_dict(adr.get("traceability"))
        services = [value for value in (_clean(item) for item in _as_list(traceability.get("target_services"))) if value]
        modules = [value for value in (_clean(item) for item in _as_list(traceability.get("source_modules"))) if value]
        principle = _adr_theme_label(adr, idx)
        rationale = context or (
            f"This principle exists to move {_list_sentence(modules, fallback='the mapped legacy scope')} into "
            f"{_list_sentence(services, fallback='an explicit target boundary')} with clearer ownership and reviewable contracts."
        )
        if any(_overlap_ratio(rationale, prior) >= 0.6 for prior in prior_rationales):
            rationale = (
                f"{_list_sentence(services, fallback='This boundary')} replaces {_list_sentence(modules, fallback='legacy modules')} "
                f"so delivery sequencing, data ownership, and migration review can be handled explicitly instead of through implicit VB6 coupling."
            )
        prior_rationales.append(rationale)
        rows.append(
            {
                "principle": principle,
                "decision": decision,
                "rationale": rationale,
                "adr_refs": _clean(adr.get("id")) or f"ADR-{idx:03d}",
            }
        )
    return rows


def _service_phase_map(architect_package: dict[str, Any], architect_handoff: dict[str, Any]) -> dict[str, str]:
    phase_map: dict[str, str] = {}
    for row in _as_list(_as_dict(_as_dict(architect_package.get("artifacts")).get("strangler_migration_plan")).get("phases")):
        if not isinstance(row, dict):
            continue
        service_name = _clean(row.get("target_service"))
        phase_name = _clean(row.get("name")) or f"Phase {_clean(row.get('phase'))}"
        if service_name and phase_name:
            phase_map[service_name] = phase_name
    for row in _as_list(architect_handoff.get("component_specs")):
        if not isinstance(row, dict):
            continue
        service_name = _clean(row.get("component_name"))
        phase_number = _clean(row.get("phase"))
        if service_name and phase_number and service_name not in phase_map:
            phase_map[service_name] = f"Phase {phase_number}"
    return phase_map


def _service_database_name(service: dict[str, Any]) -> str:
    service_name = _clean(service.get("name"))
    database = _clean(service.get("database"))
    if database:
        return database
    if service_name:
        return f"{service_name}DB"
    return "ServiceDB"


def _c4_actor_rows(state: dict[str, Any], codebase_id: str) -> list[dict[str, str]]:
    actor_rows: list[dict[str, str]] = []
    ba_brief = _as_dict(state.get("ba_brief"))
    users = _as_list(ba_brief.get("user_population"))
    for entry in users:
        if isinstance(entry, dict):
            name = _clean(entry.get("name") or entry.get("type") or entry.get("role"))
            description = _clean(entry.get("description") or entry.get("detail"))
        else:
            name = _clean(entry)
            description = ""
        if not name:
            continue
        actor_rows.append(
            {
                "actor___system": name,
                "type": "User",
                "description": description or "Primary user population extracted from BA brief.",
                "interaction": "Direct application usage",
            }
        )
    if not actor_rows:
        actor_rows.append(
            {
                "actor___system": _placeholder("Populate user population from ba_brief"),
                "type": "User",
                "description": "Source: ba_brief.user_population",
                "interaction": "TBD",
            }
        )
    actor_rows.append(
        {
            "actor___system": codebase_id.replace("-", " ").upper(),
            "type": "System",
            "description": "Modernized target banking platform replacing the legacy brownfield estate.",
            "interaction": "Central system",
        }
    )
    for dep in _legacy_external_dependencies(state, {}):
        lowered = dep.lower()
        if lowered.endswith((".ocx", ".dll")) or any(token in lowered for token in ("mscomct2", "dbgrid32", "msflxgrd", "msmask", "ocx", "dll")):
            continue
        actor_rows.append(
            {
                "actor___system": dep,
                "type": "External System",
                "description": "External dependency evidenced from static analysis.",
                "interaction": "Inbound / outbound integration",
            }
        )
    return actor_rows[:10]


def _c4_container_rows(
    architect_package: dict[str, Any],
    architect_handoff: dict[str, Any],
    services: list[dict[str, Any]],
    state: dict[str, Any],
) -> list[dict[str, str]]:
    phase_map = _service_phase_map(architect_package, architect_handoff)
    rows: list[dict[str, str]] = []
    service_names = [_clean(service.get("name")) for service in services if isinstance(service, dict) and _clean(service.get("name"))]
    has_shell = any(name.lower() == "experienceshell" for name in service_names)
    target_language = _clean(state.get("modernization_language")) or "C#"
    if has_shell:
        rows.append(
            {
                "container": "Web Application",
                "technology": f"{target_language} Razor Pages",
                "responsibility": "Presentation shell, splash, menu routing, and client-facing workflow entry points.",
                "depends_on": "API Gateway",
                "phase": phase_map.get("ExperienceShell", "Phase 1"),
            }
        )
    if len(service_names) >= 2:
        rows.append(
            {
                "container": "API Gateway",
                "technology": "Gateway / reverse proxy",
                "responsibility": "Routes requests, enforces auth policy, and centralizes edge concerns for multi-service delivery.",
                "depends_on": _list_sentence(service_names),
                "phase": "Phase 1",
            }
        )
    for service in services:
        if not isinstance(service, dict):
            continue
        service_name = _clean(service.get("name"))
        if not service_name:
            continue
        rows.append(
            {
                "container": service_name,
                "technology": f"{target_language} {(_clean(service.get('api_type')) or 'service').replace('_', ' ')}",
                "responsibility": _clean(service.get("responsibility")) or f"{service_name} bounded context.",
                "depends_on": _service_database_name(service),
                "phase": phase_map.get(service_name, "TBD"),
            }
        )
        rows.append(
            {
                "container": _service_database_name(service),
                "technology": _clean(service.get("database")) or "Service-owned relational database",
                "responsibility": f"Private persistence store owned by {service_name}.",
                "depends_on": service_name,
                "phase": phase_map.get(service_name, "TBD"),
            }
        )
    if any(name == "TransactionService" for name in service_names):
        rows.append(
            {
                "container": "Message Bus",
                "technology": "Async pub/sub infrastructure",
                "responsibility": "Publishes transaction notifications and cross-service integration events.",
                "depends_on": "TransactionService",
                "phase": "Phase 2",
            }
        )
    needs_cache = any(
        "redis" in _service_database_name(service).lower()
        or "cache" in _clean(service.get("responsibility")).lower()
        or "session" in _clean(service.get("responsibility")).lower()
        or _clean(service.get("name")) in {"AuthenticationService", "ReferenceDataService"}
        for service in services
        if isinstance(service, dict)
    )
    if needs_cache:
        rows.append(
            {
                "container": "Redis Cache",
                "technology": "Redis",
                "responsibility": "Session-state and high-read-volume caching boundary.",
                "depends_on": "AuthenticationService",
                "phase": "Phase 2",
            }
        )
    return rows[:20]


def _highest_risk_service_row(architect_package: dict[str, Any], services: list[dict[str, Any]]) -> dict[str, Any]:
    risk_rows = [
        row for row in _as_list(_as_dict(_as_dict(architect_package.get("artifacts")).get("component_risk_register")).get("services"))
        if isinstance(row, dict) and _clean(row.get("service"))
    ]
    if risk_rows:
        return max(
            risk_rows,
            key=lambda row: (
                float(row.get("composite_risk_score", 0) or 0),
                float(row.get("estimation_modifier", 0) or 0),
            ),
        )
    for service in services:
        if isinstance(service, dict) and _clean(service.get("name")):
            return {"service": _clean(service.get("name")), "risk_tier": "Medium", "composite_risk_score": 0.0, "estimation_modifier": 1.0}
    return {}


def _c4_component_rows(
    architect_package: dict[str, Any],
    architect_handoff: dict[str, Any],
    service_name: str,
) -> list[dict[str, str]]:
    contracts = [
        row for row in _as_list(architect_handoff.get("interface_contracts"))
        if isinstance(row, dict) and _clean(row.get("owner_component")) == service_name
    ]
    business_rules = [
        row for row in _as_list(_as_dict(architect_handoff.get("brownfield_context")).get("business_rules"))
        if isinstance(row, dict) and _clean(row.get("target_service")) == service_name
    ]
    risk_findings = _risk_detector_rows({}, architect_handoff)
    rows: list[dict[str, str]] = []
    for contract in contracts:
        spec = _as_dict(contract.get("spec_content"))
        path = _clean(spec.get("path") or contract.get("path"))
        replaces = [value for value in (_clean(item) for item in _as_list(spec.get("replaces"))) if value]
        operation_name = Path(path or "/operation").name.replace("{", "").replace("}", "").replace("-", " ").title().replace(" ", "")
        rows.append(
            {
                "component": f"{operation_name or 'Service'}Controller",
                "type": "API Controller",
                "responsibility": f"Validates and routes {(_clean(spec.get('method') or contract.get('method')) + ' ' + path).strip()} requests.",
                "source_trace": _list_sentence(replaces, fallback="New - no legacy equivalent"),
                "risk": "Medium",
            }
        )
    for rule in business_rules[:3]:
        rule_id = _clean(rule.get("rule_id"))
        category = _clean(rule.get("category")).replace("_", " ").title() or "Application"
        rows.append(
            {
                "component": f"{category.replace(' ', '')}Service",
                "type": "Application Service",
                "responsibility": _clean(rule.get("implementation_note")) or _clean(rule.get("statement")) or f"Implements {rule_id}.",
                "source_trace": rule_id or "Legacy business rule",
                "risk": "High" if "threshold" in _clean(rule.get("category")) else "Medium",
            }
        )
    if service_name:
        rows.append(
            {
                "component": f"{service_name}Repository",
                "type": "Repository",
                "responsibility": f"Persists and retrieves {service_name} state from the owned data store.",
                "source_trace": "New - no legacy equivalent",
                "risk": "Medium",
            }
        )
    if service_name == "TransactionService":
        rows.append(
            {
                "component": "RollbackGuard",
                "type": "Infrastructure Guard",
                "responsibility": "Coordinates compensating actions and guards multi-write transaction integrity before deposit/withdrawal flows go live.",
                "source_trace": "New - no legacy equivalent",
                "risk": "Critical",
            }
        )
    if not rows:
        rows.append(
            {
                "component": _placeholder("Populate component inventory from contracts, rules, and repositories."),
                "type": "Component",
                "responsibility": "Source: architect handoff",
                "source_trace": "TBD",
                "risk": "TBD",
            }
        )
    deduped: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        key = _clean(row.get("component"))
        if key and key not in seen:
            seen.add(key)
            deduped.append(row)
    while len(deduped) < 4:
        deduped.append(
            {
                "component": f"{service_name}Support{len(deduped) + 1}",
                "type": "Infrastructure Component",
                "responsibility": "Supporting component requiring human architect refinement before implementation sprint.",
                "source_trace": "New - no legacy equivalent",
                "risk": "Medium",
            }
        )
    if service_name == "TransactionService" and risk_findings:
        deduped[0]["risk"] = "High"
    return deduped[:10]


def _c4_other_service_rows(services: list[dict[str, Any]], primary_service: str, architect_package: dict[str, Any]) -> list[dict[str, str]]:
    risk_by_service = {
        _clean(row.get("service")): _clean(row.get("risk_tier")) or "Medium"
        for row in _as_list(_as_dict(_as_dict(architect_package.get("artifacts")).get("component_risk_register")).get("services"))
        if isinstance(row, dict) and _clean(row.get("service"))
    }
    phase_map = _service_phase_map(architect_package, {})
    rows: list[dict[str, str]] = []
    for service in services:
        if not isinstance(service, dict):
            continue
        service_name = _clean(service.get("name"))
        if not service_name or service_name == primary_service:
            continue
        rows.append(
            {
                "service": service_name,
                "risk_tier": risk_by_service.get(service_name) or "Medium",
                "required_before": f"{phase_map.get(service_name, 'Phase TBD')} implementation sprint",
                "completion_owner": "Human architect - required before implementation sprint",
            }
        )
    return rows


def _c4_context_diagram_spec(actor_rows: list[dict[str, str]], codebase_id: str) -> dict[str, Any]:
    nodes: list[dict[str, str]] = []
    edges: list[dict[str, str]] = []
    system_id = _slug(codebase_id)
    for idx, row in enumerate(actor_rows, start=1):
        label = _clean(row.get("actor___system"))
        if not label:
            continue
        node_id = system_id if _clean(row.get("type")).lower() == "system" else f"actor-{idx}"
        group = "target" if node_id == system_id else "legacy"
        nodes.append({"id": node_id, "label": label, "group": group})
        if node_id != system_id:
            edges.append({"from": node_id, "to": system_id})
    return {"nodes": nodes[:10], "edges": edges[:12]}


def _c4_container_diagram_spec(container_rows: list[dict[str, str]]) -> dict[str, Any]:
    nodes: list[dict[str, str]] = []
    edges: list[dict[str, str]] = []
    seen_nodes: set[str] = set()
    for row in container_rows:
        if not isinstance(row, dict):
            continue
        container = _clean(row.get("container"))
        if not container:
            continue
        node_id = _slug(container)
        if node_id in seen_nodes:
            continue
        seen_nodes.add(node_id)
        nodes.append({"id": node_id, "label": container, "group": "target"})
    for row in container_rows:
        if not isinstance(row, dict):
            continue
        source = _slug(_clean(row.get("container")))
        dependency_text = _clean(row.get("depends_on"))
        if not source or not dependency_text:
            continue
        for dep in [value.strip() for value in re.split(r",|\band\b", dependency_text) if value.strip()]:
            dep_id = _slug(dep)
            if dep_id:
                edges.append({"from": source, "to": dep_id})
    return {"nodes": nodes[:12], "edges": edges[:18]}


def _c4_component_diagram_spec(service_name: str, component_rows: list[dict[str, str]]) -> dict[str, Any]:
    nodes = [
        {"id": _slug(_clean(row.get("component"))), "label": _clean(row.get("component")), "group": "target"}
        for row in component_rows
        if isinstance(row, dict) and _clean(row.get("component"))
    ]
    edges: list[dict[str, str]] = []
    ordered = [_slug(_clean(row.get("component"))) for row in component_rows if isinstance(row, dict) and _clean(row.get("component"))]
    controller_ids = [
        _slug(_clean(row.get("component")))
        for row in component_rows
        if isinstance(row, dict) and "controller" in _clean(row.get("type")).lower()
    ]
    app_service_ids = [
        _slug(_clean(row.get("component")))
        for row in component_rows
        if isinstance(row, dict) and "service" in _clean(row.get("type")).lower() and "controller" not in _clean(row.get("type")).lower()
    ]
    repository_ids = [
        _slug(_clean(row.get("component")))
        for row in component_rows
        if isinstance(row, dict) and "repository" in _clean(row.get("type")).lower()
    ]
    infrastructure_ids = [
        _slug(_clean(row.get("component")))
        for row in component_rows
        if isinstance(row, dict) and any(token in _clean(row.get("type")).lower() for token in ("infrastructure", "guard"))
    ]
    primary_service = next((component_id for component_id in app_service_ids if "calculation" in component_id or "validator" in component_id), "")
    if not primary_service and app_service_ids:
        primary_service = app_service_ids[0]
    if service_name:
        nodes.insert(0, {"id": _slug(service_name), "label": service_name, "group": "target"})
        service_id = _slug(service_name)
        if controller_ids:
            for controller_id in controller_ids:
                edges.append({"from": service_id, "to": controller_id})
        elif primary_service:
            edges.append({"from": service_id, "to": primary_service})
    if primary_service:
        for controller_id in controller_ids:
            edges.append({"from": controller_id, "to": primary_service})
        for repo_id in repository_ids:
            edges.append({"from": primary_service, "to": repo_id})
        for infra_id in infrastructure_ids:
            edges.append({"from": primary_service, "to": infra_id})
    elif ordered:
        for left, right in zip(ordered, ordered[1:]):
            edges.append({"from": left, "to": right})
    return {"nodes": nodes[:12], "edges": edges[:16]}


def _api_contract_quality_rows(architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    def _shape_field_count(payload: Any) -> int:
        safe = _as_dict(payload)
        direct_fields = [row for row in _as_list(safe.get("fields")) if isinstance(row, dict)]
        if direct_fields:
            return len(direct_fields)
        shape = _as_dict(safe.get("shape"))
        shape_fields = [row for row in _as_list(shape.get("fields")) if isinstance(row, dict)]
        if shape_fields:
            return len(shape_fields)
        total = 0
        for value in safe.values():
            if isinstance(value, dict):
                total = max(total, _shape_field_count(value))
        return total

    rows: list[dict[str, str]] = []
    for contract in _as_list(architect_handoff.get("interface_contracts")):
        if not isinstance(contract, dict):
            continue
        spec = _as_dict(contract.get("spec_content"))
        path = _clean(spec.get("path") or contract.get("path"))
        path_param_count = len(re.findall(r"\{[^}]+\}", path))
        request_count = max(
            _shape_field_count(spec.get("request_body")),
            _shape_field_count(contract.get("request_body")),
            len(_as_list(spec.get("request_fields") or contract.get("request_fields"))),
            path_param_count,
        )
        response_count = max(
            _shape_field_count(spec.get("response_body")),
            _shape_field_count(contract.get("response_body")),
            len(_as_list(spec.get("response_fields") or contract.get("response_fields"))),
        )
        rows.append(
            {
                "service": _clean(contract.get("owner_component")),
                "operation": f"{_clean(spec.get('method') or contract.get('method'))} {path}",
                "request_shape": str(request_count),
                "response_shape": str(response_count),
            }
        )
    return rows


def _target_nfr_rows(architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    constraints = _as_dict(architect_handoff.get("nfr_constraints"))
    performance_rows = [value for value in _as_list(constraints.get("performance")) if _clean(value)]
    observability_rows = [value for value in _as_list(constraints.get("observability")) if _clean(value)]
    security_rows = [value for value in _as_list(constraints.get("security")) if _clean(value)]
    resilience_rows = [value for value in _as_list(constraints.get("resilience")) if _clean(value)]

    def _pick_numeric(values: list[str], default: str) -> str:
        for value in values:
            text = _clean(value)
            if re.search(r"\d", text):
                return text
        return default

    rows = [
        {"category": "Performance", "target___notes": _pick_numeric(performance_rows, "Indicative target: p95 interactive latency <300ms. Client confirmation required.")},
        {"category": "Availability", "target___notes": "Indicative target: 99.9% monthly availability. Client confirmation required."},
        {"category": "Scalability", "target___notes": "Indicative target: support 1000+ concurrent users without horizontal redesign. Client confirmation required."},
        {"category": "Security", "target___notes": _pick_numeric(security_rows, "JWT bearer auth, RBAC enforcement, TLS in transit, and managed secrets. Client confirmation required.")},
        {"category": "Observability", "target___notes": _pick_numeric(observability_rows, "Emit structured logs, traces, and service metrics with actionable alerts. Client confirmation required.")},
        {"category": "Resilience", "target___notes": _pick_numeric(resilience_rows, "Rollback and compensating-action controls required for multi-write transaction flows before go-live. Client confirmation required.")},
        {"category": "Recovery", "target___notes": "Define RPO/RTO and rollback rehearsal criteria before production cutover. Client confirmation required."},
    ]
    return rows


def _migration_constraint_rows(architect_package: dict[str, Any], state: dict[str, Any]) -> list[dict[str, str]]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    migration_plan = _as_dict(artifacts.get("strangler_migration_plan"))
    rows: list[dict[str, str]] = []
    critical_path = [str(value).strip() for value in _as_list(migration_plan.get("critical_path")) if str(value).strip()]
    if critical_path:
        rows.append(
            {
                "constraint": "Critical migration sequence",
                "detail": _list_sentence(critical_path),
                "source": "strangler_migration_plan.critical_path",
            }
        )
    globals_rows = _global_state_resolution_rows(state)
    if globals_rows:
        blockers = [row.get("variable", "") for row in globals_rows if _clean(row.get("blocker")).lower() == "yes" and _clean(row.get("variable"))]
        if blockers:
            rows.append(
                {
                    "constraint": "Global state cutover blockers",
                    "detail": f"Global variables requiring explicit resolution before cutover: {_list_sentence(blockers)}.",
                    "source": "global_state_resolution_plan",
                }
            )
    rows.append(
        {
            "constraint": "Contract governance",
            "detail": "All target contracts remain DRAFT until human architect review and client baseline sign-off are complete.",
            "source": "api_contract_sketches / architect handoff",
        }
    )
    return rows


def _api_topology_rows(architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for contract in _as_list(architect_handoff.get("interface_contracts")):
        if not isinstance(contract, dict):
            continue
        spec_content = _as_dict(contract.get("spec_content"))
        rows.append(
            {
                "service": _clean(contract.get("owner_component")),
                "method": _clean(spec_content.get("method") or contract.get("method")),
                "path": _clean(spec_content.get("path") or contract.get("path")),
                "source_trace": ", ".join(str(value).strip() for value in _as_list(spec_content.get("replaces")) if str(value).strip()),
                "status": "DRAFT",
            }
        )
    return rows


def _target_data_rows(architect_package: dict[str, Any]) -> list[dict[str, str]]:
    ownership = _as_dict(_as_dict(architect_package.get("artifacts")).get("data_ownership_matrix"))
    rows: list[dict[str, str]] = []
    for row in _as_list(ownership.get("entities")):
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "entity": _clean(row.get("name")),
                "owning_service": _clean(row.get("owning_service")),
                "read_services": ", ".join(str(value).strip() for value in _as_list(row.get("read_services")) if str(value).strip()),
                "migration_plan": _clean(row.get("migration_notes")) or "See data ownership matrix.",
            }
        )
    return rows


def _global_state_resolution_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for row in _global_state_rows(state):
        rows.append(
            {
                "variable": _clean(row.get("name")),
                "legacy_usage": _clean(row.get("used_in_modules")),
                "target_strategy": f"Resolve into {_clean(row.get('owning_service'))} owned state or typed contract payload.",
                "blocker": _clean(row.get("migration_blocker")),
            }
        )
    return rows


def _delta_map_rows(architect_package: dict[str, Any]) -> list[dict[str, str]]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    traceability = _as_dict(artifacts.get("traceability_matrix"))
    adrs = _as_list(artifacts.get("architecture_decision_records"))
    adr_by_service: dict[str, str] = {}
    for adr in adrs:
        if not isinstance(adr, dict):
            continue
        adr_id = _clean(adr.get("id"))
        targets = _as_list(_as_dict(adr.get("traceability")).get("target_services"))
        for service_name in targets:
            if _clean(service_name) and adr_id:
                adr_by_service.setdefault(_clean(service_name), adr_id)
    rows: list[dict[str, str]] = []
    for mapping in _as_list(traceability.get("mappings")):
        if not isinstance(mapping, dict):
            continue
        source = _as_dict(mapping.get("source"))
        target = _as_dict(mapping.get("target"))
        service_name = _clean(target.get("service"))
        rows.append(
            {
                "legacy_component": _clean(source.get("module")),
                "target_service": service_name,
                "strategy": _clean(target.get("migration_strategy")) or "Rewrite",
                "target_component": _clean(target.get("component")),
                "adr_ref": adr_by_service.get(service_name) or "ADR-TBD",
            }
        )
    return rows


def _application_purpose_paragraph(state: dict[str, Any], capability_rows: list[dict[str, str]], *, modernized: bool = False) -> str:
    project_name = _clean(_as_dict(state.get("analyst_output")).get("project_name")) or "the application"
    capabilities = [
        _clean(row.get("description")) or _clean(row.get("legacy_module")) or _clean(row.get("capability"))
        for row in capability_rows
        if isinstance(row, dict)
    ]
    capability_names = [text.rstrip(".") for text in capabilities if text][:5]
    if not capability_names:
        base = f"{project_name} is a legacy banking application undergoing modernization."
        return (
            f"The target modernization restructures {project_name} into explicit service boundaries while preserving the evidenced user workflows."
            if modernized else base
        )
    capability_sentence = _list_sentence(capability_names, fallback="core banking workflows")
    if modernized:
        return (
            f"The modernization targets a banking platform that will support {len(capability_names)} core business capability area(s): "
            f"{capability_sentence}. The target design converts these legacy workflows into explicit service, UI, and data ownership boundaries."
        )
    return (
        f"{project_name} operates as a banking application supporting {len(capability_names)} core business capability area(s): "
        f"{capability_sentence}."
    )


def _service_description_rows(
    architect_package: dict[str, Any],
    services: list[dict[str, Any]],
    state: dict[str, Any],
) -> list[dict[str, str]]:
    inventory = _service_inventory(architect_package, services)
    ownership_rows = _target_data_rows(architect_package)
    ownership_by_service: dict[str, list[str]] = defaultdict(list)
    for row in ownership_rows:
        if not isinstance(row, dict):
            continue
        service_name = _clean(row.get("owning_service"))
        entity_name = _clean(row.get("entity"))
        if service_name and entity_name:
            ownership_by_service[service_name].append(entity_name)
    adr_by_service: dict[str, str] = {}
    for adr in _as_list(_as_dict(architect_package.get("artifacts")).get("architecture_decision_records")):
        if not isinstance(adr, dict):
            continue
        adr_id = _clean(adr.get("id"))
        for service_name in _as_list(_as_dict(adr.get("traceability")).get("target_services")):
            clean_service = _clean(service_name)
            if clean_service and adr_id:
                adr_by_service.setdefault(clean_service, adr_id)
    risk_by_service = {
        _clean(row.get("service")): row
        for row in _as_list(_as_dict(_as_dict(architect_package.get("artifacts")).get("component_risk_register")).get("services"))
        if isinstance(row, dict) and _clean(row.get("service"))
    }
    rows: list[dict[str, str]] = []
    for row in inventory:
        if not isinstance(row, dict):
            continue
        service_name = _clean(row.get("service"))
        if not service_name:
            continue
        entities = ownership_by_service.get(service_name, [])
        owned_entities = _list_sentence(entities[:3], fallback="no explicitly owned entities yet")
        risk_row = _as_dict(risk_by_service.get(service_name))
        risk_text = _clean(risk_row.get("primary_risk"))
        modifier = _clean(risk_row.get("estimation_modifier"))
        detail = (
            f"{service_name} replaces {_clean(row.get('replaces')) or 'legacy modules in its boundary'} and owns {owned_entities}."
        )
        if service_name == "TransactionService":
            detail += (
                f" The service is gated by RollbackGuard and currently carries {risk_text or 'elevated transaction risk'} "
                f"with an estimation modifier of {modifier or 'TBD'}."
            )
        elif service_name == "CustomerService":
            detail += " gCustomerID resolution remains a required migration prerequisite before cutover."
        else:
            detail += f" This boundary is governed by {adr_by_service.get(service_name) or 'an ADR to be confirmed'}."
        rows.append(
            {
                "service": service_name,
                "description": detail,
                "adr_ref": adr_by_service.get(service_name) or "ADR-TBD",
            }
        )
    return rows


def _ui_modernization_rows(state: dict[str, Any], architect_package: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    dependencies = [value.lower() for value in _legacy_external_dependencies(state, {})]
    delta_rows = _delta_map_rows(architect_package)
    for row in delta_rows:
        if not isinstance(row, dict):
            continue
        legacy_component = _clean(row.get("legacy_component"))
        if not legacy_component or not legacy_component.lower().startswith("frm"):
            continue
        target_service = _clean(row.get("target_service")) or "ExperienceShell"
        page_slug = legacy_component.lower().replace("frm", "", 1) or "index"
        ocx_notes: list[str] = []
        if any("mscomct2.ocx" in value for value in dependencies):
            ocx_notes.append("MSCOMCT2.OCX confirmation required")
        if any("dbgrid32.ocx" in value for value in dependencies):
            ocx_notes.append("DBGRID32.OCX confirmation required")
        rows.append(
            {
                "legacy_form": legacy_component,
                "target_page": f"/pages/{page_slug}",
                "target_service": target_service,
                "technology_notes": "Razor Pages with ASP.NET Core and service-backed APIs.",
                "ocx_dependencies": ", ".join(ocx_notes) or "No repo-level OCX dependency evidenced for this form.",
                "migration_strategy": _clean(row.get("strategy")) or "Rewrite",
            }
        )
    return rows


def _ocx_retirement_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    deps = [value.upper() for value in _legacy_external_dependencies(state, {})]
    rows: list[dict[str, str]] = []
    if any("MSCOMCT2.OCX" == value for value in deps):
        rows.append(
            {
                "legacy_component": "MSCOMCT2.OCX",
                "target_replacement": "HTML5 date input / modern date picker",
                "notes": "Retire COM date controls during UI rewrite.",
                "effort": "Medium",
            }
        )
    if any("DBGRID32.OCX" == value for value in deps):
        rows.append(
            {
                "legacy_component": "DBGRID32.OCX",
                "target_replacement": "DataTables.js / grid component",
                "notes": "Replace VB6 grid dependency with web-native data grid.",
                "effort": "Medium",
            }
        )
    return rows


def _security_control_rows(architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    controls = [
        ("Authentication", "JWT bearer tokens", "Indicative - confirm issuer, audience, and expiry policy with client."),
        ("Authorization", "RBAC with teller / manager / admin roles", "Indicative - confirm banking role model with client."),
        ("Transport Security", "TLS 1.2+ for all client and service traffic", "Indicative - confirm enterprise transport standard."),
        ("Secrets Management", "Managed secrets vault for connection strings and signing keys", "Indicative - confirm platform choice with client."),
        ("Inter-service Auth", "Service-to-service token validation and policy enforcement", "Indicative - confirm gateway/service mesh pattern."),
        ("Data Classification", "Customer, account, and transaction data handled as confidential banking data", "Indicative - confirm retention/classification policy."),
        ("Audit Logging", "Structured audit trail for login, customer, and transaction actions", "Indicative - confirm required retention and review controls."),
    ]
    return [
        {"control": name, "target_state": target, "status": note}
        for name, target, note in controls
    ]


def _legacy_security_gap_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    dependencies = _legacy_external_dependencies(state, {})
    gaps = [
        {
            "gap": "Legacy authentication/session handling is not described as standards-based token auth.",
            "target_response": "Introduce JWT-based authentication and centralized validation in the target platform.",
        },
        {
            "gap": "Role enforcement is implicit in forms and menu routing rather than explicit policy.",
            "target_response": "Move authorization to RBAC middleware and service-layer checks.",
        },
    ]
    if any(value.lower().endswith(".ocx") for value in dependencies):
        gaps.append(
            {
                "gap": "Legacy OCX/UI dependencies complicate secure patching and runtime standardization.",
                "target_response": "Retire OCX controls during UI modernization and move to supported web controls.",
            }
        )
    return gaps


def _formal_risk_register_rows(state: dict[str, Any], architect_package: dict[str, Any], architect_handoff: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    risk_signals = _risk_detector_rows(state, architect_handoff)
    signal_map = { _clean(row.get("signal")).lower(): row for row in risk_signals if isinstance(row, dict) and _clean(row.get("signal")) }
    if "missing_rollback_guard" in signal_map:
        rows.append({"risk": "RollbackGuard prerequisite missing", "likelihood": "High", "impact": "Critical", "rating": "Critical", "mitigation": "Do not release transaction writes until RollbackGuard design and tests are complete."})
    if "select_max_transactionid" in signal_map:
        rows.append({"risk": "Manual transaction id generation", "likelihood": "High", "impact": "High", "rating": "High", "mitigation": "Replace MAX(id) allocation with database-native sequence/identity generation."})
    globals_rows = _global_state_rows(state)
    if any(_clean(row.get("name")) == "gCustomerID" for row in globals_rows):
        rows.append({"risk": "gCustomerID global state blocker", "likelihood": "High", "impact": "High", "rating": "High", "mitigation": "Resolve customer-context propagation before CustomerService cutover."})
    if any(_clean(row.get("name")) == "gCurrentBalance" for row in globals_rows):
        rows.append({"risk": "gCurrentBalance global state blocker", "likelihood": "High", "impact": "High", "rating": "High", "mitigation": "Move balance state to transaction-owned persistence before transaction cutover."})
    rows.append({"risk": "Unknown production data volumes", "likelihood": "Medium", "impact": "High", "rating": "High", "mitigation": "Confirm peak data volumes and reporting retention before production sizing."})
    rows.append({"risk": "Unknown batch scheduling dependencies", "likelihood": "Medium", "impact": "Medium", "rating": "Medium", "mitigation": "Inventory scheduler/batch dependencies before migration sequence is baselined."})
    return rows[:6]


def _file_module_mapping_rows(state: dict[str, Any]) -> list[dict[str, str]]:
    legacy = _as_dict(_as_dict(state.get("analyst_output")).get("legacy_code_inventory"))
    rows: list[dict[str, str]] = []
    for row in _as_list(legacy.get("source_loc_by_file")):
        if not isinstance(row, dict):
            continue
        path = _clean(row.get("path"))
        if not path:
            continue
        rows.append(
            {
                "file_path": path,
                "module_name": Path(path).stem,
                "loc": str(int(row.get("loc", 0) or 0)),
            }
        )
    return rows


def _domain_glossary_rows(state: dict[str, Any], architect_package: dict[str, Any]) -> list[dict[str, str]]:
    terms = [
        ("RollbackGuard", "Target transaction integrity component required before deposit/withdrawal go-live."),
        ("gCustomerID", "Legacy global variable carrying customer context across form boundaries."),
        ("gCurrentBalance", "Legacy global variable carrying account balance state across transaction flows."),
        ("Strangler Fig", "Migration pattern that incrementally replaces legacy functionality behind stable boundaries."),
        ("Estimation Modifier", "Per-service risk multiplier applied by the architect package for delivery planning."),
        ("ADR", "Architecture Decision Record governing a bounded-context or platform decision."),
        ("Delta Map", "Human-readable mapping from legacy modules to target services and components."),
        ("Golden Flow", "Representative brownfield user journey used for parity anchoring."),
        ("Shared Global State", "Legacy variable dependency crossing a target service boundary."),
        ("Component Risk Register", "Structured risk scoring artifact used for review and estimation."),
        ("Reference Data", "Settings and lookup values separated from customer lifecycle workflows."),
        ("API Gateway", "Target edge component centralizing routing and policy enforcement."),
    ]
    return [{"term": term, "definition": definition} for term, definition in terms]


def _hld_generation_gate(architect_package: dict[str, Any], services: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    package_meta = _as_dict(architect_package.get("package_meta"))
    traceability = _as_dict(artifacts.get("traceability_matrix"))
    coverage = _as_dict(traceability.get("coverage"))
    status = _clean(package_meta.get("status")).upper()
    adrs = _as_list(artifacts.get("architecture_decision_records"))
    traceability_services = {
        _clean(_as_dict(row.get("target")).get("service"))
        for row in _as_list(traceability.get("mappings"))
        if isinstance(row, dict) and _clean(_as_dict(row.get("target")).get("service"))
    }
    reasons: list[str] = []
    if status not in {"COMPLETE", "WARN"}:
        reasons.append("architect_package.status does not permit HLD generation")
    if int(coverage.get("mapped_unmapped", 0) or 0) != 0:
        reasons.append("traceability_matrix has unmapped modules")
    if len(adrs) < len(traceability_services):
        reasons.append("ADR coverage is incomplete for the proposed service boundaries")
    if len(_as_dict(architect_package.get("artifacts"))) < 7:
        reasons.append("not all structured architect artifacts are present")
    if not services:
        reasons.append("no target services are available for HLD synthesis")
    return not reasons, reasons


def _placeholder(text: str) -> str:
    return f"[ {text} ]"


def _legacy_hld_payload(
    state: dict[str, Any],
    parsed: dict[str, Any],
    architect_package: dict[str, Any],
    architect_handoff: dict[str, Any],
    artifact_hashes: dict[str, str],
    codebase_id: str,
) -> dict[str, Any]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    traceability = _as_dict(artifacts.get("traceability_matrix"))
    coupling = _as_dict(artifacts.get("coupling_heatmap"))
    inventory_rows = _legacy_component_inventory(state, architect_package)
    dependencies = _legacy_external_dependencies(state, architect_handoff)
    module_count = len(inventory_rows)
    loc_total = sum(int(row.get("loc", "0") or 0) for row in inventory_rows)
    known_unknowns = _known_unknowns(state, architect_handoff)
    connection_rows = _legacy_connection_pattern_rows(state, architect_handoff)
    global_state_rows = _global_state_rows(state)
    golden_flows = _golden_flow_rows(state)
    risk_rows = _risk_detector_rows(state, architect_handoff)
    dependency_rows = _dependency_matrix_rows(state)
    loc_analysis_rows = _loc_analysis_rows(state)
    capability_rows = _business_capability_rows(state)
    application_purpose = _application_purpose_paragraph(state, capability_rows, modernized=False)
    current_logic_summary = _clean(_as_dict(parsed.get("legacy_system")).get("current_logic_summary")) or "Legacy system context summary is not yet available in the parsed architecture output."
    objectives = _clean(state.get("objectives") or state.get("business_objectives"))
    legacy_inventory = _as_dict(_as_dict(state.get("analyst_output")).get("legacy_code_inventory"))
    loc_breakdown = _as_dict(legacy_inventory.get("loc_breakdown"))
    loc_total = int(loc_breakdown.get("estimation_loc", 0) or loc_total)
    file_module_rows = _file_module_mapping_rows(state)
    integration_rows = []
    for row in _as_list(_as_dict(architect_handoff.get("domain_model")).get("data_ownership")):
        if not isinstance(row, dict):
            continue
        integration_rows.append(
            {
                "entity": _clean(row.get("entity_name")),
                "owner": _clean(row.get("owning_service")),
                "readers": ", ".join(str(value).strip() for value in _as_list(row.get("read_services")) if str(value).strip()),
            }
        )
    return {
        "document_type": "legacy",
        "title": "Legacy High Level Design",
        "cover_subtitle_lines": [
            _clean(_as_dict(state.get("analyst_output")).get("project_name")) or codebase_id.upper(),
            "Current-State Brownfield Architecture Baseline",
        ],
        "codebase_id": codebase_id,
        "version": "0.1",
        "status": "DRAFT",
        "classification": "CONFIDENTIAL",
        "brand_color": "#1B3A5C",
        "accent_color": "#E8511A",
        "critical_color": "#C0392B",
        "docx_path": f"outputs/Legacy-HLD-{codebase_id}-v0.1.docx",
        "metadata_rows": [
            ("Document Title", "Legacy High Level Design"),
            ("Codebase ID", codebase_id),
            ("Version", "0.1"),
            ("Status", "DRAFT"),
            ("Classification", "CONFIDENTIAL"),
        ],
        "cover_warnings": [
            "Sections with sourced placeholders require human architect review before distribution.",
            "Known Unknowns in Section 7 must be resolved or explicitly accepted before baseline sign-off.",
        ],
        "diagram_mermaid": _clean(_as_dict(parsed.get("legacy_system")).get("current_system_diagram_mermaid")),
        "diagram_spec": _legacy_diagram_spec(state),
        "diagram_title": "Current System Diagram",
        "sections": [
            {
                "title": "1. Executive Summary",
                "paragraphs": [
                    f"This Legacy High Level Design establishes the current-state baseline for a {module_count}-module brownfield estate before target decomposition and migration planning.",
                ],
                "subsections": [
                    {
                        "title": "1.1 Legacy Baseline",
                        "paragraphs": [
                            f"Static analysis currently maps {module_count} legacy modules, {loc_total} lines of code, {len(dependencies)} external dependency reference(s), and {len(golden_flows)} captured golden flow(s).",
                            (
                                f"Current LOC breakdown: forms={int(loc_breakdown.get('form_loc', 0) or 0)}, "
                                f"modules={int(loc_breakdown.get('module_loc', 0) or 0)}, "
                                f"reports={int(loc_breakdown.get('report_loc', 0) or 0)}, "
                                f"data environment={int(loc_breakdown.get('data_env_loc', 0) or 0)}, "
                                f"classes={int(loc_breakdown.get('class_loc', 0) or 0)}."
                                if loc_breakdown
                                else "Typed LOC breakdown was not available in the current analyst inventory."
                            ),
                            f"Traceability currently covers {_as_dict(traceability.get('coverage')).get('total_source_modules', module_count)} source modules and the data ownership matrix contains {len(_as_list(_as_dict(artifacts.get('data_ownership_matrix')).get('entities')))} entity row(s).",
                        ],
                    },
                    {
                        "title": "1.2 Purpose of This Baseline",
                        "paragraphs": [
                            current_logic_summary,
                            objectives or "The HLD is intended to provide a human-reviewable baseline before any target-state delivery commitments are made.",
                        ],
                    },
                    {
                        "title": "1.3 Key Architectural Characteristics",
                        "bullets": [
                            f"Coupling analysis produced {len(_as_list(coupling.get('modules')))} module-level instability score(s).",
                            f"Global state inventory currently captures {len(global_state_rows)} variable row(s) requiring resolution during modernization.",
                            f"Risk detector evidence surfaced {len(risk_rows)} named migration risk signal(s).",
                        ],
                    },
                ],
            },
            {
                "title": "2. System Context",
                "subsections": [
                    {
                        "title": "2.1 Application Purpose",
                        "paragraphs": [
                            application_purpose,
                            current_logic_summary,
                        ],
                    },
                    {
                        "title": "2.2 Operational Context",
                        "paragraphs": [
                            f"The application is evidenced by {len(golden_flows)} golden flow(s), indicating a predominantly form-driven and user-initiated execution model.",
                            f"Primary brownfield evidence for current-state understanding comes from analyst inventory, form dossiers, SQL catalogs, and dependency extraction for repo {_clean(state.get('repo_url')) or codebase_id}.",
                        ],
                        "tables": [
                            {
                                "title": "Key Business Capabilities",
                                "columns": ["Capability", "Legacy Module", "Description"],
                                "rows": capability_rows or [
                                    {
                                        "capability": _placeholder("Populate from form dossiers and business-use summaries."),
                                        "legacy_module": "Source: analyst_output.raw_artifacts.form_dossier",
                                        "description": "TBD",
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "title": "2.3 External Integrations",
                        "paragraphs": [
                            f"External integrations extracted from source evidence: {_list_sentence(dependencies, fallback=_placeholder('Populate from symbol_index.external_deps - no dependency rows were available in the current run.'))}",
                        ],
                        "tables": [
                            {
                                "title": "Legacy Technology Stack",
                                "columns": ["Layer", "Technology", "Notes"],
                                "rows": _legacy_tech_stack_rows(state, architect_handoff),
                            }
                        ],
                    },
                    {
                        "title": "2.4 Current Technology Stack",
                        "paragraphs": [
                            f"The current estate combines UI modules, inline database access, and external binary/runtime dependencies such as {_list_sentence(dependencies[:4], fallback='legacy dependencies requiring confirmation')}.",
                        ],
                    },
                ],
            },
            {
                "title": "3. Component Architecture",
                "subsections": [
                    {
                        "title": "3.1 Architecture Overview",
                        "paragraphs": [
                            f"The current application boundary is represented by {module_count} mapped source modules feeding {_as_dict(traceability.get('coverage')).get('mapped', module_count)} current traceability mappings into the target decomposition.",
                            "This section documents the current-state structure exactly as evidenced by the analyst inventory and coupling heatmap; it does not introduce target-state design assumptions.",
                        ],
                    },
                    {
                        "title": "3.2 Current System Diagram",
                        "figure": True,
                    },
                    {
                        "title": "3.3 Module Inventory",
                        "tables": [
                            {
                                "title": "Module Inventory",
                                "columns": ["Module", "Purpose", "LOC", "Mapped Service", "Instability", "Risk Tier"],
                                "rows": inventory_rows,
                            }
                        ],
                    },
                    {
                        "title": "3.4 Module Dependencies Matrix",
                        "tables": [
                            {
                                "title": "Module Dependencies Matrix",
                                "columns": ["Module Group", "Depends On", "Observation"],
                                "rows": dependency_rows or [
                                    {
                                        "module_group": _placeholder("Populate from chunk_manifest_v1 adjacency."),
                                        "depends_on": "Source: chunk_manifest_v1",
                                        "observation": "TBD",
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "title": "3.5 Lines of Code Analysis",
                        "tables": [
                            {
                                "title": "Lines of Code Analysis",
                                "columns": ["Module", "LOC", "Classification"],
                                "rows": loc_analysis_rows,
                            }
                        ],
                    },
                    {
                        "title": "3.6 Architectural Observations",
                        "bullets": [
                            f"Highest-risk modules are represented by {len([row for row in inventory_rows if _clean(row.get('risk_tier')) in {'High', 'Critical'}])} inventory row(s) tagged High/Critical.",
                            f"The current decomposition still depends on legacy data/entity touchpoints across {len(integration_rows)} observed ownership row(s).",
                            "Module-to-service mappings in this section are analytical target references only and do not imply the legacy system already has those service boundaries.",
                        ],
                    },
                ],
            },
            {
                "title": "4. Integration Catalogue",
                "subsections": [
                    {
                        "title": "4.1 Database and Entity Touchpoints",
                        "tables": [
                            {
                                "title": "Legacy Data and Integration Touchpoints",
                                "columns": ["Entity", "Owner", "Readers"],
                                "rows": integration_rows or [
                                    {
                                        "entity": _placeholder("Populate from data_ownership_matrix - integration touchpoints were unavailable in this run."),
                                        "owner": "Source: data_ownership_matrix",
                                        "readers": "TBD",
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "title": "4.2 Connection Patterns",
                        "tables": [
                            {
                                "title": "Connection Patterns",
                                "columns": ["Name", "Provider", "Detail"],
                                "rows": connection_rows or [
                                    {
                                        "name": _placeholder("Populate from connection_string_variants or technical debt policy."),
                                        "provider": "Source: analyst raw artifacts",
                                        "detail": "TBD",
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            {
                "title": "5. Data Architecture",
                "subsections": [
                    {
                        "title": "5.1 Data Touchpoint Summary",
                        "paragraphs": [
                            f"The current-state evidence identifies {len(integration_rows)} entity ownership or read-path row(s) and {len(global_state_rows)} global state variable row(s) that influence migration sequencing.",
                        ],
                    },
                    {
                        "title": "5.2 Global State Inventory",
                        "tables": [
                            {
                                "title": "Global State Inventory",
                                "columns": ["Variable", "Used In Modules", "Owning Service", "Migration Blocker"],
                                "rows": [
                                    {
                                        "variable": row.get("name"),
                                        "used_in_modules": row.get("used_in_modules"),
                                        "owning_service": row.get("owning_service"),
                                        "migration_blocker": row.get("migration_blocker"),
                                    }
                                    for row in global_state_rows
                                ] or [
                                    {
                                        "variable": _placeholder("Populate from symbol_index.globals - no global variable inventory was available."),
                                        "used_in_modules": "Source: symbol_index.globals",
                                        "owning_service": "TBD",
                                        "migration_blocker": "TBD",
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            {
                "title": "6. Technical Debt Catalogue",
                "subsections": [
                    {
                        "title": "6.1 Debt Summary",
                        "paragraphs": [
                            f"Technical debt is derived from coupling analysis, risk register evidence, and detector findings, with {len(risk_rows)} explicit detector signal(s) contributing to migration concern scoring.",
                        ],
                    },
                    {
                        "title": "6.2 Ranked Debt Items",
                        "tables": [
                            {
                                "title": "Debt Items",
                                "columns": ["Item", "Severity", "Migration Impact", "Affected Phase", "Evidence"],
                                "rows": _legacy_technical_debt(architect_package, architect_handoff),
                            }
                        ],
                    },
                ],
            },
            {
                "title": "7. Known Unknowns",
                "paragraphs": [
                    "Known Unknowns are retained explicitly to prevent false confidence in the baseline. These items require resolution or formal acceptance before client baseline sign-off.",
                ],
                "tables": [
                    {
                        "title": "Known Unknowns",
                        "columns": ["Item", "Detail", "Blocks Phase", "Resolution Path"],
                        "rows": known_unknowns,
                    }
                ],
            },
            {
                "title": "8. Operational Characteristics",
                "subsections": [
                    {
                        "title": "8.1 Execution Model",
                        "paragraphs": [
                            "Execution remains form-driven and stateful, with modernization risk concentrated in write-heavy transaction and reporting workflows.",
                            f"Golden-flow evidence currently covers {_list_sentence([row.get('flow', '') for row in golden_flows[:4]], fallback='legacy user flows')} as representative runtime behaviors.",
                        ],
                    },
                    {
                        "title": "8.2 Runtime and Error Signals",
                        "bullets": [
                            _list_sentence([f"{row.get('signal')} ({row.get('severity')})" for row in risk_rows[:4]], fallback="No detector signals were extracted from current evidence."),
                            "Error handling and runtime behaviors are only partially visible through static analysis; validate production scheduler, dependency registration, and throughput baselines before final baseline sign-off.",
                        ],
                    },
                ],
            },
            {
                "title": "Appendix B. File to Module Mapping",
                "tables": [
                    {
                        "title": "File to Module Mapping",
                        "columns": ["File Path", "Module Name", "LOC"],
                        "rows": file_module_rows or [
                            {
                                "file_path": _placeholder("Populate from legacy_code_inventory.source_loc_by_file."),
                                "module_name": "Source: legacy_code_inventory.source_loc_by_file",
                                "loc": "TBD",
                            }
                        ],
                    }
                ],
            },
        ],
        "appendix_hashes": artifact_hashes,
    }


def _target_hld_payload(
    state: dict[str, Any],
    parsed: dict[str, Any],
    architect_package: dict[str, Any],
    architect_handoff: dict[str, Any],
    services: list[dict[str, Any]],
    artifact_hashes: dict[str, str],
    codebase_id: str,
) -> dict[str, Any]:
    artifacts = _as_dict(architect_package.get("artifacts"))
    traceability = _as_dict(artifacts.get("traceability_matrix"))
    migration_plan = _as_dict(artifacts.get("strangler_migration_plan"))
    adrs = _as_list(artifacts.get("architecture_decision_records"))
    delta_rows = _delta_map_rows(architect_package)
    principles = _build_principle_rows([row for row in adrs if isinstance(row, dict)])
    principle_subsections = [
        {
            "title": f"2.{idx} {_clean(row.get('principle')) or f'Architectural Principle {idx}'}",
            "paragraphs": [
                _clean(row.get("decision")) or f"ADR-backed principle {idx}.",
                _clean(row.get("rationale")) or "Human architect rationale required.",
            ],
            "bullets": [f"ADR reference: {_clean(row.get('adr_refs')) or 'ADR-TBD'}"],
        }
        for idx, row in enumerate(principles, start=1)
    ]
    security_rows = [value for value in _as_list(_as_dict(architect_handoff.get("nfr_constraints")).get("security")) if _clean(value)]
    nfr_rows = _target_nfr_rows(architect_handoff)
    capability_rows = _business_capability_rows(state)
    target_purpose = _application_purpose_paragraph(state, capability_rows, modernized=True)
    infra = _as_dict(_as_dict(architect_handoff.get("system_context")).get("infrastructure"))
    service_inventory = _service_inventory(architect_package, services)
    service_description_rows = _service_description_rows(architect_package, services, state)
    target_data_rows = _target_data_rows(architect_package)
    global_state_rows = _global_state_resolution_rows(state)
    migration_rows = _migration_constraint_rows(architect_package, state)
    technology_rows = _target_technology_rows(services, architect_handoff, state)
    deployment_rows = _deployment_component_rows(architect_handoff, services)
    ui_rows = _ui_modernization_rows(state, architect_package)
    ocx_retirement_rows = _ocx_retirement_rows(state)
    security_control_rows = _security_control_rows(architect_handoff)
    legacy_security_gap_rows = _legacy_security_gap_rows(state)
    formal_risk_rows = _formal_risk_register_rows(state, architect_package, architect_handoff)
    glossary_rows = _domain_glossary_rows(state, architect_package)
    c4_actor_rows = _c4_actor_rows(state, codebase_id)
    c4_container_rows = _c4_container_rows(architect_package, architect_handoff, services, state)
    c4_primary = _highest_risk_service_row(architect_package, services)
    c4_primary_service = _clean(c4_primary.get("service")) or "TransactionService"
    c4_component_rows = _c4_component_rows(architect_package, architect_handoff, c4_primary_service)
    c4_other_service_rows = _c4_other_service_rows(services, c4_primary_service, architect_package)
    return {
        "document_type": "target",
        "title": "Target High Level Design",
        "cover_subtitle_lines": [
            _clean(_as_dict(state.get("analyst_output")).get("project_name")) or codebase_id.upper(),
            f"Legacy to {_clean(_as_dict(architect_package.get('package_meta')).get('pattern')) or 'Modernized Service'} Architecture",
        ],
        "codebase_id": codebase_id,
        "version": "0.1",
        "status": "DRAFT",
        "classification": "CONFIDENTIAL",
        "brand_color": "#0D3B2E",
        "accent_color": "#E8511A",
        "critical_color": "#C0392B",
        "docx_path": f"outputs/Target-HLD-{codebase_id}-v0.1.docx",
        "metadata_rows": [
            ("Document Title", "Target High Level Design"),
            ("Codebase ID", codebase_id),
            ("Version", "0.1"),
            ("Status", "DRAFT"),
            ("Classification", "CONFIDENTIAL"),
        ],
        "cover_warnings": [
            "All API contracts are DRAFT and require human architect review before client baseline.",
            "Any placeholder marked with a source instruction requires client or architect confirmation before distribution.",
        ],
        "diagram_mermaid": _clean(parsed.get("target_system_diagram_mermaid")),
        "diagram_spec": _target_diagram_spec(services, architect_package),
        "diagram_title": "Target Architecture Diagram",
        "sections": [
            {
                "title": "1. Executive Summary",
                "paragraphs": [
                    f"The target architecture decomposes the estate into {len(services)} service boundary(ies) across {len(_as_list(migration_plan.get('phases')))} migration phase(s).",
                ],
                "subsections": [
                    {
                        "title": "1.1 Target Architecture Intent",
                        "paragraphs": [
                            target_purpose,
                            _service_architecture_summary(services, architect_package),
                            f"The design is governed by {len(adrs)} architecture decision record(s) and a {len(delta_rows)}-row legacy-to-target delta map.",
                        ],
                    },
                    {
                        "title": "1.2 Key Architectural Improvements",
                        "bullets": [
                            f"Service decomposition introduces {len(service_inventory)} service inventory row(s) in place of the current legacy module mesh.",
                            f"API topology currently defines {len(_api_topology_rows(architect_handoff))} draft operation(s) for human review.",
                            f"Data architecture assigns {len(target_data_rows)} owned entity row(s) across the target service set.",
                        ],
                    },
                ],
            },
            {
                "title": "2. Architectural Principles",
                "paragraphs": [
                    "Architectural principles are summarized here in prose for stakeholder review, but every principle must trace back to an ADR in the structured architect package.",
                    "Principle wording is intentionally differentiated across sections so this document reads like an architecture baseline, not a repeated ADR restatement.",
                ],
                "tables": [
                    {
                        "title": "Architectural Principles",
                        "columns": ["Principle", "Decision", "Rationale", "ADR Refs"],
                        "rows": principles or [
                            {
                                "principle": _placeholder("Populate from architecture_decision_records - no ADR payload was available."),
                                "decision": "Source: architecture_decision_records",
                                "rationale": "TBD",
                                "adr_refs": "TBD",
                            }
                        ],
                    }
                ],
                "subsections": principle_subsections,
            },
            {
                "title": "3. Service Architecture",
                "subsections": [
                    {
                        "title": "3.1 Service Decomposition Overview",
                        "paragraphs": [
                            _service_architecture_summary(services, architect_package),
                            "Each service description in this section states the replacement scope derived from the traceability matrix rather than introducing informal renamed boundaries.",
                        ],
                    },
                    {
                        "title": "3.2 Target Architecture Diagram",
                        "figure": True,
                    },
                    {
                        "title": "3.3 Service Inventory",
                        "tables": [
                            {
                                "title": "Service Inventory",
                                "columns": ["Service", "Responsibility", "Replaces", "Database", "API Type"],
                                "rows": service_inventory,
                            }
                        ],
                    },
                    {
                        "title": "3.4 Service Descriptions",
                        "tables": [
                            {
                                "title": "Service Descriptions",
                                "columns": ["Service", "Description", "ADR Ref"],
                                "rows": service_description_rows,
                            }
                        ],
                    },
                    {
                        "title": "3.5 Target Technology Stack",
                        "tables": [
                            {
                                "title": "Target Technology Stack",
                                "columns": ["Domain", "Target Stack", "Notes"],
                                "rows": technology_rows,
                            }
                        ],
                    },
                ],
            },
            {
                "title": "4. API Topology",
                "subsections": [
                    {
                        "title": "4.1 Communication Pattern",
                        "paragraphs": [
                            f"The target API topology currently contains {len(_api_topology_rows(architect_handoff))} DRAFT operation(s) generated from the interface contract inventory.",
                            "All operations remain draft integration surfaces until they are reviewed against the source-function trace and approved for client baseline.",
                        ],
                    },
                    {
                        "title": "4.2 API Contract Summary",
                        "tables": [
                            {
                                "title": "API Contract Summary",
                                "columns": ["Service", "Method", "Path", "Source Trace", "Status"],
                                "rows": _api_topology_rows(architect_handoff),
                            },
                            {
                                "title": "Contract Shape Summary",
                                "columns": ["Service", "Operation", "Request Shape", "Response Shape"],
                                "rows": _api_contract_quality_rows(architect_handoff),
                            },
                        ],
                    },
                ],
            },
            {
                "title": "5. Data Architecture",
                "subsections": [
                    {
                        "title": "5.1 Entity Ownership Model",
                        "paragraphs": [
                            f"Target data ownership currently assigns {len(target_data_rows)} entity row(s) across the service landscape with no permitted dual ownership.",
                        ],
                        "tables": [
                            {
                                "title": "Entity Ownership",
                                "columns": ["Entity", "Owning Service", "Read Services", "Migration Plan"],
                                "rows": target_data_rows,
                            }
                        ],
                    },
                    {
                        "title": "5.2 Global State Resolution",
                        "tables": [
                            {
                                "title": "Global State Resolution",
                                "columns": ["Variable", "Legacy Usage", "Target Strategy", "Blocker"],
                                "rows": global_state_rows or [
                                    {
                                        "variable": _placeholder("Populate from symbol_index.globals - no global state inventory was available."),
                                        "legacy_usage": "Source: symbol_index.globals",
                                        "target_strategy": "TBD",
                                        "blocker": "TBD",
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            {
                "title": "6. C4 Architecture Model",
                "paragraphs": [
                    "The C4 model provides three levels of architectural view: System Context (who uses what), Container (what runs where), and Component (how the highest-risk service is structured internally).",
                    "All diagrams in this section are generated from structured artefacts and require visual review before client distribution.",
                ],
                "subsections": [
                    {
                        "title": "6.1 Level 1 - System Context",
                        "paragraphs": [
                            "The System Context view shows the target system in relation to its users and external dependencies. It is the entry-point architecture view for non-technical stakeholders and review boards.",
                        ],
                        "figure": True,
                        "diagram_title": "System Context Diagram",
                        "diagram_spec": _c4_context_diagram_spec(c4_actor_rows, codebase_id),
                        "tables": [
                            {
                                "title": "Context Actors and Systems",
                                "columns": ["Actor / System", "Type", "Description", "Interaction"],
                                "rows": c4_actor_rows,
                            }
                        ],
                    },
                    {
                        "title": "6.2 Level 2 - Container Diagram",
                        "paragraphs": [
                            "The Container view shows the major deployable units that make up the target system, their technology choices, and how they communicate.",
                            "Direct database access between services is prohibited. Each service owns its database exclusively during and after migration.",
                        ],
                        "figure": True,
                        "diagram_title": "Container Diagram",
                        "diagram_spec": _c4_container_diagram_spec(c4_container_rows),
                        "tables": [
                            {
                                "title": "Container Inventory",
                                "columns": ["Container", "Technology", "Responsibility", "Depends On", "Phase"],
                                "rows": c4_container_rows,
                            }
                        ],
                        "bullets": [
                            "API Gateway is required once multiple service boundaries are in scope.",
                            "Message Bus is introduced when transaction events require asynchronous publication.",
                            "Redis remains a service-level cache/session optimisation, not a shared source of record.",
                            "Database-per-service is a hard constraint - no shared database connections between service containers.",
                        ],
                    },
                    {
                        "title": f"6.3 Level 3 - Component Diagram ({c4_primary_service})",
                        "paragraphs": [
                            f"The Level 3 component view is generated for {c4_primary_service}, the highest-risk service currently evidenced by the structured risk register.",
                            f"Current risk evidence: tier={_clean(c4_primary.get('risk_tier')) or 'TBD'}, composite_risk_score={_clean(c4_primary.get('composite_risk_score')) or 'TBD'}, estimation_modifier={_clean(c4_primary.get('estimation_modifier')) or 'TBD'}.",
                        ],
                        "figure": True,
                        "diagram_title": f"{c4_primary_service} Component Diagram",
                        "diagram_spec": _c4_component_diagram_spec(c4_primary_service, c4_component_rows),
                        "tables": [
                            {
                                "title": "Component Inventory",
                                "columns": ["Component", "Type", "Responsibility", "Source Trace", "Risk"],
                                "rows": c4_component_rows,
                            }
                        ],
                        "bullets": [
                            "Every Level 3 component must have a source trace. 'New - no legacy equivalent' is acceptable; empty source trace is not.",
                            "Any Critical-risk component must be explicitly called out before the implementation sprint begins.",
                        ],
                    },
                    {
                        "title": "6.4 Component Diagrams - Other Services",
                        "paragraphs": [
                            "Services other than the selected highest-risk component require human architect completion before the implementation sprint for that service.",
                        ],
                        "tables": [
                            {
                                "title": "Level 3 Completion Register",
                                "columns": ["Service", "Risk Tier", "Required Before", "Completion Owner"],
                                "rows": c4_other_service_rows or [
                                    {
                                        "service": _placeholder("Populate service-level component review ownership."),
                                        "risk_tier": "Source: component_risk_register",
                                        "required_before": "TBD",
                                        "completion_owner": "Human architect",
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            {
                "title": "7. Security Architecture",
                "subsections": [
                    {
                        "title": "7.1 Security Controls",
                        "tables": [
                            {
                                "title": "Security Controls",
                                "columns": ["Control", "Target State", "Status"],
                                "rows": security_control_rows,
                            }
                        ],
                    },
                    {
                        "title": "7.2 Legacy Security Gap Analysis",
                        "tables": [
                            {
                                "title": "Legacy Security Gaps",
                                "columns": ["Gap", "Target Response"],
                                "rows": legacy_security_gap_rows,
                            }
                        ],
                    }
                ],
            },
            {
                "title": "8. Deployment Architecture",
                "subsections": [
                    {
                        "title": "8.1 Runtime Topology",
                        "bullets": [
                            f"Runtime topology: {_clean(infra.get('container_orchestration')) or _placeholder('Populate from target_stack_constraints - confirm runtime orchestration model.')}",
                            f"CI/CD: {_clean(infra.get('ci_cd')) or _placeholder('Populate from target_stack_constraints - confirm delivery pipeline.')}",
                            "Migration-period dual-run topology must preserve legacy coexistence until parity sign-off is complete.",
                        ],
                    },
                    {
                        "title": "8.2 Deployment Components",
                        "tables": [
                            {
                                "title": "Deployment Components",
                                "columns": ["Component", "Role", "Notes"],
                                "rows": deployment_rows,
                            }
                        ],
                    }
                ],
            },
            {
                "title": "9A. UI Modernisation",
                "subsections": [
                    {
                        "title": "9A.1 Form to Page Mapping",
                        "tables": [
                            {
                                "title": "UI Modernisation Mapping",
                                "columns": ["Legacy Form", "Target Page", "Target Service", "Technology Notes", "OCX Dependencies", "Migration Strategy"],
                                "rows": ui_rows,
                            }
                        ],
                    },
                    {
                        "title": "9A.2 OCX Retirement Plan",
                        "tables": [
                            {
                                "title": "OCX Component Retirement",
                                "columns": ["Legacy Component", "Target Replacement", "Notes", "Effort"],
                                "rows": ocx_retirement_rows or [
                                    {
                                        "legacy_component": _placeholder("Populate from dependency inventory - no OCX evidence was available."),
                                        "target_replacement": "TBD",
                                        "notes": "Source: dependency_inventory",
                                        "effort": "TBD",
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            {
                "title": "10. Non-Functional Requirements",
                "subsections": [
                    {
                        "title": "10.1 NFR Targets",
                        "tables": [
                            {
                                "title": "NFR Targets",
                                "columns": ["Category", "Target / Notes"],
                                "rows": nfr_rows,
                            }
                        ],
                    }
                ],
            },
            {
                "title": "11. Delta Map",
                "paragraphs": [
                    "The Delta Map is the human-readable traceability view. Every legacy module row below must align to the structured traceability matrix and reference an ADR-backed target service.",
                ],
                "tables": [
                    {
                        "title": "Legacy to Target Mapping",
                        "columns": ["Legacy Component", "Target Service", "Strategy", "Target Component", "ADR Ref"],
                        "rows": delta_rows,
                    }
                ],
            },
            {
                "title": "12. Migration Constraints",
                "subsections": [
                    {
                        "title": "12.1 Hard Constraints",
                        "bullets": [
                            f"Critical path: {', '.join(str(value).strip() for value in _as_list(migration_plan.get('critical_path')) if str(value).strip()) or _placeholder('Populate from strangler_migration_plan.critical_path.')}",
                            "All global state blockers in Section 5 must be resolved before target-state cutover for the affected service.",
                            "No contract in Section 4 is final without human architect review and client sign-off.",
                        ],
                    },
                    {
                        "title": "12.2 Constraint Register",
                        "tables": [
                            {
                                "title": "Migration Constraints",
                                "columns": ["Constraint", "Detail", "Source"],
                                "rows": migration_rows,
                            }
                        ],
                    },
                ],
            },
            {
                "title": "13. Formal Risk Register",
                "tables": [
                    {
                        "title": "Risk Register",
                        "columns": ["Risk", "Likelihood", "Impact", "Rating", "Mitigation"],
                        "rows": formal_risk_rows,
                    }
                ],
            },
            {
                "title": "Appendix C. Domain Glossary",
                "tables": [
                    {
                        "title": "Domain Glossary",
                        "columns": ["Term", "Definition"],
                        "rows": glossary_rows,
                    }
                ],
            },
        ],
        "appendix_hashes": artifact_hashes,
    }


def _count_placeholders(payload: dict[str, Any]) -> int:
    def _count_block(block: dict[str, Any]) -> int:
        total = 0
        for key in ("paragraphs", "bullets"):
            for value in _as_list(block.get(key)):
                if _clean(value).startswith("["):
                    total += 1
        for table in _as_list(block.get("tables")):
            if not isinstance(table, dict):
                continue
            for row in _as_list(table.get("rows")):
                if isinstance(row, dict):
                    for value in row.values():
                        if _clean(value).startswith("["):
                            total += 1
        for subsection in _as_list(block.get("subsections")):
            if isinstance(subsection, dict):
                total += _count_block(subsection)
        return total

    count = sum(1 for row in _as_list(payload.get("cover_warnings")) if _clean(row).startswith("["))
    for section in _as_list(payload.get("sections")):
        if isinstance(section, dict):
            count += _count_block(section)
    return count


def build_hld_documents(
    state: dict[str, Any],
    parsed: dict[str, Any],
    architect_package: dict[str, Any],
    architect_handoff: dict[str, Any],
    services: list[dict[str, Any]],
) -> dict[str, Any]:
    artifact_hashes = _artifact_hashes(architect_package)
    codebase_id = _codebase_id(state, parsed)
    allowed, reasons = _hld_generation_gate(architect_package, services)
    if not allowed:
        return {
            "generation_status": "blocked",
            "gate_failures": reasons,
            "legacy_hld": {},
            "target_hld": {},
        }
    legacy_payload = _legacy_hld_payload(state, parsed, architect_package, architect_handoff, artifact_hashes, codebase_id)
    target_payload = _target_hld_payload(state, parsed, architect_package, architect_handoff, services, artifact_hashes, codebase_id)
    known_unknown_section = next(
        (
            section
            for section in _as_list(legacy_payload.get("sections"))
            if isinstance(section, dict) and _clean(section.get("title")) == "7. Known Unknowns"
        ),
        {},
    )
    known_unknown_tables = _as_list(_as_dict(known_unknown_section).get("tables"))
    known_unknown_rows = _as_list(_as_dict(known_unknown_tables[0] if known_unknown_tables else {}).get("rows"))
    return {
        "generation_status": "generated",
        "gate_failures": [],
        "legacy_hld": {
            "docx_path": legacy_payload.get("docx_path"),
            "section_count": len(_as_list(legacy_payload.get("sections"))),
            "placeholder_count": _count_placeholders(legacy_payload),
            "known_unknown_count": len(known_unknown_rows),
            "source_artefact_hashes": artifact_hashes,
            "render_payload": legacy_payload,
        },
        "target_hld": {
            "docx_path": target_payload.get("docx_path"),
            "section_count": len(_as_list(target_payload.get("sections"))),
            "placeholder_count": _count_placeholders(target_payload),
            "adr_references": len(_as_list(_as_dict(architect_package.get("artifacts")).get("architecture_decision_records"))),
            "delta_map_row_count": len(_delta_map_rows(architect_package)),
            "source_artefact_hashes": artifact_hashes,
            "render_payload": target_payload,
        },
    }
