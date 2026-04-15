from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


JsonRequester = Callable[..., dict[str, Any] | list[Any]]


def _http_json_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = 20,
) -> dict[str, Any] | list[Any]:
    request_headers = dict(headers or {})
    body_bytes = None
    if payload is not None:
        body_bytes = json.dumps(payload).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    request = Request(url, data=body_bytes, headers=request_headers, method=method.upper())
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")
        except Exception:
            detail = ""
        try:
            parsed = json.loads(detail) if detail else {}
        except Exception:
            parsed = {}
        message = ""
        if isinstance(parsed, dict):
            message = str(parsed.get("message") or parsed.get("error") or "").strip()
        if not message:
            message = (detail or str(exc)).strip()
        raise ValueError(f"http {exc.code}: {message[:280]}")
    except URLError as exc:
        raise ValueError(f"network error: {exc.reason}")
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"upstream returned non-json response: {exc}") from exc
    if isinstance(parsed, (dict, list)):
        return parsed
    raise ValueError("upstream returned unsupported JSON payload")


def parse_github_remote(remote_url: str) -> tuple[str, str] | None:
    raw = str(remote_url or "").strip()
    if not raw:
        return None
    normalized = raw.replace("\\", "/").strip()
    if normalized.endswith(".git"):
        normalized = normalized[:-4]
    if normalized.startswith("git@"):
        normalized = normalized.split(":", 1)[-1]
    elif normalized.startswith("https://github.com/") or normalized.startswith("http://github.com/"):
        normalized = normalized.split("github.com/", 1)[-1]
    elif "github.com/" in normalized:
        normalized = normalized.split("github.com/", 1)[-1]
    parts = [segment for segment in normalized.strip("/").split("/") if segment]
    if len(parts) < 2:
        return None
    owner = parts[-2].strip()
    repository = parts[-1].strip()
    if not owner or not repository:
        return None
    return owner, repository


def fetch_github_pr_index(
    *,
    base_url: str,
    headers: dict[str, str],
    owner: str,
    repository: str,
    shas: list[str],
    request_json: JsonRequester | None = None,
) -> dict[str, dict[str, Any]]:
    requester = request_json or _http_json_request
    index: dict[str, dict[str, Any]] = {}
    if not owner or not repository:
        return index
    for sha in [str(value or "").strip() for value in shas if str(value or "").strip()]:
        url = f"{base_url.rstrip('/')}/repos/{quote(owner)}/{quote(repository)}/commits/{quote(sha)}/pulls"
        payload = requester(url, headers=headers)
        pulls = payload if isinstance(payload, list) else []
        best = None
        for item in pulls:
            if not isinstance(item, dict):
                continue
            merged_at = str(item.get("merged_at") or "").strip()
            state = str(item.get("state") or "").strip().lower()
            if best is None:
                best = item
            if merged_at:
                best = item
                break
            if state == "open" and str((best or {}).get("state") or "").strip().lower() != "open":
                best = item
        if best is None:
            continue
        index[sha] = {
            "number": int(best.get("number", 0) or 0),
            "title": str(best.get("title") or "").strip(),
            "state": str(best.get("state") or "").strip(),
            "html_url": str(best.get("html_url") or "").strip(),
            "created_at": str(best.get("created_at") or "").strip(),
            "merged_at": str(best.get("merged_at") or "").strip(),
            "closed_at": str(best.get("closed_at") or "").strip(),
            "author": str(((best.get("user") or {}) if isinstance(best.get("user"), dict) else {}).get("login") or "").strip(),
        }
    return index


def fetch_copilot_metrics(
    *,
    base_url: str,
    headers: dict[str, str],
    org: str,
    request_json: JsonRequester | None = None,
) -> list[dict[str, Any]]:
    requester = request_json or _http_json_request
    if not org:
        return []
    url = f"{base_url.rstrip('/')}/orgs/{quote(org)}/copilot/metrics"
    payload = requester(url, headers=headers)
    if not isinstance(payload, list):
        return []
    return [row for row in payload if isinstance(row, dict)]


def aggregate_copilot_metrics(metric_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not metric_rows:
        return None
    total_suggestions = 0
    total_acceptances = 0
    total_lines_suggested = 0
    total_lines_accepted = 0
    active_users = 0
    engaged_users = 0
    days: list[str] = []
    editor_breakdown: dict[str, dict[str, int]] = {}
    for row in metric_rows:
        if not isinstance(row, dict):
            continue
        date_value = str(row.get("date") or "").strip()
        if date_value:
            days.append(date_value)
        active_users += int(row.get("total_active_users", 0) or 0)
        completions = row.get("copilot_ide_code_completions", {}) if isinstance(row.get("copilot_ide_code_completions", {}), dict) else {}
        engaged_users += int(completions.get("total_engaged_users", 0) or 0)
        editors = completions.get("editors", []) if isinstance(completions.get("editors", []), list) else []
        for editor in editors:
            if not isinstance(editor, dict):
                continue
            editor_name = str(editor.get("name") or "unknown").strip() or "unknown"
            bucket = editor_breakdown.setdefault(
                editor_name,
                {
                    "editor": editor_name,
                    "suggestions": 0,
                    "acceptances": 0,
                    "lines_suggested": 0,
                    "lines_accepted": 0,
                },
            )
            models = editor.get("models", []) if isinstance(editor.get("models", []), list) else []
            for model in models:
                if not isinstance(model, dict):
                    continue
                languages = model.get("languages", []) if isinstance(model.get("languages", []), list) else []
                for language in languages:
                    if not isinstance(language, dict):
                        continue
                    suggestions = int(language.get("total_code_suggestions", 0) or 0)
                    acceptances = int(language.get("total_code_acceptances", 0) or 0)
                    lines_suggested = int(language.get("total_code_lines_suggested", 0) or 0)
                    lines_accepted = int(language.get("total_code_lines_accepted", 0) or 0)
                    total_suggestions += suggestions
                    total_acceptances += acceptances
                    total_lines_suggested += lines_suggested
                    total_lines_accepted += lines_accepted
                    bucket["suggestions"] += suggestions
                    bucket["acceptances"] += acceptances
                    bucket["lines_suggested"] += lines_suggested
                    bucket["lines_accepted"] += lines_accepted
    if not days and total_suggestions <= 0 and total_lines_suggested <= 0:
        return None
    editors = []
    for editor_name, bucket in sorted(editor_breakdown.items(), key=lambda item: (-int(item[1]["acceptances"]), item[0])):
        suggestions = int(bucket["suggestions"])
        acceptances = int(bucket["acceptances"])
        lines_suggested = int(bucket["lines_suggested"])
        lines_accepted = int(bucket["lines_accepted"])
        editors.append(
            {
                "editor": editor_name,
                "acceptance_rate_pct": round((acceptances / suggestions) * 100, 1) if suggestions else 0.0,
                "line_acceptance_rate_pct": round((lines_accepted / lines_suggested) * 100, 1) if lines_suggested else 0.0,
                "suggestions": suggestions,
                "acceptances": acceptances,
                "lines_suggested": lines_suggested,
                "lines_accepted": lines_accepted,
            }
        )
    return {
        "window_start": min(days) if days else "",
        "window_end": max(days) if days else "",
        "days": len(set(days)),
        "total_active_users": active_users,
        "total_engaged_users": engaged_users,
        "suggestions": total_suggestions,
        "acceptances": total_acceptances,
        "lines_suggested": total_lines_suggested,
        "lines_accepted": total_lines_accepted,
        "acceptance_rate_pct": round((total_acceptances / total_suggestions) * 100, 1) if total_suggestions else 0.0,
        "line_acceptance_rate_pct": round((total_lines_accepted / total_lines_suggested) * 100, 1) if total_lines_suggested else 0.0,
        "editors": editors,
    }


def _jira_headers(email: str, api_token: str) -> dict[str, str]:
    auth = base64.b64encode(f"{email}:{api_token}".encode("utf-8")).decode("ascii")
    return {
        "Accept": "application/json",
        "Authorization": f"Basic {auth}",
        "User-Agent": "synthetix-code-intelligence/1.0",
    }


def _request_jira(
    *,
    base_url: str,
    path: str,
    headers: dict[str, str],
    request_json: JsonRequester | None = None,
) -> dict[str, Any] | list[Any]:
    requester = request_json or _http_json_request
    return requester(f"{base_url.rstrip('/')}{path}", headers=headers)


def _status_done(fields: dict[str, Any]) -> bool:
    status = fields.get("status", {}) if isinstance(fields.get("status", {}), dict) else {}
    category = status.get("statusCategory", {}) if isinstance(status.get("statusCategory", {}), dict) else {}
    if str(category.get("key") or "").strip().lower() == "done":
        return True
    return bool(str(fields.get("resolutiondate") or "").strip())


def _parse_iso(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        normalized = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _days_between(start: str, end: str) -> float | None:
    left = _parse_iso(start)
    right = _parse_iso(end)
    if left is None or right is None or right < left:
        return None
    return round((right - left).total_seconds() / 86400.0, 2)


def _tier_for_density(value: float) -> str:
    density = float(value or 0)
    if density < 10:
        return "low"
    if density <= 30:
        return "medium"
    return "high"


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return round(sum(values) / len(values), 2)


def _normalize_issue_key(value: Any) -> str:
    return str(value or "").strip().upper()


def _issue_linked_keys(fields: dict[str, Any]) -> set[str]:
    linked: set[str] = set()
    issue_links = fields.get("issuelinks", []) if isinstance(fields.get("issuelinks", []), list) else []
    for link in issue_links:
        if not isinstance(link, dict):
            continue
        for side in ("inwardIssue", "outwardIssue"):
            issue = link.get(side, {}) if isinstance(link.get(side, {}), dict) else {}
            key = _normalize_issue_key(issue.get("key"))
            if key:
                linked.add(key)
    return linked


def _search_jira_issues(
    *,
    base_url: str,
    headers: dict[str, str],
    jql: str,
    fields: list[str],
    max_results: int,
    request_json: JsonRequester | None = None,
) -> list[dict[str, Any]]:
    payload = _request_jira(
        base_url=base_url,
        path=(
            "/rest/api/3/search?"
            + urlencode(
                {
                    "jql": jql,
                    "fields": ",".join(fields),
                    "maxResults": max(1, int(max_results or 50)),
                }
            )
        ),
        headers=headers,
        request_json=request_json,
    )
    issues = payload.get("issues", []) if isinstance(payload, dict) else []
    return [row for row in issues if isinstance(row, dict)] if isinstance(issues, list) else []


def _commit_files(row: dict[str, Any]) -> list[str]:
    raw_files = row.get("files_changed", []) if isinstance(row.get("files_changed", []), list) else []
    files = [str(item).replace("\\", "/").strip() for item in raw_files if str(item).strip()]
    if files:
        return files
    top_files = row.get("top_files", []) if isinstance(row.get("top_files", []), list) else []
    return [
        str(item.get("file") or "").replace("\\", "/").strip()
        for item in top_files
        if isinstance(item, dict) and str(item.get("file") or "").strip()
    ]


def _map_file_to_module(file_path: str) -> tuple[str, str]:
    normalized = str(file_path or "").replace("\\", "/").strip().lstrip("./")
    if not normalized:
        return "root", "Root"
    head = normalized.split("/", 1)[0].strip() or "root"
    if head == normalized:
        return "root", "Root"
    return head, head.replace("_", " ").replace("-", " ").strip().title() or head


def _build_defect_module_rows(rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    modules = list(rows.values())
    modules.sort(
        key=lambda row: (
            -(int(row.get("bug_count", 0) or 0)),
            -(float(row.get("ai_defects_per_kloc", 0) or 0.0)),
            str(row.get("module_name") or row.get("module_id") or ""),
        )
    )
    return modules[:6]


def _build_jira_defect_correlation_payload(
    *,
    repo_id: str,
    project_key: str,
    base_url: str,
    headers: dict[str, str],
    commit_rows: list[dict[str, Any]],
    request_json: JsonRequester | None = None,
    max_bugs: int = 100,
) -> dict[str, Any] | None:
    commit_rows = [row for row in commit_rows if isinstance(row, dict)]
    if not project_key or not commit_rows:
        return None
    commits_by_issue: dict[str, list[dict[str, Any]]] = {}
    ai_lines_total = 0
    human_lines_total = 0
    for row in commit_rows:
        ai_lines = int(row.get("ai_lines", 0) or 0)
        total_added = int(row.get("total_added_lines", 0) or 0)
        ai_lines_total += ai_lines
        human_lines_total += max(0, total_added - ai_lines)
        for issue_id in row.get("issue_ids", []) if isinstance(row.get("issue_ids", []), list) else []:
            key = _normalize_issue_key(issue_id)
            if key:
                commits_by_issue.setdefault(key, []).append(row)
    if not commits_by_issue:
        return None
    bug_issues = _search_jira_issues(
        base_url=base_url,
        headers=headers,
        jql=f'project = "{project_key}" AND issuetype = Bug ORDER BY created DESC',
        fields=["summary", "status", "created", "resolutiondate", "issuetype", "issuelinks"],
        max_results=max_bugs,
        request_json=request_json,
    )
    if not bug_issues:
        return {
            "source": "jira",
            "repo_id": repo_id,
            "sample_size": 0,
            "status": "No bug issues returned from Jira",
            "confidence": "Unavailable",
            "insufficient_sample": True,
            "modules": [],
        }
    ai_defects = 0
    human_defects = 0
    linked_bug_count = 0
    module_rows: dict[str, dict[str, Any]] = {}
    bug_summaries: list[dict[str, Any]] = []
    for bug in bug_issues:
        key = _normalize_issue_key(bug.get("key"))
        fields = bug.get("fields", {}) if isinstance(bug.get("fields", {}), dict) else {}
        linked_issue_keys = _issue_linked_keys(fields)
        if not linked_issue_keys:
            continue
        candidate_commits: dict[str, dict[str, Any]] = {}
        for issue_key in linked_issue_keys:
            for row in commits_by_issue.get(issue_key, []):
                sha = str(row.get("sha") or "").strip()
                if sha:
                    candidate_commits[sha] = row
        if not candidate_commits:
            continue
        linked_bug_count += 1
        selected = list(candidate_commits.values())
        ai_lines = sum(int(row.get("ai_lines", 0) or 0) for row in selected)
        total_added = sum(int(row.get("total_added_lines", 0) or 0) for row in selected)
        ai_density = (ai_lines / total_added) if total_added else 0.0
        bucket = "ai" if (ai_density >= 0.2 or (ai_lines > 0 and total_added <= 20)) else "human"
        if bucket == "ai":
            ai_defects += 1
        else:
            human_defects += 1
        module_ids_seen: set[str] = set()
        for row in selected:
            for file_path in _commit_files(row):
                module_id, module_name = _map_file_to_module(file_path)
                module_bucket = module_rows.setdefault(
                    module_id,
                    {
                        "module_id": module_id,
                        "module_name": module_name,
                        "bug_count": 0,
                        "ai_defects": 0,
                        "human_defects": 0,
                        "ai_lines": 0,
                        "human_lines": 0,
                    },
                )
                module_bucket["ai_lines"] += int(row.get("ai_lines", 0) or 0)
                module_bucket["human_lines"] += max(0, int(row.get("total_added_lines", 0) or 0) - int(row.get("ai_lines", 0) or 0))
                if module_id in module_ids_seen:
                    continue
                module_ids_seen.add(module_id)
                module_bucket["bug_count"] += 1
                if bucket == "ai":
                    module_bucket["ai_defects"] += 1
                else:
                    module_bucket["human_defects"] += 1
        bug_summaries.append(
            {
                "bug_key": key,
                "linked_issue_keys": sorted(linked_issue_keys),
                "bucket": bucket,
                "ai_density_pct": round(ai_density * 100, 1) if total_added else 0.0,
                "candidate_commit_count": len(selected),
            }
        )
    ai_kloc = round(ai_lines_total / 1000.0, 3) if ai_lines_total else 0.0
    human_kloc = round(human_lines_total / 1000.0, 3) if human_lines_total else 0.0
    ai_defects_per_kloc = round(ai_defects / ai_kloc, 2) if ai_kloc else None
    human_defects_per_kloc = round(human_defects / human_kloc, 2) if human_kloc else None
    delta_pct = (
        round(((float(ai_defects_per_kloc) - float(human_defects_per_kloc)) / float(human_defects_per_kloc)) * 100, 1)
        if ai_defects_per_kloc is not None and human_defects_per_kloc not in {None, 0}
        else None
    )
    confidence = "Medium" if linked_bug_count >= 5 else "Low" if linked_bug_count > 0 else "Unavailable"
    status = (
        "Available now"
        if linked_bug_count >= 3 and ai_defects_per_kloc is not None and human_defects_per_kloc is not None
        else "Insufficient linked bug sample"
        if linked_bug_count > 0
        else "No linked Jira bug issues found"
    )
    for module_row in module_rows.values():
        ai_module_kloc = round(int(module_row.get("ai_lines", 0) or 0) / 1000.0, 3) if int(module_row.get("ai_lines", 0) or 0) else 0.0
        human_module_kloc = round(int(module_row.get("human_lines", 0) or 0) / 1000.0, 3) if int(module_row.get("human_lines", 0) or 0) else 0.0
        module_row["ai_defects_per_kloc"] = round(int(module_row.get("ai_defects", 0) or 0) / ai_module_kloc, 2) if ai_module_kloc else None
        module_row["human_defects_per_kloc"] = round(int(module_row.get("human_defects", 0) or 0) / human_module_kloc, 2) if human_module_kloc else None
    return {
        "source": "jira",
        "repo_id": repo_id,
        "sample_size": linked_bug_count,
        "bug_count": len(bug_issues),
        "ai_kloc": ai_kloc,
        "human_kloc": human_kloc,
        "ai_defects": ai_defects,
        "human_defects": human_defects,
        "ai_defects_per_kloc": ai_defects_per_kloc,
        "human_defects_per_kloc": human_defects_per_kloc,
        "delta_pct": delta_pct,
        "status": status,
        "confidence": confidence,
        "insufficient_sample": linked_bug_count < 3,
        "modules": _build_defect_module_rows(module_rows),
        "bugs": bug_summaries[:10],
    }


def build_jira_roi_payload(
    *,
    repo_id: str,
    project_key: str,
    base_url: str,
    email: str,
    api_token: str,
    commit_rows: list[dict[str, Any]],
    request_json: JsonRequester | None = None,
    max_sprints: int = 8,
) -> dict[str, Any] | None:
    if not project_key or not base_url or not email or not api_token:
        return None
    headers = _jira_headers(email, api_token)
    boards_payload = _request_jira(
        base_url=base_url,
        path=f"/rest/agile/1.0/board?{urlencode({'projectKeyOrId': project_key, 'maxResults': 50})}",
        headers=headers,
        request_json=request_json,
    )
    boards = (boards_payload.get("values", []) if isinstance(boards_payload, dict) else []) if boards_payload else []
    if not isinstance(boards, list) or not boards:
        return None
    board = next((item for item in boards if isinstance(item, dict) and str(item.get("type") or "").strip().lower() == "scrum"), None)
    if board is None:
        board = next((item for item in boards if isinstance(item, dict)), None)
    if not isinstance(board, dict):
        return None
    board_id = board.get("id")
    if board_id in {None, ""}:
        return None
    sprints_payload = _request_jira(
        base_url=base_url,
        path=f"/rest/agile/1.0/board/{quote(str(board_id))}/sprint?{urlencode({'state': 'active,closed', 'maxResults': max(10, max_sprints * 2)})}",
        headers=headers,
        request_json=request_json,
    )
    sprint_rows = (sprints_payload.get("values", []) if isinstance(sprints_payload, dict) else []) if sprints_payload else []
    if not isinstance(sprint_rows, list):
        return None
    normalized_commits: list[dict[str, Any]] = []
    for row in commit_rows:
        if not isinstance(row, dict):
            continue
        issue_ids = [str(item).strip() for item in row.get("issue_ids", []) if str(item).strip()]
        normalized_commits.append(
            {
                **row,
                "issue_ids": issue_ids,
                "ai_lines": int(row.get("ai_lines", 0) or 0),
                "total_added_lines": int(row.get("total_added_lines", 0) or 0),
                "date": str(row.get("date") or "").strip(),
            }
        )
    rows: list[dict[str, Any]] = []
    for sprint in sprint_rows:
        if not isinstance(sprint, dict):
            continue
        sprint_id = sprint.get("id")
        if sprint_id in {None, ""}:
            continue
        issues_payload = _request_jira(
            base_url=base_url,
            path=(
                f"/rest/agile/1.0/sprint/{quote(str(sprint_id))}/issue?"
                f"{urlencode({'fields': 'summary,status,assignee,created,resolutiondate,issuetype', 'maxResults': 200})}"
            ),
            headers=headers,
            request_json=request_json,
        )
        raw_issues = []
        if isinstance(issues_payload, dict):
            raw_issues = issues_payload.get("issues", []) or issues_payload.get("values", [])
        if not isinstance(raw_issues, list):
            raw_issues = []
        sprint_issue_keys = {str(item.get("key") or "").strip() for item in raw_issues if isinstance(item, dict) and str(item.get("key") or "").strip()}
        related_commits = [
            row
            for row in normalized_commits
            if sprint_issue_keys.intersection(set(row.get("issue_ids", [])))
        ]
        completed_issues = 0
        assignees: set[str] = set()
        for issue in raw_issues:
            if not isinstance(issue, dict):
                continue
            fields = issue.get("fields", {}) if isinstance(issue.get("fields", {}), dict) else {}
            assignee = fields.get("assignee", {}) if isinstance(fields.get("assignee", {}), dict) else {}
            assignee_name = str(assignee.get("displayName") or assignee.get("name") or "").strip()
            if assignee_name:
                assignees.add(assignee_name)
            if _status_done(fields):
                completed_issues += 1
        if not assignees:
            assignees = {str(row.get("author") or "").strip() for row in related_commits if str(row.get("author") or "").strip()}
        developers = max(1, len(assignees))
        stories_per_developer = round(completed_issues / developers, 2) if completed_issues else 0.0
        ai_lines = sum(int(row.get("ai_lines", 0) or 0) for row in related_commits)
        total_added_lines = sum(int(row.get("total_added_lines", 0) or 0) for row in related_commits)
        ai_density_pct = round((ai_lines / total_added_lines) * 100, 1) if total_added_lines else 0.0
        pr_groups: dict[str, dict[str, Any]] = {}
        for row in related_commits:
            pr = row.get("pr", {}) if isinstance(row.get("pr", {}), dict) else {}
            pr_number = str(pr.get("number") or "").strip() or str(row.get("sha") or "").strip()
            bucket = pr_groups.setdefault(
                pr_number,
                {
                    "first_commit_at": str(row.get("date") or "").strip(),
                    "merged_at": str(pr.get("merged_at") or "").strip(),
                    "created_at": str(pr.get("created_at") or "").strip(),
                },
            )
            commit_date = str(row.get("date") or "").strip()
            if commit_date and (not bucket["first_commit_at"] or commit_date < bucket["first_commit_at"]):
                bucket["first_commit_at"] = commit_date
            if str(pr.get("merged_at") or "").strip():
                bucket["merged_at"] = str(pr.get("merged_at") or "").strip()
            if str(pr.get("created_at") or "").strip():
                bucket["created_at"] = str(pr.get("created_at") or "").strip()
        cycle_samples = [
            value
            for value in (
                _days_between(str(item.get("first_commit_at") or ""), str(item.get("merged_at") or ""))
                for item in pr_groups.values()
            )
            if value is not None
        ]
        pr_lead_samples = [
            value
            for value in (
                _days_between(str(item.get("created_at") or ""), str(item.get("merged_at") or ""))
                for item in pr_groups.values()
            )
            if value is not None
        ]
        rows.append(
            {
                "sprint_id": str(sprint.get("name") or f"Sprint {sprint_id}").strip(),
                "sprint_state": str(sprint.get("state") or "").strip(),
                "team": str(board.get("name") or repo_id).strip(),
                "ai_commit_density_pct": ai_density_pct,
                "stories_completed": completed_issues,
                "developers": developers,
                "stories_per_developer": stories_per_developer,
                "cycle_time_days": _safe_mean(cycle_samples),
                "pr_lead_time_days": _safe_mean(pr_lead_samples),
                "ai_lines": ai_lines,
                "baseline": False,
                "source": "jira",
                "tier": _tier_for_density(ai_density_pct),
                "related_issue_count": len(sprint_issue_keys.intersection({issue for row in related_commits for issue in row.get('issue_ids', [])})),
                "related_commit_count": len(related_commits),
                "end_date": str(sprint.get("endDate") or sprint.get("completeDate") or sprint.get("startDate") or "").strip(),
            }
        )
    if not rows:
        return None
    rows.sort(key=lambda row: str(row.get("end_date") or row.get("sprint_id") or ""))
    baseline = min(rows, key=lambda row: (float(row.get("ai_commit_density_pct", 0) or 0), str(row.get("end_date") or "")))
    baseline_stories_per_dev = float(baseline.get("stories_per_developer", 0) or 0)
    baseline_cycle = float(baseline.get("cycle_time_days", 0) or 0)
    baseline_pr_lead = float(baseline.get("pr_lead_time_days", 0) or 0)
    for row in rows:
        row["baseline"] = row is baseline
        current_spd = float(row.get("stories_per_developer", 0) or 0)
        current_cycle = float(row.get("cycle_time_days", 0) or 0)
        current_pr_lead = float(row.get("pr_lead_time_days", 0) or 0)
        row["throughput_delta_pct"] = round(((current_spd - baseline_stories_per_dev) / baseline_stories_per_dev) * 100, 1) if baseline_stories_per_dev else 0.0
        row["velocity_points"] = int(round(float(row.get("stories_completed", 0) or 0) * 2))
        row["velocity_delta_pct"] = row["throughput_delta_pct"]
        row["cycle_time_delta_pct"] = round(((current_cycle - baseline_cycle) / baseline_cycle) * 100, 1) if baseline_cycle and current_cycle else 0.0
        row["pr_lead_time_delta_pct"] = round(((current_pr_lead - baseline_pr_lead) / baseline_pr_lead) * 100, 1) if baseline_pr_lead and current_pr_lead else 0.0
        throughput_factor = (current_spd / baseline_stories_per_dev) if baseline_stories_per_dev and current_spd else 1.0
        cycle_factor = (baseline_cycle / current_cycle) if baseline_cycle and current_cycle else 1.0
        pr_factor = (baseline_pr_lead / current_pr_lead) if baseline_pr_lead and current_pr_lead else 1.0
        row["composite_productivity_index"] = round(throughput_factor * cycle_factor * pr_factor, 2)
    tier_index: dict[str, list[dict[str, Any]]] = {"low": [], "medium": [], "high": []}
    for row in rows:
        tier_index.setdefault(str(row.get("tier") or "low"), []).append(row)
    tiers: list[dict[str, Any]] = []
    for tier_name in ("low", "medium", "high"):
        bucket = tier_index.get(tier_name, [])
        if not bucket:
            continue
        tiers.append(
            {
                "tier": tier_name,
                "sprint_count": len(bucket),
                "avg_ai_density_pct": _safe_mean([float(row.get("ai_commit_density_pct", 0) or 0) for row in bucket]),
                "avg_stories_per_developer": _safe_mean([float(row.get("stories_per_developer", 0) or 0) for row in bucket]),
                "avg_cycle_time_days": _safe_mean([float(row.get("cycle_time_days", 0) or 0) for row in bucket if float(row.get("cycle_time_days", 0) or 0) > 0]),
                "avg_pr_lead_time_days": _safe_mean([float(row.get("pr_lead_time_days", 0) or 0) for row in bucket if float(row.get("pr_lead_time_days", 0) or 0) > 0]),
            }
        )
    tier_lookup = {str(item.get("tier") or ""): item for item in tiers}
    low_tier = tier_lookup.get("low")
    high_tier = tier_lookup.get("high")
    defect_correlation = None
    try:
        defect_correlation = _build_jira_defect_correlation_payload(
            repo_id=repo_id,
            project_key=project_key,
            base_url=base_url,
            headers=headers,
            commit_rows=normalized_commits,
            request_json=request_json,
        )
    except ValueError:
        defect_correlation = None
    summary = {
        "source": "jira",
        "board_id": board_id,
        "board_name": str(board.get("name") or "").strip(),
        "project_key": project_key,
        "baseline_sprint_id": str(baseline.get("sprint_id") or "").strip(),
        "throughput_delta_high_vs_low_pct": (
            round(((float(high_tier.get("avg_stories_per_developer", 0) or 0) - float(low_tier.get("avg_stories_per_developer", 0) or 0)) / float(low_tier.get("avg_stories_per_developer", 0) or 1)) * 100, 1)
            if high_tier and low_tier and float(low_tier.get("avg_stories_per_developer", 0) or 0) > 0
            else None
        ),
        "cycle_time_delta_high_vs_low_pct": (
            round(((float(high_tier.get("avg_cycle_time_days", 0) or 0) - float(low_tier.get("avg_cycle_time_days", 0) or 0)) / float(low_tier.get("avg_cycle_time_days", 0) or 1)) * 100, 1)
            if high_tier and low_tier and float(low_tier.get("avg_cycle_time_days", 0) or 0) > 0 and float(high_tier.get("avg_cycle_time_days", 0) or 0) > 0
            else None
        ),
        "pr_lead_time_delta_high_vs_low_pct": (
            round(((float(high_tier.get("avg_pr_lead_time_days", 0) or 0) - float(low_tier.get("avg_pr_lead_time_days", 0) or 0)) / float(low_tier.get("avg_pr_lead_time_days", 0) or 1)) * 100, 1)
            if high_tier and low_tier and float(low_tier.get("avg_pr_lead_time_days", 0) or 0) > 0 and float(high_tier.get("avg_pr_lead_time_days", 0) or 0) > 0
            else None
        ),
        "tiers": tiers,
        "defect_correlation": defect_correlation,
    }
    return {"rows": rows, "summary": summary}
