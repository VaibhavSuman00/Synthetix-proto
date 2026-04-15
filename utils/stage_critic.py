from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

STAGE_CRITIC_RUBRICS: dict[int, dict[str, Any]] = {
    1: {
        "rubric_id": "critic-analyst-v1",
        "rubric_version": "1.0",
        "name": "Analyst Artifact Critic",
        "artifact_type": "BRD",
        "dimensions": ["artifact_completeness", "evidence_grounding", "quality_alignment"],
        "focus": [
            "Acceptance criteria coverage",
            "Open questions and ambiguities",
            "Evidence grounding and traceability",
        ],
    },
    2: {
        "rubric_id": "critic-planning-v1",
        "rubric_version": "1.0",
        "name": "Planning Artifact Critic",
        "artifact_type": "SprintPlan",
        "dimensions": ["artifact_completeness", "evidence_grounding", "quality_alignment"],
        "focus": [
            "Epic and story completeness",
            "Sprint sequencing and HITL gate readiness",
            "Architect handoff fitness for the selected sprint",
        ],
    },
    3: {
        "rubric_id": "critic-architect-v1",
        "rubric_version": "1.0",
        "name": "Architect Artifact Critic",
        "artifact_type": "PRD",
        "dimensions": ["artifact_completeness", "evidence_grounding", "quality_alignment"],
        "focus": [
            "Architecture handoff completeness",
            "Service and boundary clarity",
            "Decision rationale and downstream readiness",
        ],
    },
    4: {
        "rubric_id": "critic-ui-scaffold-v1",
        "rubric_version": "1.0",
        "name": "UI Scaffold Artifact Critic",
        "artifact_type": "UiScaffold",
        "dimensions": ["artifact_completeness", "evidence_grounding", "quality_alignment"],
        "focus": [
            "Screen scaffold coverage",
            "Contract-conformance readiness",
            "Behavioral fidelity without visual leakage",
        ],
    },
    5: {
        "rubric_id": "critic-developer-v1",
        "rubric_version": "1.0",
        "name": "Developer Artifact Critic",
        "artifact_type": "CodeOutput",
        "dimensions": ["artifact_completeness", "evidence_grounding", "quality_alignment"],
        "focus": [
            "Implementation slice presence",
            "Build/test readiness signals",
            "Concrete corrective instructions for rerun",
        ],
    },
    8: {
        "rubric_id": "critic-tester-v1",
        "rubric_version": "1.0",
        "name": "Tester Artifact Critic",
        "artifact_type": "PipelineLog",
        "dimensions": ["artifact_completeness", "evidence_grounding", "quality_alignment"],
        "focus": [
            "Executable test evidence",
            "Failure clarity and remediation guidance",
            "Coverage of high-risk scenarios",
        ],
    },
    9: {
        "rubric_id": "critic-validator-v1",
        "rubric_version": "1.0",
        "name": "Validation Artifact Critic",
        "artifact_type": "ConsistencyCheck",
        "dimensions": ["artifact_completeness", "evidence_grounding", "quality_alignment"],
        "focus": [
            "Acceptance criteria closure",
            "Requirements-to-validation mapping",
            "Residual gap clarity",
        ],
    },
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _status_score(status: str) -> int:
    return {"PASS": 92, "WARN": 68, "FAIL": 35, "ERROR": 25}.get(_clean(status).upper(), 55)


def _confidence_band(value: float) -> str:
    if value >= 0.8:
        return "HIGH"
    if value >= 0.55:
        return "MODERATE"
    return "LOW"


def _acceptance_criteria_count(row: Any) -> int:
    if not isinstance(row, dict):
        return 0
    criteria = row.get("acceptance_criteria", [])
    if isinstance(criteria, list):
        return len([item for item in criteria if _clean(item)])
    return 0


def stage_artifact_type(stage: int) -> str:
    rubric = STAGE_CRITIC_RUBRICS.get(int(stage or 0), {})
    return _clean(rubric.get("artifact_type")) or "PipelineLog"


def stage_critic_enabled(stage: int) -> bool:
    return int(stage or 0) in STAGE_CRITIC_RUBRICS


def stage_critic_rubric(stage: int) -> dict[str, Any]:
    rubric = STAGE_CRITIC_RUBRICS.get(int(stage or 0), {})
    return dict(rubric) if isinstance(rubric, dict) else {}


def build_stage_critique_package(
    *,
    run_id: str,
    stage: int,
    agent_name: str,
    output: dict[str, Any],
    summary: str,
    logs: list[Any],
    evidence: list[dict[str, Any]],
    prior_critiques: list[dict[str, Any]] | None = None,
    requested_mode: str = "HITL",
    critique_id: str = "",
    created_at: str | None = None,
) -> dict[str, Any]:
    created = created_at or _utc_now()
    safe_output = _as_dict(output)
    safe_logs = [str(item).strip() for item in _as_list(logs) if str(item).strip()]
    safe_evidence = [row for row in _as_list(evidence) if isinstance(row, dict)]
    previous = [row for row in _as_list(prior_critiques) if isinstance(row, dict)]
    artifact_type = stage_artifact_type(stage)
    rubric = stage_critic_rubric(stage)
    output_keys = sorted([str(key) for key in safe_output.keys()])[:20]
    artifact_id = f"run:{_clean(run_id)}:stage:{int(stage)}"

    validators: list[dict[str, Any]] = []
    evidence_refs: list[dict[str, Any]] = []
    for idx, row in enumerate(safe_evidence[:12], start=1):
        ref_id = _clean(row.get("id")) or f"evidence_{idx:02d}"
        evidence_refs.append(
            {
                "evidenceRefId": ref_id,
                "source": _clean(row.get("kind")) or "other",
                "location": _clean(row.get("ref")) or f"stage:{stage}",
                "summary": _clean(row.get("label")) or _clean(row.get("ref")) or "evidence",
                "snippet": "",
            }
        )

    def add_validator(
        validator_id: str,
        status: str,
        summary_text: str,
        *,
        hard_fail: bool = False,
        evidence_ids: list[str] | None = None,
    ) -> None:
        validators.append(
            {
                "validatorId": validator_id,
                "status": _clean(status).upper() or "WARN",
                "hardFail": bool(hard_fail),
                "summary": summary_text,
                "evidenceRefIds": [item for item in (evidence_ids or []) if _clean(item)],
            }
        )

    output_present = bool(safe_output)
    add_validator(
        "artifact_presence",
        "PASS" if output_present else "FAIL",
        "Stage emitted a structured artifact." if output_present else "Stage output is empty or missing.",
        hard_fail=not output_present,
        evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:2]],
    )

    summary_present = bool(_clean(summary))
    add_validator(
        "summary_presence",
        "PASS" if summary_present else "WARN",
        "Stage summary is present." if summary_present else "Stage summary is missing; review will rely on raw keys and logs.",
        evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:1]],
    )

    quality_gates = [row for row in _as_list(safe_output.get("quality_gates")) if isinstance(row, dict)]
    gate_fail = [row for row in quality_gates if _clean(row.get("status")).upper() == "FAIL"]
    gate_warn = [row for row in quality_gates if _clean(row.get("status")).upper() == "WARN"]
    add_validator(
        "quality_gate_alignment",
        "FAIL" if gate_fail else ("WARN" if gate_warn else "PASS"),
        (
            f"{len(gate_fail)} quality gate(s) failed."
            if gate_fail
            else (f"{len(gate_warn)} quality gate(s) warned." if gate_warn else "No blocking quality gates reported.")
        ),
        hard_fail=bool(gate_fail),
        evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:3]],
    )

    evidence_status = "PASS" if len(evidence_refs) >= 3 else ("WARN" if evidence_refs else "FAIL")
    add_validator(
        "evidence_grounding",
        evidence_status,
        (
            f"Review is grounded in {len(evidence_refs)} evidence reference(s)."
            if evidence_refs
            else "No evidence references were available for this stage."
        ),
        hard_fail=not bool(evidence_refs),
        evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:4]],
    )

    open_questions = [row for row in _as_list(safe_output.get("open_questions")) if _clean(row)]
    followups = [row for row in _as_list(safe_output.get("follow_up_questions")) if _clean(row)]
    unresolved_count = len(open_questions) + len(followups)
    add_validator(
        "open_issue_pressure",
        "WARN" if unresolved_count else "PASS",
        (
            f"{unresolved_count} unresolved question(s) remain in the stage artifact."
            if unresolved_count
            else "No unresolved questions were detected in the stage artifact."
        ),
        evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:2]],
    )

    stage_specific_status = "PASS"
    stage_specific_summary = "Stage-specific completeness signals look reasonable."
    if stage == 1:
        requirements_pack = _as_dict(safe_output.get("requirements_pack"))
        acceptance = _as_list(requirements_pack.get("acceptance_criteria"))
        stage_specific_status = "PASS" if acceptance else ("WARN" if output_present else "FAIL")
        stage_specific_summary = (
            f"Requirements pack contains {len(acceptance)} acceptance criterion row(s)."
            if acceptance
            else "Requirements pack is missing acceptance criteria detail."
        )
        functional_requirements = [row for row in _as_list(safe_output.get("functional_requirements")) if isinstance(row, dict)]
        non_functional_requirements = [row for row in _as_list(safe_output.get("non_functional_requirements")) if isinstance(row, dict)]
        missing_acceptance = [
            _clean(row.get("id")) or _clean(row.get("title")) or "requirement"
            for row in [*functional_requirements, *non_functional_requirements]
            if _acceptance_criteria_count(row) < 3
        ]
        add_validator(
            "analyst_requirement_floor",
            "FAIL"
            if len(functional_requirements) < 8 or len(non_functional_requirements) < 5
            else "PASS",
            (
                f"Stage artifact has only {len(functional_requirements)} functional requirement(s) and {len(non_functional_requirements)} non-functional requirement(s); minimums are 8 and 5."
                if len(functional_requirements) < 8 or len(non_functional_requirements) < 5
                else f"Requirement inventory meets minimum coverage with {len(functional_requirements)} functional and {len(non_functional_requirements)} non-functional requirement(s)."
            ),
            hard_fail=len(functional_requirements) < 8 or len(non_functional_requirements) < 5,
            evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:3]],
        )
        add_validator(
            "analyst_acceptance_coverage",
            "FAIL" if missing_acceptance else "PASS",
            (
                f"{len(missing_acceptance)} requirement(s) have fewer than 3 acceptance criteria: {', '.join(missing_acceptance[:5])}."
                if missing_acceptance
                else "Every requirement includes at least 3 acceptance criteria."
            ),
            hard_fail=bool(missing_acceptance),
            evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:3]],
        )
    elif stage == 2:
        services = _as_list(_as_dict(safe_output.get("architect_package")).get("microservices"))
        handoff = _as_dict(safe_output.get("architect_handoff_package"))
        stage_specific_status = "PASS" if services or handoff else ("WARN" if output_present else "FAIL")
        stage_specific_summary = (
            f"Architecture artifact includes {len(services)} service candidate(s)."
            if services
            else ("Architect handoff exists for downstream delivery." if handoff else "Architecture artifact lacks service or handoff detail.")
        )
    elif stage == 3:
        implementations = _as_list(safe_output.get("implementations"))
        stage_specific_status = "PASS" if implementations else ("WARN" if output_present else "FAIL")
        stage_specific_summary = (
            f"Developer artifact contains {len(implementations)} implementation slice(s)."
            if implementations
            else "Developer artifact is present but no implementation slices were emitted."
        )
    elif stage == 6:
        test_files = _as_list(safe_output.get("test_files"))
        scenarios = _as_list(safe_output.get("test_scenarios"))
        stage_specific_status = "PASS" if test_files or scenarios else ("WARN" if output_present else "FAIL")
        stage_specific_summary = (
            f"Tester artifact includes {len(test_files) or len(scenarios)} test asset(s)."
            if (test_files or scenarios)
            else "Tester artifact lacks explicit test files or scenarios."
        )
    add_validator(
        "stage_specific_completeness",
        stage_specific_status,
        stage_specific_summary,
        evidence_ids=[row["evidenceRefId"] for row in evidence_refs[:3]],
    )

    dimensions: list[dict[str, Any]] = []
    dimension_rows = [
        ("artifact_completeness", ["artifact_presence", "stage_specific_completeness"]),
        ("evidence_grounding", ["evidence_grounding", "summary_presence"]),
        ("quality_alignment", ["quality_gate_alignment", "open_issue_pressure"]),
    ]
    if stage == 1:
        dimension_rows[0] = (
            "artifact_completeness",
            ["artifact_presence", "stage_specific_completeness", "analyst_requirement_floor", "analyst_acceptance_coverage"],
        )
    validator_by_id = {row["validatorId"]: row for row in validators}
    for name, ids in dimension_rows:
        rows = [validator_by_id[item] for item in ids if item in validator_by_id]
        score = int(round(sum(_status_score(row.get("status")) for row in rows) / len(rows))) if rows else 55
        commentary = "; ".join([_clean(row.get("summary")) for row in rows if _clean(row.get("summary"))])[:240]
        dimensions.append(
            {
                "name": name,
                "score": score,
                "weight": round(1 / max(1, len(dimension_rows)), 2),
                "commentary": commentary,
            }
        )

    overall = int(round(sum(row["score"] * float(row["weight"]) for row in dimensions)))
    if dimensions and sum(float(row["weight"]) for row in dimensions) != 1:
        overall = int(round(sum(row["score"] for row in dimensions) / len(dimensions)))

    gaps: list[dict[str, Any]] = []
    correction_instructions: list[str] = []
    for row in validators:
        status = _clean(row.get("status")).upper()
        if status == "PASS":
            continue
        gap_id = f"gap:{_clean(row.get('validatorId')).lower()}"
        severity = "HIGH" if bool(row.get("hardFail")) or status == "FAIL" else "MEDIUM"
        description = _clean(row.get("summary")) or f"{_clean(row.get('validatorId'))} requires review."
        gaps.append(
            {
                "gapId": gap_id,
                "severity": severity,
                "dimension": _clean(row.get("validatorId")) or "quality",
                "description": description,
                "location": f"stage:{stage}",
                "repairScope": "PATCH_SECTION" if status == "WARN" else "REQUEST_HITL",
                "evidenceRefIds": [item for item in _as_list(row.get("evidenceRefIds")) if _clean(item)],
            }
        )
        if status == "FAIL":
            correction_instructions.append(f"Resolve {description.lower()} before accepting the stage output.")
        else:
            correction_instructions.append(f"Tighten {description.lower()} and re-run the stage review.")

    verdict = "PASS" if not gaps else ("PASS_WITH_WARNINGS" if all(_clean(row.get("severity")) != "HIGH" for row in gaps) else "FAIL")
    route = "PASS" if verdict == "PASS" else "HITL_REVIEW"
    route_reason = "all_validators_passed" if verdict == "PASS" else ("high_severity_gap_detected" if verdict == "FAIL" else "warnings_require_operator_review")

    previous_gap_ids: set[str] = set()
    if previous:
        last_gaps = _as_list(_as_dict(previous[-1]).get("gaps"))
        previous_gap_ids = {_clean(row.get("gapId")) for row in last_gaps if isinstance(row, dict) and _clean(row.get("gapId"))}
    current_gap_ids = {_clean(row.get("gapId")) for row in gaps if _clean(row.get("gapId"))}
    resolved_gap_ids = sorted(previous_gap_ids - current_gap_ids)
    persistent_gap_ids = sorted(previous_gap_ids & current_gap_ids)
    new_gap_ids = sorted(current_gap_ids - previous_gap_ids)

    confidence_value = 0.55
    if evidence_refs:
        confidence_value += min(0.2, len(evidence_refs) * 0.03)
    if summary_present:
        confidence_value += 0.08
    if output_keys:
        confidence_value += min(0.12, len(output_keys) * 0.01)
    if not output_present:
        confidence_value = 0.25
    confidence_value = max(0.1, min(0.95, confidence_value))

    targets = output_keys[:6] if output_keys else [f"stage:{stage}"]
    return {
        "schemaVersion": "2.0",
        "critiqueId": _clean(critique_id) or f"crit_{int(stage)}_{created.replace(':', '').replace('-', '')}",
        "runId": _clean(run_id),
        "artifactId": artifact_id,
        "artifactType": artifact_type,
        "agent": _clean(agent_name) or f"Stage {stage}",
        "attemptNumber": len(previous) + 1,
        "verdict": verdict,
        "route": route,
        "score": {
            "overall": overall,
            "passThreshold": 80,
            "dimensions": dimensions,
        },
        "confidence": {
            "value": round(confidence_value, 2),
            "band": _confidence_band(confidence_value),
            "explanation": f"Grounded in {len(evidence_refs)} evidence ref(s), {len(output_keys)} artifact key(s), and {len(safe_logs)} log line(s).",
        },
        "validatorResults": validators,
        "gaps": gaps,
        "evidenceRefs": evidence_refs,
        "correctionInstructions": correction_instructions[:8],
        "repairStrategy": {
            "type": "REQUEST_HITL" if verdict != "PASS" else "PATCH_SECTION",
            "targets": targets,
            "preserveRegions": [],
            "reasoningSummary": (
                "Independent critic recommends operator review before rerun."
                if verdict != "PASS"
                else "No blocking gaps detected."
            ),
        },
        "diffSummary": {
            "changedRegions": targets,
            "unchangedRegions": [],
            "resolvedGapIds": resolved_gap_ids,
            "persistentGapIds": persistent_gap_ids,
            "newGapIds": new_gap_ids,
            "summary": (
                f"{len(new_gap_ids)} new gap(s), {len(persistent_gap_ids)} persistent, {len(resolved_gap_ids)} resolved compared with the prior critique."
                if previous
                else "Initial critique for this stage."
            ),
        },
        "modeContext": {
            "requestedMode": _clean(requested_mode).upper() or "HITL",
            "appliedMode": "HITL" if verdict != "PASS" else (_clean(requested_mode).upper() or "HITL"),
            "routeReasonCode": route_reason,
            "escalationReasonCode": None,
        },
        "rubric": {
            "rubricId": _clean(rubric.get("rubric_id")) or f"stage-{stage}-critic",
            "version": _clean(rubric.get("rubric_version")) or "1.0",
            "name": _clean(rubric.get("name")) or f"Stage {stage} Critic",
            "focus": [str(item).strip() for item in _as_list(rubric.get("focus")) if str(item).strip()],
        },
        "metadata": {
            "rubricId": _clean(rubric.get("rubric_id")) or f"stage-{stage}-critic",
            "rubricVersion": _clean(rubric.get("rubric_version")) or "1.0",
            "criticModel": "deterministic-stage-critic",
            "createdAt": created,
            "durationMs": 0,
        },
    }
