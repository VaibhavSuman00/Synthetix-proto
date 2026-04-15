from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from utils.repo_componentizer import build_component_inventory_v1


def _normalize_file_path(file_path: str) -> str:
    return str(file_path or "").replace("\\", "/").strip().lstrip("./")


def _folder_module(file_path: str) -> tuple[str, str]:
    normalized = _normalize_file_path(file_path)
    if not normalized:
        return "root", "Root"
    head = normalized.split("/", 1)[0].strip() or "root"
    if head == normalized:
        return "root", "Root"
    label = head.replace("_", " ").replace("-", " ").strip().title() or head
    return head, label


def _component_path_map(run_payload: dict[str, Any] | None) -> dict[str, tuple[str, str]]:
    if not isinstance(run_payload, dict):
        return {}
    file_catalog = run_payload.get("file_catalog", []) if isinstance(run_payload.get("file_catalog", []), list) else []
    selected_entries = [{"path": _normalize_file_path(path)} for path in file_catalog if _normalize_file_path(path)]
    if not selected_entries:
        return {}
    try:
        inventory = build_component_inventory_v1(
            snapshot_id=str(run_payload.get("run_id") or "provenance"),
            selected_entries=selected_entries,
            file_contents={},
        )
    except Exception:
        return {}
    rows: dict[str, tuple[str, str]] = {}
    for component in inventory.get("components", []) if isinstance(inventory.get("components", []), list) else []:
        if not isinstance(component, dict):
            continue
        component_id = str(component.get("component_id") or "").strip()
        name = str(component.get("name") or component_id or "Module").strip() or "Module"
        for path in component.get("paths", []) if isinstance(component.get("paths", []), list) else []:
            normalized = _normalize_file_path(str(path))
            if normalized:
                rows[normalized] = (component_id or "root", name)
    return rows


def map_file_to_module(
    file_path: str,
    mode: str = "folder",
    *,
    run_payload: dict[str, Any] | None = None,
) -> tuple[str, str]:
    normalized = _normalize_file_path(file_path)
    if str(mode or "folder").strip().lower() == "intelligent":
        mapping = _component_path_map(run_payload)
        if normalized and normalized in mapping:
            return mapping[normalized]
    return _folder_module(normalized)


def build_module_rollup(
    *,
    repo_id: str,
    run_id: str,
    mode: str,
    run_payload: dict[str, Any] | None,
    matches: list[dict[str, Any]],
) -> dict[str, Any]:
    buckets: dict[str, dict[str, Any]] = {}
    per_module_files: dict[str, dict[str, int]] = defaultdict(dict)
    normalized_mode = str(mode or "folder").strip().lower()
    if normalized_mode not in {"folder", "intelligent"}:
        normalized_mode = "folder"
    for match in matches:
        if not isinstance(match, dict):
            continue
        file_path = _normalize_file_path(str(match.get("file") or match.get("event_file_path") or ""))
        module_id, module_name = map_file_to_module(file_path, normalized_mode, run_payload=run_payload)
        ai_lines = int(match.get("windowSize", 1) or 1)
        category = str(match.get("category") or "unknown").strip().lower() or "unknown"
        bucket = buckets.setdefault(
            module_id,
            {
                "module_id": module_id,
                "module_name": module_name,
                "ai_lines": 0,
                "matches": 0,
                "categories": {
                    "verbatim": 0,
                    "adapted": 0,
                    "inspired": 0,
                    "unknown": 0,
                },
            },
        )
        bucket["ai_lines"] += ai_lines
        bucket["matches"] += 1
        bucket["categories"][category if category in bucket["categories"] else "unknown"] += 1
        if file_path:
            per_module_files[module_id][file_path] = per_module_files[module_id].get(file_path, 0) + ai_lines
    modules: list[dict[str, Any]] = []
    for module_id, bucket in buckets.items():
        top_files = [
            {"file": file_path, "ai_lines": ai_lines}
            for file_path, ai_lines in sorted(
                per_module_files.get(module_id, {}).items(),
                key=lambda item: (-item[1], item[0]),
            )[:3]
        ]
        modules.append({**bucket, "top_files": top_files})
    modules.sort(key=lambda row: (-int(row.get("ai_lines", 0) or 0), str(row.get("module_name") or row.get("module_id") or "")))
    return {
        "repo_id": repo_id,
        "run_id": run_id,
        "mode": normalized_mode,
        "modules": modules,
    }
