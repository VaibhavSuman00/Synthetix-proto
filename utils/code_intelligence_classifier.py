from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from utils.provenance.module_mapper import map_file_to_module


CODE_EXTENSIONS = {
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
}

SIGNAL_PATTERNS: dict[str, tuple[re.Pattern[str], float, float]] = {
    "defensive_normalization": (re.compile(r"str\([^)]*or\s+['\"]{0,2}['\"]{0,2}\)\.strip\(\)"), 0.05, 0.18),
    "typed_any_contracts": (re.compile(r"\b(dict|list)\[str,\s*Any\]|\bAny\b"), 0.015, 0.14),
    "schema_guards": (re.compile(r"isinstance\([^,]+,\s*(dict|list|tuple|set)\)"), 0.02, 0.16),
    "broad_exception": (re.compile(r"except\s+Exception\b"), 0.035, 0.12),
    "json_api_handlers": (re.compile(r"\bJSONResponse\b|\bjsonschema\b|return\s+\{"), 0.018, 0.12),
    "guard_clause_density": (re.compile(r"\bif\s+not\b|\bcontinue\b|\breturn\b"), 0.008, 0.12),
}

COMMENTARY_PATTERNS: dict[str, tuple[re.Pattern[str], float]] = {
    "ai_doc_style": (re.compile(r"must|should|return json|strict|fallback|demo mode", re.IGNORECASE), 0.05),
    "prompt_like_text": (re.compile(r"feature flag|tier \d|provenance|rollup|heuristic", re.IGNORECASE), 0.05),
}

COMMIT_PATTERNS: dict[str, tuple[re.Pattern[str], float]] = {
    "generic_commit_message": (re.compile(r"^(add|update|fix|improve|implement|refactor)\b", re.IGNORECASE), 0.12),
    "merge_commit": (re.compile(r"^merge\b", re.IGNORECASE), 0.04),
    "feature_language": (re.compile(r"provenance|dashboard|code intelligence|critic|integration", re.IGNORECASE), 0.08),
}


def _safe_read_text(path: Path, max_bytes: int = 300_000) -> str:
    try:
        if path.stat().st_size > max_bytes:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _file_loc(text: str) -> int:
    return len([line for line in str(text or "").splitlines() if line.strip()])


def _file_probability(path: str, text: str) -> tuple[float, list[str]]:
    suffix = Path(path).suffix.lower()
    if suffix and suffix not in CODE_EXTENSIONS:
        return 0.0, []
    loc = _file_loc(text)
    if loc <= 0:
        return 0.0, []
    probability = 0.12 if suffix in {".py", ".ts", ".tsx", ".js", ".jsx"} else 0.08
    triggered: list[str] = []
    for name, (pattern, weight, max_contrib) in SIGNAL_PATTERNS.items():
        count = len(pattern.findall(text))
        if count <= 0:
            continue
        triggered.append(name)
        probability += min(max_contrib, count * weight)
    if loc > 200 and len(triggered) >= 3:
        probability += 0.12
        triggered.append("large_structured_module")
    if loc > 80 and text.count("def ") + text.count("async def ") >= 8:
        probability += 0.08
        triggered.append("high_function_density")
    if "from __future__ import annotations" in text:
        probability += 0.05
        triggered.append("future_annotations")
    if "from typing import Any" in text or ", Any" in text:
        probability += 0.04
        triggered.append("typing_any")
    for name, (pattern, weight) in COMMENTARY_PATTERNS.items():
        if pattern.search(text):
            probability += weight
            triggered.append(name)
    probability = max(0.0, min(0.96, probability))
    return probability, sorted(set(triggered))


def _commit_probability(commit: dict[str, Any], file_index: dict[str, dict[str, Any]]) -> tuple[float, list[str], int]:
    files = [str(item).replace("\\", "/").strip() for item in commit.get("files", []) if str(item).strip()]
    additions = int(commit.get("additions", 0) or 0)
    message = str(commit.get("message") or "").strip()
    probability = 0.0
    signals: list[str] = []
    weighted_hits = 0.0
    weight_total = 0.0
    for path in files:
        file_row = file_index.get(path, {})
        file_loc = int(file_row.get("loc", 0) or 0)
        weight = max(1.0, min(40.0, file_loc / 20.0))
        weighted_hits += float(file_row.get("score_ai_probability", 0) or 0) * weight
        weight_total += weight
        if file_row.get("signals_triggered"):
            signals.extend([f"file:{signal}" for signal in file_row.get("signals_triggered", [])[:3]])
    if weight_total > 0:
        probability = weighted_hits / weight_total
    if additions > 200:
        probability += 0.08
        signals.append("large_commit")
    elif additions > 80:
        probability += 0.04
        signals.append("medium_commit")
    for name, (pattern, weight) in COMMIT_PATTERNS.items():
        if pattern.search(message):
            probability += weight
            signals.append(name)
    probability = max(0.0, min(0.96, probability))
    estimated_ai_lines = int(round(additions * probability)) if additions > 0 else 0
    return probability, sorted(set(signals)), estimated_ai_lines


def classify_repo_heuristics(
    *,
    repo_path: str,
    tracked_files: list[str],
    commits: list[dict[str, Any]],
    mode: str = "folder",
) -> dict[str, Any]:
    repo_root = Path(str(repo_path or "")).expanduser().resolve()
    files: list[dict[str, Any]] = []
    file_index: dict[str, dict[str, Any]] = {}
    module_buckets: dict[str, dict[str, Any]] = {}
    repo_signal_counts: dict[str, int] = {}
    total_loc = 0
    total_estimated_ai_lines = 0
    for rel_path in tracked_files:
        path = str(rel_path or "").replace("\\", "/").strip()
        if not path:
            continue
        text = _safe_read_text(repo_root / path)
        loc = _file_loc(text)
        score, signals = _file_probability(path, text)
        estimated_ai_lines = int(round(loc * score)) if loc > 0 else 0
        confidence = round(min(0.95, 0.42 + len(signals) * 0.06 + (0.08 if loc > 120 else 0.0)), 2) if score > 0 else 0.0
        row = {
            "file": path,
            "loc": loc,
            "score_ai_probability": round(score, 3),
            "confidence": confidence,
            "signals_triggered": signals,
            "estimated_ai_lines": estimated_ai_lines,
            "file_ai_density_pct": round(score * 100, 1),
        }
        files.append(row)
        file_index[path] = row
        total_loc += loc
        total_estimated_ai_lines += estimated_ai_lines
        module_id, module_name = map_file_to_module(path, mode, run_payload={"run_id": "heuristic", "file_catalog": tracked_files})
        bucket = module_buckets.setdefault(
            module_id,
            {
                "module_id": module_id,
                "module_name": module_name,
                "file_count": 0,
                "loc": 0,
                "estimated_ai_lines": 0,
                "signals": set(),
                "max_probability": 0.0,
            },
        )
        bucket["file_count"] += 1
        bucket["loc"] += loc
        bucket["estimated_ai_lines"] += estimated_ai_lines
        bucket["max_probability"] = max(float(bucket["max_probability"]), score)
        bucket["signals"].update(signals)
        for signal in signals:
            repo_signal_counts[signal] = repo_signal_counts.get(signal, 0) + 1
    files.sort(key=lambda row: (-float(row.get("score_ai_probability", 0) or 0), -int(row.get("estimated_ai_lines", 0) or 0), str(row.get("file") or "")))
    repo_uplift = 0.0
    if len([row for row in files if float(row.get("score_ai_probability", 0) or 0) >= 0.6]) >= max(3, len(files) // 5):
        repo_uplift += 0.12
    if repo_signal_counts.get("defensive_normalization", 0) >= 5:
        repo_uplift += 0.08
    if repo_signal_counts.get("schema_guards", 0) >= 5:
        repo_uplift += 0.06
    if repo_signal_counts.get("typed_any_contracts", 0) >= 5:
        repo_uplift += 0.06
    if repo_uplift:
        adjusted_total = 0
        for row in files:
            boosted = min(0.98, float(row.get("score_ai_probability", 0) or 0) + repo_uplift)
            row["score_ai_probability"] = round(boosted, 3)
            row["file_ai_density_pct"] = round(boosted * 100, 1)
            row["estimated_ai_lines"] = int(round(int(row.get("loc", 0) or 0) * boosted))
            adjusted_total += int(row["estimated_ai_lines"])
        total_estimated_ai_lines = adjusted_total
    modules: list[dict[str, Any]] = []
    for bucket in module_buckets.values():
        loc = int(bucket.get("loc", 0) or 0)
        est = int(bucket.get("estimated_ai_lines", 0) or 0)
        modules.append(
            {
                "module_id": bucket["module_id"],
                "module_name": bucket["module_name"],
                "file_count": int(bucket.get("file_count", 0) or 0),
                "loc": loc,
                "score_ai_probability": round(float(bucket.get("max_probability", 0) or 0), 3),
                "estimated_ai_lines": est,
                "ai_density_pct": round((est / loc) * 100, 1) if loc > 0 else 0.0,
                "signals_triggered": sorted(set(bucket.get("signals", set()))),
            }
        )
    modules.sort(key=lambda row: (-float(row.get("ai_density_pct", 0) or 0), -int(row.get("estimated_ai_lines", 0) or 0), str(row.get("module_id") or "")))
    commit_rows: list[dict[str, Any]] = []
    for commit in commits:
        if not isinstance(commit, dict):
            continue
        probability, signals, estimated_ai_lines = _commit_probability(commit, file_index)
        commit_rows.append(
            {
                "sha": str(commit.get("sha") or "").strip(),
                "message": str(commit.get("message") or "").strip(),
                "date": str(commit.get("date") or "").strip(),
                "author": str(commit.get("author") or "").strip(),
                "files_changed": int(commit.get("files_changed", 0) or 0),
                "additions": int(commit.get("additions", 0) or 0),
                "deletions": int(commit.get("deletions", 0) or 0),
                "files": [str(item).replace("\\", "/").strip() for item in commit.get("files", []) if str(item).strip()],
                "score_ai_probability": round(probability, 3),
                "confidence": round(min(0.92, 0.4 + len(signals) * 0.05), 2) if probability > 0 else 0.0,
                "signals_triggered": signals,
                "estimated_ai_lines": estimated_ai_lines,
                "commit_ai_density_pct": round(probability * 100, 1),
            }
        )
    trends = [
        {
            "sha": row.get("sha", ""),
            "label": str(row.get("sha", ""))[:7],
            "density_pct": row.get("commit_ai_density_pct", 0),
            "estimated_ai_lines": row.get("estimated_ai_lines", 0),
            "message": row.get("message", ""),
        }
        for row in commit_rows
    ]
    total_prob = sum(float(row.get("score_ai_probability", 0) or 0) for row in files)
    avg_prob = total_prob / len(files) if files else 0.0
    top_signals = [
        {"signal": signal, "count": count}
        for signal, count in sorted(repo_signal_counts.items(), key=lambda item: (-int(item[1]), item[0]))[:8]
    ]
    return {
        "summary": {
            "repo_ai_density_pct": round((total_estimated_ai_lines / total_loc) * 100, 1) if total_loc > 0 else 0.0,
            "avg_file_ai_probability_pct": round(avg_prob * 100, 1),
            "estimated_ai_lines": total_estimated_ai_lines,
            "total_repo_lines": total_loc,
            "probable_ai_files": len([row for row in files if float(row.get("score_ai_probability", 0) or 0) >= 0.55]),
            "module_count_with_ai": len([row for row in modules if float(row.get("ai_density_pct", 0) or 0) >= 15.0]),
            "confidence": round(min(0.9, 0.45 + len(top_signals) * 0.04 + (0.1 if repo_uplift > 0 else 0.0)), 2) if files else 0.0,
            "repo_uplift": round(repo_uplift, 3),
            "signals_triggered": top_signals,
        },
        "files": files[:200],
        "modules": modules,
        "commits": commit_rows,
        "trends": trends,
    }
