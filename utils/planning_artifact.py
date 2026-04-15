from __future__ import annotations

from datetime import datetime, timezone
import copy
import hashlib
import json
import re
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _slug(value: Any, default: str = "item") -> str:
    text = re.sub(r"[^a-z0-9]+", "-", _clean(value).lower()).strip("-")
    return text or default


def _story_points_for_requirement(requirement: dict[str, Any], blockers: set[str]) -> int:
    priority = _clean(requirement.get("priority")).upper()
    criteria_count = len([row for row in _as_list(requirement.get("acceptance_criteria")) if _clean(row)])
    base = 3
    if priority == "P0":
        base = 8
    elif priority == "P1":
        base = 5
    if criteria_count >= 5:
        base += 3
    elif criteria_count >= 4:
        base += 2
    if _clean(requirement.get("id")) in blockers:
        base += 2
    if base <= 3:
        return 3
    if base <= 5:
        return 5
    if base <= 8:
        return 8
    return 13


def _story_confidence(requirement: dict[str, Any], unresolved_questions: int) -> str:
    priority = _clean(requirement.get("priority")).upper()
    if unresolved_questions >= 4 and priority == "P0":
        return "MEDIUM"
    if unresolved_questions >= 7:
        return "LOW"
    return "HIGH" if priority in {"P1", "P2"} else "MEDIUM"


def _sprint_goal(bucket: list[dict[str, Any]], epic_lookup: dict[str, dict[str, Any]], sprint_index: int) -> str:
    if sprint_index == 1:
        return "Resolve blocker-driven scope and prepare architecture-ready delivery slices."
    story_titles = [
        _clean(row.get("title"))
        for row in bucket[:2]
        if isinstance(row, dict) and _clean(row.get("title"))
    ]
    epic_titles: list[str] = []
    seen_epics: set[str] = set()
    for row in bucket:
        if not isinstance(row, dict):
            continue
        epic_id = _clean(row.get("epic_id"))
        if not epic_id or epic_id in seen_epics:
            continue
        seen_epics.add(epic_id)
        title = _clean(_as_dict(epic_lookup.get(epic_id)).get("title"))
        if title:
            epic_titles.append(title)
    if story_titles:
        if len(story_titles) == 1:
            return f"Deliver {story_titles[0]}."
        return f"Deliver {story_titles[0]} and {story_titles[1]}."
    if epic_titles:
        if len(epic_titles) == 1:
            return f"Advance the {epic_titles[0]} delivery slice."
        return f"Advance the {epic_titles[0]} and {epic_titles[1]} delivery slices."
    return f"Advance the approved Sprint {sprint_index} delivery slice."


def _story_driven_sprint_goal(bucket: list[dict[str, Any]], epic_lookup: dict[str, dict[str, Any]], sprint_index: int) -> str:
    story_titles = [
        _clean(row.get("title"))
        for row in bucket[:2]
        if isinstance(row, dict) and _clean(row.get("title"))
    ]
    epic_titles: list[str] = []
    seen_epics: set[str] = set()
    for row in bucket:
        if not isinstance(row, dict):
            continue
        epic_id = _clean(row.get("epic_id"))
        if not epic_id or epic_id in seen_epics:
            continue
        seen_epics.add(epic_id)
        title = _clean(_as_dict(epic_lookup.get(epic_id)).get("title"))
        if title:
            epic_titles.append(title)
    if story_titles:
        if len(story_titles) == 1:
            return f"Deliver {story_titles[0]}."
        return f"Deliver {story_titles[0]} and {story_titles[1]}."
    if epic_titles:
        if len(epic_titles) == 1:
            return f"Advance the {epic_titles[0]} delivery slice."
        return f"Advance the {epic_titles[0]} and {epic_titles[1]} delivery slices."
    return f"Advance the approved Sprint {sprint_index} delivery slice."


def _linear_priority(priority: Any) -> int:
    value = _clean(priority).upper()
    if value == "P0":
        return 1
    if value == "P1":
        return 2
    if value == "P2":
        return 3
    return 4


def _extract_story_modules(story: dict[str, Any]) -> list[str]:
    text = " ".join(
        [
            _clean(story.get("title")),
            _clean(story.get("description")),
            " ".join(_clean(row) for row in _as_list(story.get("acceptance_criteria")) if _clean(row)),
        ]
    ).lower()
    tokens = re.findall(r"\b(?:frm[a-z0-9_]+|mdi|menu|form\d+|mdl)\b", text, flags=re.IGNORECASE)
    deduped: list[str] = []
    for token in tokens:
        norm = token.lower()
        if norm not in deduped:
            deduped.append(norm)
    return deduped


def _architect_service_catalog(architect_handoff: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    wbs = _as_dict(architect_handoff.get("wbs"))
    phase_lookup = {
        _clean(row.get("phase_id")): _clean(row.get("name"))
        for row in _as_list(wbs.get("phases"))
        if isinstance(row, dict) and _clean(row.get("phase_id"))
    }
    services: dict[str, dict[str, Any]] = {}
    module_to_service: dict[str, str] = {}
    for item in _as_list(wbs.get("items")):
        if not isinstance(item, dict):
            continue
        service = _clean(item.get("service"))
        if not service:
            continue
        phase_id = _clean(item.get("phase_id"))
        phase_name = phase_lookup.get(phase_id)
        services[service] = {
            "service": service,
            "phase_id": phase_id,
            "phase_name": phase_name,
            "epic_name": _clean(item.get("epic_name")) or f"{service} Delivery",
        }
        for module in _as_list(item.get("source_modules")):
            clean_module = _clean(module).lower()
            if clean_module:
                module_to_service[clean_module] = service
    return services, module_to_service


def _story_grouping_assignments(stories: list[dict[str, Any]], analyst_output: dict[str, Any], architect_handoff: dict[str, Any]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    services, module_to_service = _architect_service_catalog(architect_handoff)
    capability_rows = _as_list(_as_dict(_as_dict(analyst_output.get("requirements_pack")).get("capability_mapping")).get("primary_capabilities"))
    by_requirement: dict[str, str] = {}
    for row in capability_rows:
        if not isinstance(row, dict):
            continue
        title = _clean(row.get("service_domain")) or _clean(row.get("business_capability")) or _clean(row.get("name"))
        for req_id in _as_list(row.get("requirement_ids")):
            clean_req = _clean(req_id)
            if clean_req and title:
                by_requirement[clean_req] = title
    story_to_service: dict[str, str] = {}
    story_to_epic: dict[str, str] = {}
    story_to_title: dict[str, str] = {}
    for idx, story in enumerate(stories, start=1):
        story_id = _clean(story.get("story_id")) or f"STORY-{idx:03d}"
        service = _infer_story_service(story, services, module_to_service)
        source_ids = [_clean(row) for row in _as_list(story.get("source_requirement_ids")) if _clean(row)]
        if service:
            epic_id = f"EPIC-{_slug(service).upper().replace('-', '_')}"
            title = f"{service} Delivery"
        else:
            epic_id = _clean(story.get("epic_id")) or f"EPIC-{idx:03d}"
            title = ""
            for req_id in source_ids:
                if req_id in by_requirement:
                    title = by_requirement[req_id]
                    break
            if not title:
                title = _clean(story.get("title")).split("(")[0].strip() or epic_id
        story_to_service[story_id] = service
        story_to_epic[story_id] = epic_id
        story_to_title[story_id] = title
    return story_to_service, story_to_epic, story_to_title


def _infer_story_service(story: dict[str, Any], services: dict[str, dict[str, Any]], module_to_service: dict[str, str]) -> str:
    for module in _extract_story_modules(story):
        if module in module_to_service:
            return module_to_service[module]
    title = _clean(story.get("title")).lower()
    description = _clean(story.get("description")).lower()
    text = f"{title} {description}"
    keyword_map = [
        ("AuthenticationService", ["auth", "login", "authentication", "signin"]),
        ("ExperienceShell", ["startup", "splash", "navigation", "menu", "shell"]),
        ("TransactionService", ["deposit", "withdraw", "balance", "transaction", "posting", "data access modernization"]),
        ("CustomerService", ["customer", "close account", "closeacount", "account closure", "settings"]),
        ("LegacyCoreService", ["interest", "ledger", "settlement core"]),
        ("ReportingService", ["report", "statement", "daily", "monthly", "analytics"]),
    ]
    for service, keywords in keyword_map:
        if service not in services:
            continue
        if any(keyword in text for keyword in keywords):
            return service
    if "docker" in text or "observability" in text or "audit logging" in text:
        if "ExperienceShell" in services:
            return "ExperienceShell"
    return ""


def _linear_workspace_key(state: dict[str, Any]) -> str:
    integration = _as_dict(state.get("integration_context"))
    linear = _as_dict(integration.get("linear"))
    for key in ("workspace_key", "team_key", "workspace", "team"):
        value = _clean(linear.get(key))
        if value:
            return value
    existing_payload = _as_dict(state.get("linear_payload"))
    existing_workspace_key = _clean(existing_payload.get("workspace_key"))
    if existing_workspace_key:
        return existing_workspace_key
    issue_project = _clean(_as_dict(integration.get("brownfield")).get("issue_project"))
    if "/" in issue_project:
        team_key = issue_project.split("/", 1)[0].strip()
        if team_key:
            return team_key
    return ""


def _sync_story_assignments(output: dict[str, Any]) -> None:
    sprint_plan = _as_dict(output.get("sprint_plan"))
    sprints = [row for row in _as_list(sprint_plan.get("sprints")) if isinstance(row, dict)]
    assigned: dict[str, str] = {}
    for sprint in sprints:
        sprint_id = _clean(sprint.get("sprint_id"))
        for story_id in _as_list(sprint.get("story_ids")):
            clean_story_id = _clean(story_id)
            if clean_story_id and sprint_id:
                assigned[clean_story_id] = sprint_id
    for story in _as_list(output.get("stories")):
        if not isinstance(story, dict):
            continue
        story_id = _clean(story.get("story_id"))
        story["sprint_assignment"] = assigned.get(story_id) or None


def _build_linear_payload(output: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    stories = [row for row in _as_list(output.get("stories")) if isinstance(row, dict)]
    sprint_plan = _as_dict(output.get("sprint_plan"))
    sprints = [row for row in _as_list(sprint_plan.get("sprints")) if isinstance(row, dict)]
    epics = [row for row in _as_list(output.get("epics")) if isinstance(row, dict)]
    selected_sprint_id = _clean(sprint_plan.get("selected_sprint_id"))
    selected_gate = {}
    for sprint in sprints:
        if _clean(sprint.get("sprint_id")) == selected_sprint_id:
            selected_gate = _as_dict(sprint.get("hitl_gate"))
            break
    workspace_key = _linear_workspace_key(state)
    project_by_epic = {
        _clean(epic.get("epic_id")): {
            "project_id": _clean(epic.get("epic_id")),
            "external_id": _clean(epic.get("epic_id")),
            "name": _clean(epic.get("title")) or _clean(epic.get("epic_id")),
            "title": _clean(epic.get("title")) or _clean(epic.get("epic_id")),
            "description": _clean(epic.get("summary")) or _clean(epic.get("goal")),
            "story_count": int(epic.get("story_count", 0) or 0),
            "total_points": int(epic.get("total_points", 0) or 0),
        }
        for epic in epics
        if _clean(epic.get("epic_id"))
    }
    issues: list[dict[str, Any]] = []
    for story in stories:
        story_id = _clean(story.get("story_id"))
        sprint_assignment = _clean(story.get("sprint_assignment"))
        epic_id = _clean(story.get("epic_id"))
        issues.append(
            {
                "issue_id": story_id,
                "external_id": story_id,
                "identifier": story_id,
                "title": _clean(story.get("title")) or story_id,
                "description": _clean(story.get("description")),
                "project_id": epic_id,
                "project_name": _clean(project_by_epic.get(epic_id, {}).get("name")),
                "cycle_id": sprint_assignment,
                "sprint_assignment": sprint_assignment or None,
                "labels": [value for value in _as_list(story.get("labels")) if _clean(value)],
                "estimate": int(story.get("story_points", 0) or 0),
                "story_points": int(story.get("story_points", 0) or 0),
                "priority": _linear_priority(story.get("priority")),
                "state": "planned" if sprint_assignment else "backlog",
            }
        )
    return {
        "workspace_key": workspace_key,
        "visibility_labels": ["synthetix", "planning"],
        "selected_cycle_id": selected_sprint_id or None,
        "selected_cycle_gate_status": _clean(selected_gate.get("status")) or None,
        "projects": list(project_by_epic.values()),
        "issues": issues,
        "cycles": [
            {
                "cycle_id": _clean(sprint.get("sprint_id")),
                "external_id": _clean(sprint.get("sprint_id")),
                "name": _clean(sprint.get("name")) or _clean(sprint.get("sprint_id")),
                "goal": _clean(sprint.get("goal")),
                "issue_ids": [_clean(item) for item in _as_list(sprint.get("story_ids")) if _clean(item)],
                "total_story_points": int(sprint.get("total_story_points", 0) or 0),
                "total_points": int(sprint.get("total_points", sprint.get("total_story_points", 0)) or 0),
                "capacity_story_points": int(sprint.get("capacity_story_points", 0) or 0),
                "capacity_points": int(sprint.get("capacity_points", sprint.get("capacity_story_points", 0)) or 0),
            }
            for sprint in sprints
            if _clean(sprint.get("sprint_id"))
        ],
    }


def _derive_capability_groups(analyst_output: dict[str, Any], requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    req_pack = _as_dict(analyst_output.get("requirements_pack"))
    capability_mapping = _as_dict(req_pack.get("capability_mapping"))
    primary = [row for row in _as_list(capability_mapping.get("primary_capabilities")) if isinstance(row, dict)]
    groups: list[dict[str, Any]] = []
    for idx, row in enumerate(primary, start=1):
        title = (
            _clean(row.get("service_domain"))
            or _clean(row.get("business_capability"))
            or _clean(row.get("name"))
            or f"Capability {idx}"
        )
        groups.append(
            {
                "epic_id": f"EPIC-{idx:03d}",
                "title": title,
                "summary": _clean(row.get("rationale")) or f"Deliver {title} capabilities with sprint-scoped execution packaging.",
                "keywords": {
                    _slug(title, default="capability"),
                    *{
                        _slug(token)
                        for token in (
                            _clean(row.get("service_domain")),
                            _clean(row.get("business_capability")),
                            _clean(row.get("name")),
                        )
                        if _clean(token)
                    },
                },
            }
        )
    if not groups:
        fallback_titles: list[str] = []
        for requirement in requirements[:3]:
            title = _clean(requirement.get("title"))
            if title:
                fallback_titles.append(title.split(":")[0].split("-")[0].strip())
        deduped = []
        for raw in fallback_titles:
            text = raw or "Core Delivery"
            if text not in deduped:
                deduped.append(text)
        if not deduped:
            deduped = ["Core Delivery", "Foundation"]
        for idx, title in enumerate(deduped[:3], start=1):
            groups.append(
                {
                    "epic_id": f"EPIC-{idx:03d}",
                    "title": title,
                    "summary": f"Deliver the {title.lower()} slice with traceable sprint scope and architectural readiness.",
                    "keywords": {_slug(title, default="capability")},
                }
            )
    return groups


def _match_epic(requirement: dict[str, Any], epics: list[dict[str, Any]]) -> dict[str, Any]:
    haystack = " ".join(
        [
            _clean(requirement.get("title")),
            _clean(requirement.get("description")),
            " ".join([_clean(row) for row in _as_list(requirement.get("acceptance_criteria")) if _clean(row)]),
        ]
    ).lower()
    for epic in epics:
        keywords = epic.get("keywords", set())
        if any(keyword and keyword in _slug(haystack, default="") for keyword in keywords):
            return epic
    return epics[0]


def _hash_payload(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _distribute_stories(stories: list[dict[str, Any]], capacity_points: int) -> list[list[dict[str, Any]]]:
    buckets: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_points = 0
    for story in stories:
        points = int(story.get("story_points", 0) or 0)
        if current and current_points + points > capacity_points:
            buckets.append(current)
            current = []
            current_points = 0
        current.append(story)
        current_points += points
    if current:
        buckets.append(current)
    return buckets or [[]]


def _selected_sprint_row(planning_output: dict[str, Any]) -> dict[str, Any]:
    sprint_plan = _as_dict(planning_output.get("sprint_plan"))
    selected_id = _clean(sprint_plan.get("selected_sprint_id"))
    for sprint in _as_list(sprint_plan.get("sprints")):
        if not isinstance(sprint, dict):
            continue
        if selected_id and _clean(sprint.get("sprint_id")) == selected_id:
            return sprint
    for sprint in _as_list(sprint_plan.get("sprints")):
        if isinstance(sprint, dict):
            return sprint
    return {}


def _seeded_planning_output(state: dict[str, Any]) -> dict[str, Any]:
    planning_output = _as_dict(state.get("planning_output"))
    if planning_output.get("stories") and _as_dict(planning_output.get("sprint_plan")).get("sprints"):
        return copy.deepcopy(planning_output)
    architect_handoff = _as_dict(state.get("architect_handoff_package"))
    planning_context = _as_dict(architect_handoff.get("planning_context"))
    if not planning_context:
        architect_output = _as_dict(state.get("architect_output"))
        planning_context = _as_dict(architect_output.get("sprint_context_package"))
    if not planning_context:
        return {}
    stories = [
        copy.deepcopy(row)
        for row in _as_list(planning_context.get("stories"))
        if isinstance(row, dict) and _clean(row.get("story_id"))
    ]
    if not stories:
        return {}
    sprint_id = _clean(planning_context.get("sprint_id")) or "SPRINT-01"
    sprint_name = _clean(planning_context.get("sprint_name")) or "Sprint 1"
    return {
        "artifact_type": "planning_agent_output_v1",
        "schema_version": "1.1",
        "engagement_id": _clean(state.get("run_id")) or _clean(architect_handoff.get("engagement_id")),
        "generated_at": _utc_now(),
        "metadata": {},
        "epics": [],
        "stories": stories,
        "sprint_plan": {
            "planning_horizon": "2 weeks",
            "cadence": "2wk_sprints",
            "selected_sprint_id": sprint_id,
            "sprints": [
                {
                    "sprint_id": sprint_id,
                    "name": sprint_name,
                    "goal": _clean(planning_context.get("goal")),
                    "story_ids": [_clean(row.get("story_id")) for row in stories if _clean(row.get("story_id"))],
                    "epic_ids": sorted({_clean(row.get("epic_id")) for row in stories if _clean(row.get("epic_id"))}),
                    "total_story_points": int(planning_context.get("total_story_points", 0) or 0),
                    "capacity_story_points": max(int(planning_context.get("total_story_points", 0) or 0), 24),
                    "duration_weeks": 2,
                    "dependency_sprint_ids": [],
                    "confidence": "MEDIUM",
                    "hitl_gate": copy.deepcopy(_as_dict(planning_context.get("hitl_gate"))),
                }
            ],
        },
        "linear_payload": {},
    }


def _rebuild_epics_from_stories(stories: list[dict[str, Any]], analyst_output: dict[str, Any], architect_handoff: dict[str, Any]) -> list[dict[str, Any]]:
    services, _ = _architect_service_catalog(architect_handoff)
    story_to_service, story_to_epic, story_to_title = _story_grouping_assignments(stories, analyst_output, architect_handoff)
    epic_index: dict[str, dict[str, Any]] = {}
    for idx, story in enumerate(stories, start=1):
        story_id = _clean(story.get("story_id")) or f"STORY-{idx:03d}"
        service = story_to_service.get(story_id, "")
        phase_name = _clean(_as_dict(services.get(service)).get("phase_name"))
        epic_id = story_to_epic.get(story_id) or _clean(story.get("epic_id")) or f"EPIC-{idx:03d}"
        source_ids = [_clean(row) for row in _as_list(story.get("source_requirement_ids")) if _clean(row)]
        title = story_to_title.get(story_id) or _clean(story.get("title")).split("(")[0].strip() or epic_id
        epic = epic_index.setdefault(
            epic_id,
            {
                "epic_id": epic_id,
                "title": title,
                "service_domain": service or None,
                "summary": (
                    f"Deliver the {title} slice with architect-ready scope and tracker alignment."
                    if not phase_name
                    else f"Deliver the {title} slice for the {phase_name} phase with architect-ready scope and tracker alignment."
                ),
                "goal": (
                    f"Deliver the {title} slice."
                    if not phase_name
                    else f"Deliver the {title} slice for the {phase_name} phase."
                ),
                "story_ids": [],
                "source_requirement_ids": [],
                "confidence": "HIGH",
                "story_count": 0,
                "total_points": 0,
            },
        )
        story_id = _clean(story.get("story_id"))
        if story_id and story_id not in epic["story_ids"]:
            epic["story_ids"].append(story_id)
            epic["story_count"] += 1
            epic["total_points"] += int(story.get("story_points", 0) or 0)
        for req_id in source_ids:
            if req_id and req_id not in epic["source_requirement_ids"]:
                epic["source_requirement_ids"].append(req_id)
        confidence = _clean(story.get("confidence")).upper() or "MEDIUM"
        if confidence == "LOW":
            epic["confidence"] = "LOW"
        elif confidence == "MEDIUM" and epic["confidence"] == "HIGH":
            epic["confidence"] = "MEDIUM"
    return list(epic_index.values())


def _refresh_existing_planning_output(seed: dict[str, Any], state: dict[str, Any], analyst_output: dict[str, Any]) -> dict[str, Any]:
    output = copy.deepcopy(seed)
    stories = [copy.deepcopy(row) for row in _as_list(output.get("stories")) if isinstance(row, dict)]
    architect_handoff = _as_dict(state.get("architect_handoff_package"))
    _, story_to_epic, _ = _story_grouping_assignments(stories, analyst_output, architect_handoff)
    for story in stories:
        story_id = _clean(story.get("story_id"))
        if story_id and story_id in story_to_epic:
            story["epic_id"] = story_to_epic[story_id]
    output["stories"] = stories
    output["artifact_type"] = "planning_agent_output_v1"
    output["schema_version"] = "1.1"
    output["engagement_id"] = _clean(output.get("engagement_id")) or _clean(state.get("run_id"))
    output["generated_at"] = _utc_now()
    output["epics"] = _rebuild_epics_from_stories(stories, analyst_output, architect_handoff)
    epic_lookup = {
        _clean(row.get("epic_id")): row
        for row in _as_list(output.get("epics"))
        if isinstance(row, dict) and _clean(row.get("epic_id"))
    }
    sprint_plan = _as_dict(output.get("sprint_plan"))
    refreshed_sprints: list[dict[str, Any]] = []
    for idx, sprint in enumerate(_as_list(sprint_plan.get("sprints")), start=1):
        if not isinstance(sprint, dict):
            continue
        sprint_row = copy.deepcopy(sprint)
        story_ids = [_clean(row) for row in _as_list(sprint_row.get("story_ids")) if _clean(row)]
        bucket = [row for row in stories if _clean(row.get("story_id")) in set(story_ids)]
        if bucket:
            sprint_row["goal"] = _story_driven_sprint_goal(bucket, epic_lookup, idx)
            sprint_row["epic_ids"] = sorted({_clean(row.get("epic_id")) for row in bucket if _clean(row.get("epic_id"))})
            sprint_row["total_story_points"] = sum(int(row.get("story_points", 0) or 0) for row in bucket)
            sprint_row["total_points"] = int(sprint_row.get("total_story_points", 0) or 0)
            sprint_row["capacity_points"] = int(sprint_row.get("capacity_story_points", 0) or 0)
        refreshed_sprints.append(sprint_row)
    sprint_plan["sprints"] = refreshed_sprints
    if refreshed_sprints and not _clean(sprint_plan.get("selected_sprint_id")):
        sprint_plan["selected_sprint_id"] = _clean(refreshed_sprints[0].get("sprint_id"))
    output["sprint_plan"] = sprint_plan
    open_questions = [_clean(row.get("question")) if isinstance(row, dict) else _clean(row) for row in _as_list(analyst_output.get("open_questions"))]
    risks = [row for row in _as_list(analyst_output.get("risks")) if isinstance(row, dict)]
    output["metadata"] = {
        "project_name": _clean(analyst_output.get("project_name")) or _clean(_as_dict(output.get("metadata")).get("project_name")) or "Synthetix Planning Output",
        "source_stage": 1,
        "epic_count": len(output.get("epics", [])),
        "story_count": len(stories),
        "sprint_count": len(refreshed_sprints),
        "open_question_count": len([row for row in open_questions if row]),
        "risk_count": len(risks),
        "planning_mode": "engagement_context_refresh",
    }
    _sync_story_assignments(output)
    output["linear_payload"] = _build_linear_payload(output, state)
    output["sprint_context_package"] = build_sprint_context_package(output, analyst_output)
    hash_seed = copy.deepcopy(output)
    hash_seed.pop("plan_version", None)
    hash_seed.pop("payload_hash", None)
    payload_hash = _hash_payload(hash_seed)
    output["payload_hash"] = payload_hash
    output["plan_version"] = f"plan-{payload_hash[:12]}"
    return output


def build_sprint_context_package(
    planning_output: dict[str, Any],
    analyst_output: dict[str, Any],
    sprint_id: str = "",
) -> dict[str, Any]:
    sprint_plan = _as_dict(planning_output.get("sprint_plan"))
    stories = {
        _clean(row.get("story_id")): row
        for row in _as_list(planning_output.get("stories"))
        if isinstance(row, dict) and _clean(row.get("story_id"))
    }
    sprint = {}
    requested = _clean(sprint_id)
    for row in _as_list(sprint_plan.get("sprints")):
        if not isinstance(row, dict):
            continue
        if requested and _clean(row.get("sprint_id")) == requested:
            sprint = row
            break
        if not sprint:
            sprint = row
    if not sprint:
        return {}

    sprint_story_ids = [_clean(row) for row in _as_list(sprint.get("story_ids")) if _clean(row)]
    sprint_stories = [copy.deepcopy(stories[row]) for row in sprint_story_ids if row in stories]
    risks = [row for row in _as_list(analyst_output.get("risks")) if isinstance(row, dict)]
    open_questions = [row for row in _as_list(analyst_output.get("open_questions")) if _clean(row)]
    return {
        "artifact_type": "sprint_context_package_v1",
        "schema_version": "1.0",
        "sprint_id": _clean(sprint.get("sprint_id")),
        "sprint_name": _clean(sprint.get("name")) or _clean(sprint.get("sprint_id")),
        "goal": _clean(sprint.get("goal")),
        "story_count": len(sprint_stories),
        "total_story_points": int(sprint.get("total_story_points", 0) or 0),
        "stories": sprint_stories,
        "risks": risks[:12],
        "open_questions": open_questions[:12],
        "analyst_excerpt": {
            "executive_summary": _clean(analyst_output.get("executive_summary")),
            "project_name": _clean(analyst_output.get("project_name")),
            "requirements_pack": _as_dict(analyst_output.get("requirements_pack")),
        },
        "constraints": [
            _clean(row.get("title")) or _clean(row.get("description"))
            for row in risks[:8]
            if isinstance(row, dict) and (_clean(row.get("title")) or _clean(row.get("description")))
        ],
        "hitl_gate": copy.deepcopy(_as_dict(sprint.get("hitl_gate"))),
    }


def apply_sprint_hitl_decision(
    planning_output: dict[str, Any],
    *,
    sprint_id: str = "",
    decision: str = "GO",
    decided_by: str = "",
    reviewer_notes: str = "",
) -> dict[str, Any]:
    updated = copy.deepcopy(planning_output) if isinstance(planning_output, dict) else {}
    sprint_plan = _as_dict(updated.get("sprint_plan"))
    requested = _clean(sprint_id)
    normalized_decision = _clean(decision).upper() or "GO"
    status_map = {
        "GO": "APPROVED",
        "MODIFY": "MODIFICATION_REQUESTED",
        "HOLD": "ON_HOLD",
    }
    effective_status = status_map.get(normalized_decision, "PENDING")
    decided_at = _utc_now()
    selected_id = ""
    for idx, sprint in enumerate(_as_list(sprint_plan.get("sprints"))):
        if not isinstance(sprint, dict):
            continue
        sprint_row = copy.deepcopy(sprint)
        current_id = _clean(sprint_row.get("sprint_id"))
        if requested and current_id != requested:
            sprint_plan.setdefault("sprints", [])[idx] = sprint_row
            continue
        gate = _as_dict(sprint_row.get("hitl_gate"))
        gate.update(
            {
                "status": effective_status,
                "decision": normalized_decision if normalized_decision in {"GO", "MODIFY", "HOLD"} else None,
                "decided_by": _clean(decided_by) or "human-reviewer",
                "decided_at": decided_at,
                "reviewer_notes": _clean(reviewer_notes) or None,
            }
        )
        sprint_row["hitl_gate"] = gate
        sprint_plan.setdefault("sprints", [])[idx] = sprint_row
        selected_id = current_id
        if not requested:
            break
    if selected_id:
        sprint_plan["selected_sprint_id"] = selected_id
    updated["sprint_plan"] = sprint_plan
    return updated


def planning_gate_status(planning_output: dict[str, Any]) -> str:
    sprint = _selected_sprint_row(planning_output)
    gate = _as_dict(sprint.get("hitl_gate"))
    return _clean(gate.get("status")).upper() or "PENDING"


def build_deterministic_planning_output(state: dict[str, Any]) -> dict[str, Any]:
    analyst_output = _as_dict(state.get("analyst_output"))
    existing_seed = _seeded_planning_output(state)
    if existing_seed:
        return _refresh_existing_planning_output(existing_seed, state, analyst_output)
    run_id = _clean(state.get("run_id")) or _slug(analyst_output.get("project_name"), default="engagement")
    requirements = [
        row for row in _as_list(analyst_output.get("functional_requirements"))
        if isinstance(row, dict)
    ]
    if not requirements:
        requirements = [
            {
                "id": "FR-001",
                "title": "Finalize requirements baseline",
                "description": "No functional requirements were available; create a planning placeholder so sprint gating can capture missing scope.",
                "priority": "P0",
                "acceptance_criteria": [
                    "Analyst requirements baseline is confirmed.",
                    "Open questions are triaged into sprint or hold decisions.",
                    "Architect receives an approved sprint context package.",
                ],
            }
        ]
    open_questions = [_clean(row.get("question")) if isinstance(row, dict) else _clean(row) for row in _as_list(analyst_output.get("open_questions"))]
    unresolved_questions = [row for row in open_questions if row]
    risk_rows = [row for row in _as_list(analyst_output.get("risks")) if isinstance(row, dict)]
    blocker_ids = {
        _clean(row.get("id"))
        for row in _as_list(_as_dict(_as_dict(analyst_output.get("decision_brief")).get("decisions_required")).get("blocking"))
        if isinstance(row, dict) and _clean(row.get("id"))
    }

    epics_seed = _derive_capability_groups(analyst_output, requirements)
    stories: list[dict[str, Any]] = []
    epic_index: dict[str, dict[str, Any]] = {}
    for epic in epics_seed:
        epic_index[epic["epic_id"]] = {
            "epic_id": epic["epic_id"],
            "title": epic["title"],
            "summary": epic["summary"],
            "goal": epic["summary"],
            "story_ids": [],
            "source_requirement_ids": [],
            "confidence": "HIGH",
            "story_count": 0,
            "total_points": 0,
        }

    for idx, requirement in enumerate(requirements, start=1):
        epic = _match_epic(requirement, epics_seed)
        story_id = f"STORY-{idx:03d}"
        confidence = _story_confidence(requirement, len(unresolved_questions))
        story = {
            "story_id": story_id,
            "epic_id": epic["epic_id"],
            "title": _clean(requirement.get("title")) or f"Story {idx}",
            "description": _clean(requirement.get("description")) or "Requirement implementation details pending refinement.",
            "acceptance_criteria": [_clean(row) for row in _as_list(requirement.get("acceptance_criteria")) if _clean(row)],
            "priority": _clean(requirement.get("priority")).upper() or "P1",
            "story_points": _story_points_for_requirement(requirement, blocker_ids),
            "source_requirement_ids": [_clean(requirement.get("id")) or f"FR-{idx:03d}"],
            "dependencies": [],
            "risk_flags": [
                _clean(row.get("severity")).upper() or "MEDIUM"
                for row in risk_rows[:2]
                if isinstance(row, dict)
            ],
            "confidence": confidence,
            "labels": ["synthetix", "planning"],
        }
        stories.append(story)
        epic_index[epic["epic_id"]]["story_ids"].append(story_id)
        epic_index[epic["epic_id"]]["story_count"] += 1
        epic_index[epic["epic_id"]]["total_points"] += int(story.get("story_points", 0) or 0)
        epic_index[epic["epic_id"]]["source_requirement_ids"].extend(story["source_requirement_ids"])
        if confidence == "MEDIUM" and epic_index[epic["epic_id"]]["confidence"] == "HIGH":
            epic_index[epic["epic_id"]]["confidence"] = "MEDIUM"
        if confidence == "LOW":
            epic_index[epic["epic_id"]]["confidence"] = "LOW"

    stories.sort(key=lambda row: (-int(row.get("story_points", 0) or 0), _clean(row.get("title"))))
    capacity_points = 24
    sprint_buckets = _distribute_stories(stories, capacity_points)
    sprints: list[dict[str, Any]] = []
    for idx, bucket in enumerate(sprint_buckets, start=1):
        sprint_id = f"SPRINT-{idx:02d}"
        total_points = sum(int(row.get("story_points", 0) or 0) for row in bucket)
        sprint = {
            "sprint_id": sprint_id,
            "name": f"Sprint {idx}",
            "goal": _sprint_goal(bucket, epic_index, idx),
            "story_ids": [_clean(row.get("story_id")) for row in bucket if _clean(row.get("story_id"))],
            "epic_ids": sorted({_clean(row.get("epic_id")) for row in bucket if _clean(row.get("epic_id"))}),
            "total_story_points": total_points,
            "total_points": total_points,
            "capacity_story_points": capacity_points,
            "capacity_points": capacity_points,
            "duration_weeks": 2,
            "dependency_sprint_ids": [f"SPRINT-{idx - 1:02d}"] if idx > 1 else [],
            "confidence": "MEDIUM" if idx == 1 and unresolved_questions else "HIGH",
            "hitl_gate": {
                "status": "PENDING",
                "decision": None,
                "decided_by": None,
                "decided_at": None,
                "reviewer_notes": None,
            },
        }
        sprints.append(sprint)

    epics = list(epic_index.values())
    output = {
        "artifact_type": "planning_agent_output_v1",
        "schema_version": "1.1",
        "engagement_id": run_id,
        "generated_at": _utc_now(),
        "metadata": {
            "project_name": _clean(analyst_output.get("project_name")) or "Synthetix Planning Output",
            "source_stage": 1,
            "epic_count": len(epics),
            "story_count": len(stories),
            "sprint_count": len(sprints),
            "open_question_count": len(unresolved_questions),
            "risk_count": len(risk_rows),
            "planning_mode": "core_planning_agent",
        },
        "epics": epics,
        "stories": stories,
        "sprint_plan": {
            "planning_horizon": f"{len(sprints) * 2} weeks",
            "cadence": "2wk_sprints",
            "selected_sprint_id": _clean(sprints[0].get("sprint_id")) if sprints else "",
            "sprints": sprints,
        },
        "linear_payload": {},
    }
    _sync_story_assignments(output)
    output["linear_payload"] = _build_linear_payload(output, state)
    output["sprint_context_package"] = build_sprint_context_package(output, analyst_output)
    hash_seed = copy.deepcopy(output)
    hash_seed.pop("plan_version", None)
    hash_seed.pop("payload_hash", None)
    payload_hash = _hash_payload(hash_seed)
    output["payload_hash"] = payload_hash
    output["plan_version"] = f"plan-{payload_hash[:12]}"
    return output


def finalize_planning_output(planning_output: dict[str, Any], analyst_output: dict[str, Any]) -> dict[str, Any]:
    output = copy.deepcopy(planning_output) if isinstance(planning_output, dict) else {}
    output["metadata"] = _as_dict(output.get("metadata"))
    epics = [row for row in _as_list(output.get("epics")) if isinstance(row, dict)]
    stories = [row for row in _as_list(output.get("stories")) if isinstance(row, dict)]
    sprint_plan = _as_dict(output.get("sprint_plan"))
    sprints = [row for row in _as_list(sprint_plan.get("sprints")) if isinstance(row, dict)]
    output["epics"] = epics
    output["stories"] = stories
    story_lookup = {
        _clean(row.get("story_id")): row
        for row in stories
        if _clean(row.get("story_id"))
    }
    for epic in epics:
        story_ids = [_clean(row) for row in _as_list(epic.get("story_ids")) if _clean(row)]
        epic["story_count"] = len(story_ids)
        epic["total_points"] = sum(int(_as_dict(story_lookup.get(story_id)).get("story_points", 0) or 0) for story_id in story_ids)
    sprint_plan["sprints"] = sprints
    if not _clean(sprint_plan.get("selected_sprint_id")) and sprints:
        sprint_plan["selected_sprint_id"] = _clean(sprints[0].get("sprint_id"))
    for sprint in sprints:
        story_ids = [_clean(row) for row in _as_list(sprint.get("story_ids")) if _clean(row)]
        sprint_total = sum(int(_as_dict(story_lookup.get(story_id)).get("story_points", 0) or 0) for story_id in story_ids)
        if not sprint_total:
            sprint_total = int(sprint.get("total_story_points", 0) or 0)
        sprint["total_story_points"] = sprint_total
        sprint["total_points"] = sprint_total
        sprint["capacity_points"] = int(sprint.get("capacity_points", sprint.get("capacity_story_points", 0)) or 0)
    output["sprint_plan"] = sprint_plan
    output["metadata"].update(
        {
            "epic_count": len(epics),
            "story_count": len(stories),
            "sprint_count": len(sprints),
        }
    )
    _sync_story_assignments(output)
    output["linear_payload"] = _build_linear_payload(output, output)
    output["sprint_context_package"] = build_sprint_context_package(output, analyst_output)
    hash_seed = copy.deepcopy(output)
    hash_seed.pop("plan_version", None)
    hash_seed.pop("payload_hash", None)
    payload_hash = _hash_payload(hash_seed)
    output["payload_hash"] = payload_hash
    if not _clean(output.get("plan_version")):
        output["plan_version"] = f"plan-{payload_hash[:12]}"
    return output
