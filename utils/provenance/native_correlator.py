from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from utils.code_intelligence_live import analyze_local_repo


def _run_git(repo_path: str, *args: str) -> str:
    result = subprocess.run(["git", "-C", repo_path, *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ValueError((result.stderr or result.stdout or "git command failed").strip())
    return result.stdout


def normalize_text(text: str) -> str:
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip().replace("\t", " ") for line in raw.split("\n")]
    collapsed = [re.sub(r"[ ]{2,}", " ", line) for line in lines]
    while collapsed and not collapsed[0].strip():
        collapsed.pop(0)
    while collapsed and not collapsed[-1].strip():
        collapsed.pop()
    return "\n".join(collapsed)


def sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def ngram_jaccard(a: str, b: str, n: int = 3) -> float:
    def _ngrams(value: str) -> set[str]:
        tokens = [token for token in re.split(r"\s+", str(value or "").lower().strip()) if token]
        if len(tokens) < n:
            return {" ".join(tokens)} if tokens else set()
        return {" ".join(tokens[idx : idx + n]) for idx in range(0, len(tokens) - n + 1)}

    left = _ngrams(a)
    right = _ngrams(b)
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    intersection = len(left.intersection(right))
    union = len(left.union(right))
    return intersection / union if union else 0.0


def extract_issue_ids(message: str) -> list[str]:
    issue_ids: list[str] = []
    for match in re.finditer(r"#(\d+)", str(message or "")):
        issue_ids.append(match.group(0))
    for match in re.finditer(r"\b([A-Z][A-Z0-9]+-\d+)\b", str(message or "")):
        issue_ids.append(match.group(1))
    seen: set[str] = set()
    ordered: list[str] = []
    for value in issue_ids:
        if value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def provenance_category(score: float) -> str:
    if score >= 0.95:
        return "verbatim"
    if score >= 0.70:
        return "adapted"
    if score >= 0.40:
        return "inspired"
    return "human"


def _git_commits(repo_path: str, days: int) -> list[dict[str, Any]]:
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, int(days or 7)))).isoformat()
    output = _run_git(
        repo_path,
        "log",
        f"--since={since}",
        "--date=iso-strict",
        "--format=commit\t%H\t%an\t%ad\t%s",
    )
    rows: list[dict[str, Any]] = []
    for line in output.splitlines():
        if not line.startswith("commit\t"):
            continue
        parts = line.split("\t", 4)
        rows.append(
            {
                "sha": parts[1] if len(parts) > 1 else "",
                "author": parts[2] if len(parts) > 2 else "",
                "date": parts[3] if len(parts) > 3 else "",
                "message": parts[4] if len(parts) > 4 else "",
            }
        )
    return rows


def _git_commit_patches(repo_path: str, sha: str) -> list[dict[str, Any]]:
    output = _run_git(repo_path, "show", "--format=", "--unified=0", "--no-ext-diff", "--no-color", sha)
    patches: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in output.splitlines():
        line = raw_line.rstrip("\n")
        if line.startswith("diff --git "):
            if current is not None:
                patches.append(current)
            current = {"file": "", "added_lines": []}
            continue
        if current is None:
            continue
        if line.startswith("+++ "):
            value = line[4:].strip()
            current["file"] = value[2:] if value.startswith("b/") else value
            continue
        if line.startswith("@@") or line.startswith("--- "):
            continue
        if line.startswith("+") and not line.startswith("+++"):
            current["added_lines"].append(line[1:])
    if current is not None:
        patches.append(current)
    cleaned: list[dict[str, Any]] = []
    for row in patches:
        file_path = str(row.get("file") or "").strip()
        if not file_path or file_path == "/dev/null":
            continue
        cleaned.append(
            {
                "file": file_path.replace("\\", "/"),
                "added_lines": [str(item) for item in row.get("added_lines", [])],
            }
        )
    return cleaned


def correlate_repo(
    *,
    repo_path: str,
    repo_name: str,
    days: int,
    events: list[dict[str, Any]],
    pr_lookup: Callable[[list[str]], dict[str, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    repo_root = Path(str(repo_path or "")).expanduser().resolve()
    if not repo_root.exists():
        raise ValueError("repo_path does not exist")
    commits = _git_commits(str(repo_root), days)
    repo_scan = analyze_local_repo(repo_path=str(repo_root), mode="folder", provenance_modules=[])
    total_repo_lines = int((repo_scan.get("overview", {}) or {}).get("total_loc", 0) or 0)

    raw_hash_map: dict[str, dict[str, Any]] = {}
    norm_hash_map: dict[str, dict[str, Any]] = {}
    snippets: list[tuple[dict[str, Any], str]] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        raw_hash = str(event.get("snippet_hash_raw") or "").strip()
        norm_hash = str(event.get("snippet_hash_normalized") or "").strip()
        if raw_hash:
            raw_hash_map.setdefault(raw_hash, event)
        if norm_hash:
            norm_hash_map.setdefault(norm_hash, event)
        snippet = str(event.get("snippet_content") or "").strip()
        if snippet:
            snippets.append((event, snippet))

    results: list[dict[str, Any]] = []
    matched_event_ids: set[str] = set()
    similarity_scores: list[float] = []
    total_added_lines = 0
    matched_lines = 0
    merged_prs = 0
    all_issue_ids: set[str] = set()
    commits_with_issues = 0
    merged_pr_numbers: set[str] = set()

    pr_index = pr_lookup([str(row.get("sha") or "").strip() for row in commits]) if pr_lookup else {}
    if not isinstance(pr_index, dict):
        pr_index = {}

    for commit in commits:
        sha = str(commit.get("sha") or "").strip()
        patches = _git_commit_patches(str(repo_root), sha)
        commit_matches: list[dict[str, Any]] = []
        issue_ids = extract_issue_ids(str(commit.get("message") or ""))
        if issue_ids:
            commits_with_issues += 1
            all_issue_ids.update(issue_ids)
        commit_added_lines = 0
        commit_matched_lines = 0
        for patch in patches:
            added_lines = [str(line) for line in patch.get("added_lines", [])]
            if not added_lines:
                continue
            total_added_lines += len(added_lines)
            commit_added_lines += len(added_lines)
            matched_in_file: set[str] = set()
            window_sizes = []
            for size in (len(added_lines), 10, 5, 3, 1):
                if 0 < size <= len(added_lines) and size not in window_sizes:
                    window_sizes.append(size)
            for window_size in window_sizes:
                for offset in range(0, len(added_lines) - window_size + 1):
                    window = "\n".join(added_lines[offset : offset + window_size])
                    raw_hash = sha256_text(window)
                    norm_hash = sha256_text(normalize_text(window))
                    exact_event = raw_hash_map.get(raw_hash)
                    matched_event = exact_event or norm_hash_map.get(norm_hash)
                    confidence = 1.0 if exact_event else 0.85
                    match_type = "exact" if exact_event else "normalized"
                    if matched_event is None and window_size >= 3 and snippets:
                        best_event = None
                        best_score = 0.0
                        for event, snippet in snippets:
                            score = ngram_jaccard(window, snippet)
                            if score >= 0.4 and score > best_score:
                                best_event = event
                                best_score = score
                        if best_event is not None:
                            matched_event = best_event
                            confidence = best_score
                            match_type = "semantic"
                    if matched_event is None:
                        continue
                    event_id = str(matched_event.get("event_id") or "").strip()
                    if not event_id or event_id in matched_in_file:
                        continue
                    matched_in_file.add(event_id)
                    matched_event_ids.add(event_id)
                    matched_lines += window_size
                    commit_matched_lines += window_size
                    similarity_scores.append(confidence)
                    commit_matches.append(
                        {
                            "event": matched_event,
                            "file": str(patch.get("file") or "").strip(),
                            "lineOffset": offset,
                            "windowSize": window_size,
                            "matchType": match_type,
                            "confidence": round(confidence, 4),
                            "category": provenance_category(confidence),
                            "total_added_lines": len(added_lines),
                        }
                    )
        results.append(
            {
                "sha": sha,
                "author": str(commit.get("author") or "").strip(),
                "message": str(commit.get("message") or "").strip(),
                "date": str(commit.get("date") or "").strip(),
                "filesChanged": len(patches),
                "issueIds": issue_ids,
                "pr": pr_index.get(sha) if isinstance(pr_index.get(sha), dict) else None,
                "totalAddedLines": commit_added_lines,
                "aiAttributedLines": commit_matched_lines,
                "aiDensityPct": round((commit_matched_lines / commit_added_lines) * 100, 1) if commit_added_lines else 0.0,
                "matches": commit_matches,
            }
        )

    total_events = len([row for row in events if isinstance(row, dict)])
    matched_events = len(matched_event_ids)
    discarded_events = max(0, total_events - matched_events)
    survival_rate = round((matched_events / total_events) * 100, 1) if total_events else 0.0
    discard_rate = round((discarded_events / total_events) * 100, 1) if total_events else 0.0
    ai_density = round((matched_lines / total_added_lines) * 100, 1) if total_added_lines else 0.0
    mod_index = round(sum(similarity_scores) / len(similarity_scores), 3) if similarity_scores else 0.0
    repo_footprint = round((matched_lines / total_repo_lines) * 100, 2) if total_repo_lines else 0.0
    categories = {"verbatim": 0, "adapted": 0, "inspired": 0}
    for commit in results:
        pr = commit.get("pr", {}) if isinstance(commit.get("pr", {}), dict) else {}
        if str(pr.get("merged_at") or "").strip():
            pr_number = str(pr.get("number") or "").strip() or str(commit.get("sha") or "").strip()
            if pr_number not in merged_pr_numbers:
                merged_pr_numbers.add(pr_number)
                merged_prs += 1
        for match in commit.get("matches", []):
            category = str(match.get("category") or "").strip().lower()
            if category in categories:
                categories[category] += 1

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo": repo_name,
        "days_analysed": int(days or 7),
        "summary": {
            "total_events": total_events,
            "matched_events": matched_events,
            "discarded_events": discarded_events,
            "survival_rate_pct": survival_rate,
            "discard_rate_pct": discard_rate,
            "commits_analysed": len(commits),
            "total_added_lines": total_added_lines,
            "ai_attributed_lines": matched_lines,
            "ai_density_pct": ai_density,
            "modification_index": mod_index,
            "repo_ai_footprint_pct": repo_footprint,
            "total_repo_lines": total_repo_lines,
            "categories": categories,
            "merged_prs": merged_prs,
            "issue_ids_found": sorted(all_issue_ids),
            "commits_with_issues": commits_with_issues,
        },
        "commits": results,
    }
