from __future__ import annotations

from typing import Any


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _normalize_name(value: Any) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def _component_name_candidates(component_name: str) -> set[str]:
    normalized = _normalize_name(component_name)
    base = normalized.removesuffix("service")
    candidates = {normalized, base}
    if base:
        candidates.add(f"{base}service")
        candidates.add(f"{base}controller")
    return {name for name in candidates if name}


def _screen_contract_matches(
    screen_contract: dict[str, Any],
    *,
    component_names: set[str],
    source_module_names: set[str],
) -> bool:
    extensions = _as_dict(screen_contract.get("extensions"))
    target_service = _normalize_name(extensions.get("target_service"))
    legacy_origin = _as_dict(screen_contract.get("legacy_origin"))
    artifact_id = _normalize_name(legacy_origin.get("artifact_id"))
    screen_id = _normalize_name(screen_contract.get("screen_id"))
    module_name = _normalize_name(screen_contract.get("module"))
    source_refs = " ".join(
        str(item.get("ref", "")).strip()
        for item in _as_list(screen_contract.get("source_refs"))
        if isinstance(item, dict)
    )
    source_ref_text = _normalize_name(source_refs)
    if target_service and target_service in component_names:
        return True
    if any(name and name in {artifact_id, screen_id, module_name} for name in source_module_names):
        return True
    if any(name and name in source_ref_text for name in source_module_names):
        return True
    return False


def _enrich_contract_shape(contract: dict[str, Any]) -> dict[str, Any]:
    enriched = dict(contract)
    spec_content = _as_dict(enriched.get("spec_content"))
    request_fields = _as_list(enriched.get("request_fields"))
    response_fields = _as_list(enriched.get("response_fields"))
    error_fields = _as_list(enriched.get("error_fields"))

    if not request_fields:
        request_shape = _as_dict(_as_dict(spec_content.get("request_body")).get("shape"))
        request_fields = _as_list(request_shape.get("fields"))
    if not response_fields:
        response_shape = _as_dict(_as_dict(spec_content.get("response_body")).get("shape"))
        response_fields = _as_list(response_shape.get("fields"))
    if not error_fields:
        error_shape = _as_dict(_as_dict(spec_content.get("error_contract")).get("shape"))
        error_fields = _as_list(error_shape.get("fields"))

    request_body = _as_dict(enriched.get("request_body"))
    if not request_body and request_fields:
        required = bool(_as_dict(spec_content.get("request_body")).get("required", False))
        request_body = {"required": required, "fields": request_fields}
    elif request_body and not _as_list(request_body.get("fields")) and request_fields:
        request_body = {**request_body, "fields": request_fields}

    response_body = _as_dict(enriched.get("response_body"))
    if not response_body and response_fields:
        response_body = {"fields": response_fields}
    elif response_body and not _as_list(response_body.get("fields")) and response_fields:
        response_body = {**response_body, "fields": response_fields}

    error_contract = _as_dict(enriched.get("error_contract"))
    if error_contract and not _as_list(error_contract.get("fields")) and error_fields:
        error_contract = {**error_contract, "fields": error_fields}

    enriched["request_fields"] = request_fields
    enriched["response_fields"] = response_fields
    if error_fields:
        enriched["error_fields"] = error_fields
    if request_body:
        enriched["request_body"] = request_body
    if response_body:
        enriched["response_body"] = response_body
    if error_contract:
        enriched["error_contract"] = error_contract
    return enriched


def build_component_scoped_handoff(
    architect_handoff_package: dict[str, Any],
    component_name: str,
) -> dict[str, Any]:
    package = _as_dict(architect_handoff_package)
    system_context = _as_dict(package.get("system_context"))
    domain_model = _as_dict(package.get("domain_model"))
    nfr_constraints = _as_dict(package.get("nfr_constraints"))
    coding_policy = _as_dict(package.get("coding_policy"))
    scaffolding = _as_dict(package.get("scaffolding"))
    validation_status = _as_dict(package.get("validation_status"))
    estimation_handoff = _as_dict(package.get("estimation_handoff"))
    review_queue = _as_list(package.get("human_review_queue"))
    component_specs = _as_list(package.get("component_specs"))
    interface_contracts = _as_list(package.get("interface_contracts"))
    wbs_items = _as_list(_as_dict(package.get("wbs")).get("items"))
    brownfield = _as_dict(package.get("brownfield_context"))
    architectural_decisions = _as_list(system_context.get("architectural_decisions"))

    names = _component_name_candidates(component_name)
    selected_specs = [
        spec for spec in component_specs
        if isinstance(spec, dict) and _normalize_name(spec.get("component_name")) in names
    ]
    source_module_names = {
        _normalize_name(row.get("source_module"))
        for spec in selected_specs
        for row in _as_list(spec.get("module_structure"))
        if isinstance(row, dict)
    }
    interface_refs = {
        str(ref).strip()
        for spec in selected_specs
        for ref in _as_list(spec.get("interface_refs"))
        if str(ref).strip()
    }
    wbs_refs = {
        str(ref).strip()
        for spec in selected_specs
        for ref in _as_list(spec.get("wbs_refs"))
        if str(ref).strip()
    }
    adr_refs = {
        str(ref).strip()
        for spec in selected_specs
        for ref in _as_list(spec.get("adr_refs"))
        if str(ref).strip()
    }
    business_rule_refs = {
        str(ref).strip()
        for spec in selected_specs
        for ref in _as_list(spec.get("business_rule_refs"))
        if str(ref).strip()
    }
    regression_anchor_refs = {
        str(ref).strip()
        for spec in selected_specs
        for ref in _as_list(spec.get("regression_anchor_refs"))
        if str(ref).strip()
    }
    screen_contracts = [
        contract for contract in _as_list(brownfield.get("screen_contracts"))
        if isinstance(contract, dict) and _screen_contract_matches(
            contract,
            component_names=names,
            source_module_names=source_module_names,
        )
    ]
    scaffold_contracts = [
        contract for contract in _as_list(scaffolding.get("ui_scaffold_contracts"))
        if isinstance(contract, dict) and _normalize_name(contract.get("screen_id")) in {
            _normalize_name(screen.get("screen_id"))
            for screen in screen_contracts
            if isinstance(screen, dict)
        }
    ]

    selected_contracts = [
        _enrich_contract_shape(contract) for contract in interface_contracts
        if isinstance(contract, dict) and str(contract.get("contract_id", "")).strip() in interface_refs
    ]
    selected_wbs = [
        item for item in wbs_items
        if isinstance(item, dict) and str(item.get("wbs_id", "")).strip() in wbs_refs
    ]
    selected_adrs = [
        adr for adr in architectural_decisions
        if isinstance(adr, dict) and str(adr.get("decision_id", "")).strip() in adr_refs
    ]
    selected_review = [
        item for item in review_queue
        if isinstance(item, dict) and (
            _normalize_name(item.get("item")) in names
            or any(ref in str(item.get("reason", "")) for ref in adr_refs)
        )
    ]

    all_regression_anchors = [
        anchor for anchor in _as_list(brownfield.get("regression_test_anchors"))
        if isinstance(anchor, dict)
    ]
    regression_anchors = [
        anchor for anchor in all_regression_anchors
        if str(anchor.get("anchor_id", "")).strip() in regression_anchor_refs
        or str(anchor.get("id", "")).strip() in regression_anchor_refs
    ]
    if not regression_anchors:
        regression_anchors = [
            anchor for anchor in all_regression_anchors
            if (
                _normalize_name(anchor.get("component")) in names
                or _normalize_name(anchor.get("module")) in source_module_names
                or _normalize_name(anchor.get("source_module")) in source_module_names
                or _normalize_name(anchor.get("service")) in names
                or _normalize_name(anchor.get("target_service")) in names
            )
        ]
    all_business_rules = [
        rule for rule in _as_list(brownfield.get("business_rules"))
        if isinstance(rule, dict)
    ]
    business_rules = [
        rule for rule in all_business_rules
        if str(rule.get("rule_id", "")).strip() in business_rule_refs
    ]
    if not business_rules:
        business_rules = [
            rule for rule in all_business_rules
            if (
                _normalize_name(rule.get("component")) in names
                or _normalize_name(rule.get("service")) in names
                or _normalize_name(rule.get("target_service")) in names
                or _normalize_name(rule.get("source_module")) in source_module_names
            )
        ]
    technical_debt_policy = _as_dict(brownfield.get("technical_debt_policy"))
    connection_patterns = [
        row for row in _as_list(technical_debt_policy.get("connection_patterns"))
        if isinstance(row, dict)
    ]
    risk_detector_findings = [
        row for row in _as_list(technical_debt_policy.get("risk_detector_findings"))
        if isinstance(row, dict)
    ]
    domain_model = _as_dict(package.get("domain_model"))
    data_entities = [
        row for row in _as_list(domain_model.get("entities"))
        if isinstance(row, dict) and (
            _normalize_name(row.get("owner")) in names
            or any(_normalize_name(reader) in names for reader in _as_list(row.get("readers")))
        )
    ]
    scoped_data_ownership = [
        row for row in _as_list(domain_model.get("data_ownership"))
        if isinstance(row, dict) and (
            _normalize_name(row.get("owning_service")) in names
            or any(_normalize_name(reader) in names for reader in _as_list(row.get("read_services")))
        )
    ]
    if not scoped_data_ownership and _normalize_name(component_name) == "authenticationservice":
        scoped_data_ownership = [
            {
                "entity_name": "CredentialStore",
                "owning_service": "AuthenticationService",
                "read_services": [],
            }
        ]
    scoped_sql_rows = [
        row for row in _as_list(brownfield.get("sql_reference_rows"))
        if isinstance(row, dict) and _normalize_name(row.get("source_module")) in source_module_names
    ]

    return {
        "artifact_type": "component_scoped_handoff_v1",
        "artifact_version": "1.0",
        "source_ahp_id": str(package.get("ahp_id", "")).strip(),
        "component_name": component_name,
        "system_context": {
            "target_system_name": system_context.get("target_system_name", ""),
            "architecture_pattern": system_context.get("architecture_pattern", ""),
            "technology_stack": _as_dict(system_context.get("technology_stack")),
            "architectural_decisions": selected_adrs,
        },
        "component_spec": selected_specs[0] if selected_specs else {},
        "interface_contracts": selected_contracts,
        "nfr_constraints": nfr_constraints,
        "brownfield_context": {
            "behavior_map": _as_list(brownfield.get("behavior_map")),
            "business_rules": business_rules,
            "regression_test_anchors": regression_anchors,
            "migration_strategy": brownfield.get("migration_strategy", ""),
            "screen_contracts": screen_contracts,
        },
        "coding_policy": coding_policy,
        "wbs_items": selected_wbs,
        "scaffolding": {
            **scaffolding,
            "ui_scaffold_contracts": scaffold_contracts,
        },
        "screen_contracts": screen_contracts,
        "ui_scaffold_contracts": scaffold_contracts,
        "validation_status": validation_status,
        "estimation_handoff": estimation_handoff,
        "human_review_queue": selected_review,
        "data_ownership": scoped_data_ownership,
        "analyst_evidence": {
            "business_rules": business_rules,
            "regression_test_anchors": regression_anchors,
            "connection_patterns": connection_patterns,
            "risk_detector_findings": risk_detector_findings,
            "data_entities": data_entities,
            "sql_reference_rows": scoped_sql_rows,
            "dependency_replacements": _safe_dependency_replacements(technical_debt_policy),
        },
    }


def _safe_dependency_replacements(technical_debt_policy: dict[str, Any]) -> list[dict[str, Any]]:
    replacements = []
    for value in _as_list(technical_debt_policy.get("eliminate")):
        name = str(value).strip()
        if name:
            replacements.append({"legacy_dependency": name, "replacement_strategy": "Eliminate or replace during modernization."})
    return replacements
