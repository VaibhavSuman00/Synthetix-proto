from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from utils.provenance.module_mapper import map_file_to_module


_TEXT_EXTENSIONS = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".java",
    ".cs",
    ".go",
    ".rb",
    ".php",
    ".html",
    ".css",
    ".scss",
    ".json",
    ".yml",
    ".yaml",
    ".xml",
    ".sql",
    ".sh",
    ".md",
    ".txt",
    ".vb",
    ".frm",
    ".cls",
    ".bas",
}

_COMPLEXITY_PATTERN = re.compile(r"\b(if|elif|else if|for|while|case|catch|except|switch|and|or)\b|&&|\|\|")


def _run_git(repo_path: str, *args: str) -> str:
    if shutil.which("git") is None:
        raise ValueError("git is not installed in the runtime environment; live repo analysis requires git")
    cmd = ["git", "-C", repo_path, *args]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ValueError((result.stderr or result.stdout or "git command failed").strip())
    return result.stdout


def _normalize_cache_key(value: str) -> str:
    lowered = str(value or "").strip().lower()
    digest = hashlib.sha256(lowered.encode("utf-8")).hexdigest()[:12]
    cleaned = re.sub(r"[^a-z0-9]+", "_", lowered).strip("_")[:48]
    return f"{cleaned or 'repo'}_{digest}"


def prepare_repo_source(*, repo_path: str = "", repo_url: str = "", cache_root: str = "") -> dict[str, str]:
    if shutil.which("git") is None:
        raise ValueError("git is not installed in the runtime environment; live repo analysis requires git")
    if repo_path:
        resolved = Path(str(repo_path)).expanduser().resolve()
        return {"repo_path": str(resolved), "source": "local_path"}
    remote = str(repo_url or "").strip()
    if not remote:
        raise ValueError("repo_path or repo_url is required")
    cache_dir = Path(str(cache_root or Path.home() / ".synthetix_code_intel_cache")).expanduser().resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / _normalize_cache_key(remote)
    if not target.exists():
        result = subprocess.run(["git", "clone", "--depth", "200", remote, str(target)], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise ValueError((result.stderr or result.stdout or "git clone failed").strip())
    else:
        fetch = subprocess.run(["git", "-C", str(target), "fetch", "--all", "--prune"], capture_output=True, text=True, check=False)
        if fetch.returncode != 0:
            raise ValueError((fetch.stderr or fetch.stdout or "git fetch failed").strip())
    return {"repo_path": str(target), "source": "repo_url"}


def _safe_read_text(path: Path, max_bytes: int = 200_000) -> str:
    try:
        if path.stat().st_size > max_bytes:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _tracked_files(repo_path: str) -> list[str]:
    output = _run_git(repo_path, "ls-files")
    return [line.strip() for line in output.splitlines() if line.strip()]


def _git_recent_commits(repo_path: str, limit: int = 20) -> list[dict[str, Any]]:
    output = _run_git(
        repo_path,
        "log",
        f"-n{max(1, int(limit or 20))}",
        "--numstat",
        "--date=iso",
        "--format=commit%x09%H%x09%an%x09%ad%x09%s",
    )
    commits: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in output.splitlines():
        line = raw_line.rstrip("\n")
        if not line:
            continue
        if line.startswith("commit\t"):
            parts = line.split("\t", 4)
            current = {
                "sha": parts[1] if len(parts) > 1 else "",
                "author": parts[2] if len(parts) > 2 else "",
                "date": parts[3] if len(parts) > 3 else "",
                "message": parts[4] if len(parts) > 4 else "",
                "files_changed": 0,
                "additions": 0,
                "deletions": 0,
                "files": [],
            }
            commits.append(current)
            continue
        if current is None:
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added_raw, deleted_raw, _file_path = parts[0], parts[1], parts[2]
        additions = int(added_raw) if added_raw.isdigit() else 0
        deletions = int(deleted_raw) if deleted_raw.isdigit() else 0
        current["files_changed"] += 1
        current["additions"] += additions
        current["deletions"] += deletions
        current["files"].append(_file_path)
    return commits


def _git_churn(repo_path: str, limit: int = 120) -> tuple[dict[str, dict[str, int]], dict[str, Any]]:
    output = _run_git(
        repo_path,
        "log",
        f"-n{max(1, int(limit or 120))}",
        "--numstat",
        "--date=iso",
        "--format=commit%x09%H%x09%an%x09%ad",
    )
    file_metrics: dict[str, dict[str, int]] = {}
    author_set: set[str] = set()
    commit_count = 0
    total_additions = 0
    total_deletions = 0
    current_commit = False
    for raw_line in output.splitlines():
        line = raw_line.rstrip("\n")
        if not line:
            continue
        if line.startswith("commit\t"):
            parts = line.split("\t")
            commit_count += 1
            if len(parts) > 2 and parts[2].strip():
                author_set.add(parts[2].strip())
            current_commit = True
            continue
        if not current_commit:
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        file_path = parts[2].strip()
        additions = int(parts[0]) if parts[0].isdigit() else 0
        deletions = int(parts[1]) if parts[1].isdigit() else 0
        total_additions += additions
        total_deletions += deletions
        metrics = file_metrics.setdefault(file_path, {"additions": 0, "deletions": 0, "changes": 0})
        metrics["additions"] += additions
        metrics["deletions"] += deletions
        metrics["changes"] += additions + deletions
    return file_metrics, {
        "commit_window": commit_count,
        "author_count": len(author_set),
        "total_additions": total_additions,
        "total_deletions": total_deletions,
    }


def _repo_remote(repo_path: str) -> str:
    try:
        return _run_git(repo_path, "config", "--get", "remote.origin.url").strip()
    except Exception:
        return ""


def _repo_branch(repo_path: str) -> str:
    try:
        return _run_git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").strip()
    except Exception:
        return ""


def _repo_head(repo_path: str) -> str:
    try:
        return _run_git(repo_path, "rev-parse", "HEAD").strip()
    except Exception:
        return ""


def _module_rows(
    *,
    repo_path: str,
    files: list[str],
    mode: str,
    provenance_modules: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    provenance_index = {
        str(row.get("module_id") or "").strip(): row
        for row in (provenance_modules or [])
        if isinstance(row, dict) and str(row.get("module_id") or "").strip()
    }
    file_contents = {}
    for rel_path in files:
        abs_path = Path(repo_path) / rel_path
        suffix = abs_path.suffix.lower()
        if suffix in _TEXT_EXTENSIONS or not suffix:
            file_contents[rel_path] = _safe_read_text(abs_path)
    run_payload = {"run_id": "live-scan", "file_catalog": files}
    module_map: dict[str, dict[str, Any]] = {}
    for rel_path in files:
        module_id, module_name = map_file_to_module(rel_path, mode, run_payload=run_payload)
        bucket = module_map.setdefault(
            module_id,
            {
                "module_id": module_id,
                "module_name": module_name,
                "file_count": 0,
                "loc": 0,
                "complexity": 0,
                "paths": [],
            },
        )
        bucket["file_count"] += 1
        text = file_contents.get(rel_path, "")
        bucket["loc"] += len([line for line in text.splitlines() if line.strip()])
        bucket["complexity"] += len(_COMPLEXITY_PATTERN.findall(text))
        bucket["paths"].append(rel_path)
    rows: list[dict[str, Any]] = []
    for module_id, bucket in module_map.items():
        prov = provenance_index.get(module_id, {})
        rows.append(
            {
                "module_id": module_id,
                "module_name": bucket["module_name"],
                "file_count": bucket["file_count"],
                "loc": bucket["loc"],
                "complexity": bucket["complexity"],
                "ai_lines": int(prov.get("ai_lines", 0) or 0),
                "matches": int(prov.get("matches", 0) or 0),
                "categories": prov.get("categories", {}) if isinstance(prov.get("categories", {}), dict) else {},
                "top_files": prov.get("top_files", []) if isinstance(prov.get("top_files", []), list) else [],
                "paths": sorted(bucket["paths"])[:8],
            }
        )
    rows.sort(key=lambda row: (-int(row.get("ai_lines", 0) or 0), -int(row.get("loc", 0) or 0), str(row.get("module_id") or "")))
    return rows


def analyze_local_repo(
    *,
    repo_path: str,
    mode: str = "folder",
    provenance_modules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    repo_root = Path(str(repo_path or "")).expanduser().resolve()
    if not repo_root.exists() or not repo_root.is_dir():
        raise ValueError("repo_path does not exist or is not a directory")
    if not (repo_root / ".git").exists():
        raise ValueError("repo_path is not a git repository")

    tracked_files = _tracked_files(str(repo_root))
    churn_by_file, churn_summary = _git_churn(str(repo_root))
    recent_commits = _git_recent_commits(str(repo_root), limit=20)

    total_loc = 0
    total_complexity = 0
    hotspot_rows: list[dict[str, Any]] = []
    for rel_path in tracked_files:
        abs_path = repo_root / rel_path
        suffix = abs_path.suffix.lower()
        text = _safe_read_text(abs_path) if (suffix in _TEXT_EXTENSIONS or not suffix) else ""
        loc = len([line for line in text.splitlines() if line.strip()])
        complexity = len(_COMPLEXITY_PATTERN.findall(text))
        churn = int((churn_by_file.get(rel_path, {}) or {}).get("changes", 0) or 0)
        hotspot_score = churn * max(1, complexity or 1)
        total_loc += loc
        total_complexity += complexity
        hotspot_rows.append(
            {
                "file": rel_path,
                "loc": loc,
                "complexity": complexity,
                "churn": churn,
                "hotspot_score": hotspot_score,
            }
        )
    hotspot_rows.sort(key=lambda row: (-int(row["hotspot_score"]), -int(row["churn"]), -int(row["complexity"]), row["file"]))
    modules = _module_rows(repo_path=str(repo_root), files=tracked_files, mode=mode, provenance_modules=provenance_modules)
    return {
        "repo": {
            "path": str(repo_root),
            "name": repo_root.name,
            "branch": _repo_branch(str(repo_root)),
            "head_sha": _repo_head(str(repo_root)),
            "remote_url": _repo_remote(str(repo_root)),
            "tracked_files": len(tracked_files),
        },
        "overview": {
            "tracked_files": len(tracked_files),
            "total_loc": total_loc,
            "total_complexity": total_complexity,
            "recent_commit_count": int(churn_summary.get("commit_window", 0) or 0),
            "author_count": int(churn_summary.get("author_count", 0) or 0),
            "recent_additions": int(churn_summary.get("total_additions", 0) or 0),
            "recent_deletions": int(churn_summary.get("total_deletions", 0) or 0),
            "module_count": len(modules),
        },
        "modules": modules,
        "hotspots": hotspot_rows[:20],
        "commits": recent_commits,
    }
