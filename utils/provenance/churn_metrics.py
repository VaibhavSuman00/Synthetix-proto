from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def _run_git(repo_path: str, *args: str) -> str:
    result = subprocess.run(["git", "-C", repo_path, *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ValueError((result.stderr or result.stdout or "git command failed").strip())
    return result.stdout


def _parse_iso(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _git_file_change_events(repo_path: str, file_path: str) -> list[dict[str, Any]]:
    output = _run_git(repo_path, "log", "--numstat", "--date=iso-strict", "--format=commit\t%H\t%ad", "--", file_path)
    rows: list[dict[str, Any]] = []
    current_sha = ""
    current_date = ""
    current_changes = 0
    for raw_line in output.splitlines():
        line = raw_line.rstrip("\n")
        if not line:
            continue
        if line.startswith("commit\t"):
            if current_sha:
                rows.append({"sha": current_sha, "date": current_date, "changes": current_changes})
            parts = line.split("\t", 2)
            current_sha = parts[1] if len(parts) > 1 else ""
            current_date = parts[2] if len(parts) > 2 else ""
            current_changes = 0
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added = int(parts[0]) if parts[0].isdigit() else 0
        deleted = int(parts[1]) if parts[1].isdigit() else 0
        current_changes += added + deleted
    if current_sha:
        rows.append({"sha": current_sha, "date": current_date, "changes": current_changes})
    return rows


def build_ai_code_churn(
    *,
    repo_path: str,
    run_record: dict[str, Any],
    run_matches: list[dict[str, Any]],
) -> dict[str, Any] | None:
    repo_root = Path(str(repo_path or "")).expanduser().resolve()
    if not repo_root.exists():
        return None
    commit_meta = run_record.get("commits", []) if isinstance(run_record.get("commits", []), list) else []
    commit_index = {
        str(row.get("sha") or "").strip(): row
        for row in commit_meta
        if isinstance(row, dict) and str(row.get("sha") or "").strip()
    }
    ai_by_commit_file: dict[tuple[str, str], int] = {}
    for match in run_matches:
        if not isinstance(match, dict):
            continue
        sha = str(match.get("commit_sha") or "").strip()
        file_path = str(match.get("file") or match.get("event_file_path") or "").replace("\\", "/").strip()
        if not sha or not file_path:
            continue
        ai_by_commit_file[(sha, file_path)] = ai_by_commit_file.get((sha, file_path), 0) + int(match.get("windowSize", 1) or 1)
    if not ai_by_commit_file:
        return None
    file_history_cache: dict[str, list[dict[str, Any]]] = {}
    windows = [30, 60, 90]
    totals = {days: {"ai_lines": 0, "churned_ai_lines": 0, "files": 0} for days in windows}
    for (sha, file_path), ai_lines in ai_by_commit_file.items():
        commit = commit_index.get(sha, {})
        commit_date = _parse_iso(str(commit.get("date") or "").strip())
        if commit_date is None:
            continue
        history = file_history_cache.get(file_path)
        if history is None:
            try:
                history = _git_file_change_events(str(repo_root), file_path)
            except ValueError:
                history = []
            file_history_cache[file_path] = history
        later_events = []
        for event in history:
            event_sha = str(event.get("sha") or "").strip()
            event_date = _parse_iso(str(event.get("date") or "").strip())
            if not event_sha or event_sha == sha or event_date is None or event_date <= commit_date:
                continue
            later_events.append((event_date, int(event.get("changes", 0) or 0)))
        for days in windows:
            totals[days]["ai_lines"] += ai_lines
            deadline = commit_date + timedelta(days=days)
            changes = sum(change_count for event_date, change_count in later_events if event_date <= deadline)
            churned = min(ai_lines, changes)
            totals[days]["churned_ai_lines"] += churned
            if churned > 0:
                totals[days]["files"] += 1
    rows = []
    for days in windows:
        ai_lines = int(totals[days]["ai_lines"] or 0)
        churned_ai_lines = int(totals[days]["churned_ai_lines"] or 0)
        rows.append(
            {
                "window_days": days,
                "ai_lines": ai_lines,
                "churned_ai_lines": churned_ai_lines,
                "retained_ai_lines": max(0, ai_lines - churned_ai_lines),
                "churn_rate_pct": round((churned_ai_lines / ai_lines) * 100, 1) if ai_lines else 0.0,
                "files_touched": int(totals[days]["files"] or 0),
            }
        )
    return {"source": "correlator+git", "windows": rows}
