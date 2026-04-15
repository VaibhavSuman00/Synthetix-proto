from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from google.api_core.exceptions import AlreadyExists  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    AlreadyExists = Exception

try:
    from google.cloud import firestore  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    firestore = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_repo_id(value: str | None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "unknown"
    normalized = raw.replace("\\", "/").strip()
    normalized = normalized.removeprefix("https://").removeprefix("http://").removeprefix("git@")
    normalized = normalized.rstrip("/")
    if normalized.endswith(".git"):
        normalized = normalized[:-4]
    normalized = normalized.replace(":", "/")
    normalized = normalized.replace("/", "_")
    normalized = normalized.replace(" ", "_").lower()
    normalized = "".join(ch if (ch.isalnum() or ch in {"_", "-", "."}) else "_" for ch in normalized)
    normalized = normalized.strip("._-")
    return normalized or "unknown"


def derive_repo_id_from_event(event: dict[str, Any]) -> str:
    repo_remote = str(event.get("repo_remote") or "").strip()
    if repo_remote:
        return normalize_repo_id(repo_remote)
    return "unknown"


def derive_repo_id_from_run(run_obj: dict[str, Any]) -> str:
    repo_name = str(run_obj.get("repo") or "").strip()
    if repo_name:
        return normalize_repo_id(repo_name)
    return "unknown"


def stable_run_id(run_obj: dict[str, Any]) -> str:
    payload = "|".join(
        [
            str(run_obj.get("generated_at") or "").strip(),
            str(run_obj.get("repo") or "").strip(),
            str(run_obj.get("days_analysed") or "").strip(),
        ]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"prov_{digest}"


def _json_default(value: Any) -> Any:
    return str(value)


def _normalize_files_changed(commit: dict[str, Any], matches: list[dict[str, Any]]) -> tuple[list[str], int]:
    raw = commit.get("filesChanged", [])
    if isinstance(raw, list):
        cleaned = [str(path).replace("\\", "/").strip() for path in raw if str(path).strip()]
        return cleaned, len(cleaned)
    count = int(raw or 0) if str(raw or "").strip() else 0
    derived: list[str] = []
    seen: set[str] = set()
    for match in matches:
        if not isinstance(match, dict):
            continue
        for candidate in (
            str(match.get("file") or "").replace("\\", "/").strip(),
            str((match.get("event", {}) or {}).get("file_path") or "").replace("\\", "/").strip()
            if isinstance(match.get("event", {}), dict)
            else "",
        ):
            if candidate and candidate not in seen:
                seen.add(candidate)
                derived.append(candidate)
    return derived, count or len(derived)


def _commit_meta_payload(commit: dict[str, Any], matches: list[dict[str, Any]]) -> dict[str, Any]:
    files_changed, files_changed_count = _normalize_files_changed(commit, matches)
    return {
        "sha": str(commit.get("sha") or "").strip(),
        "author": str(commit.get("author") or "").strip(),
        "message": str(commit.get("message") or "").strip(),
        "date": str(commit.get("date") or "").strip(),
        "filesChanged": files_changed,
        "filesChangedCount": files_changed_count,
        "issueIds": [str(item).strip() for item in commit.get("issueIds", []) if str(item).strip()],
        "pr": commit.get("pr"),
        "match_count": len([row for row in matches if isinstance(row, dict)]),
        "totalAddedLines": int(commit.get("totalAddedLines", commit.get("total_added_lines", 0)) or 0),
        "aiAttributedLines": int(commit.get("aiAttributedLines", commit.get("ai_attributed_lines", 0)) or 0),
        "aiDensityPct": float(commit.get("aiDensityPct", commit.get("ai_density_pct", 0)) or 0),
    }


class LocalFileCodeIntelligenceStore:
    def __init__(self, root_dir: str):
        self.root = Path(root_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=True, default=_json_default), encoding="utf-8")
        tmp.replace(path)

    def _repo_dir(self, org_id: str, repo_id: str) -> Path:
        return self.root / "repos" / org_id / repo_id

    def insert_many(self, events: list[dict[str, Any]], org_id: str, repo_id: str) -> dict[str, int]:
        repo_dir = self._repo_dir(org_id, repo_id)
        event_dir = repo_dir / "events"
        event_dir.mkdir(parents=True, exist_ok=True)
        inserted = 0
        deduped = 0
        rejected = 0
        for event in events:
            event_id = str(event.get("event_id") or "").strip()
            if not event_id:
                rejected += 1
                continue
            path = event_dir / f"{event_id}.json"
            if path.exists():
                deduped += 1
                continue
            record = {
                **event,
                "org_id": org_id,
                "repo_id": repo_id,
                "ingested_at": _utc_now_iso(),
            }
            self._write_json(path, record)
            inserted += 1
        return {"inserted": inserted, "deduped": deduped, "rejected": rejected}

    def save_run(self, run_obj: dict[str, Any], org_id: str, repo_id: str) -> tuple[str, int]:
        run_id = str(run_obj.get("run_id") or stable_run_id(run_obj)).strip() or stable_run_id(run_obj)
        repo_dir = self._repo_dir(org_id, repo_id)
        run_dir = repo_dir / "runs" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        stored_matches = 0
        file_catalog: set[str] = set()
        commits_meta: list[dict[str, Any]] = []
        matches_dir = run_dir / "matches"
        matches_dir.mkdir(parents=True, exist_ok=True)

        commits = run_obj.get("commits", []) if isinstance(run_obj.get("commits", []), list) else []
        for commit_index, commit in enumerate(commits):
            if not isinstance(commit, dict):
                continue
            matches = commit.get("matches", []) if isinstance(commit.get("matches", []), list) else []
            commit_meta = _commit_meta_payload(commit, matches)
            file_catalog.update(commit_meta.get("filesChanged", []))
            commits_meta.append(commit_meta)
            for match_index, match in enumerate(matches):
                if not isinstance(match, dict):
                    continue
                file_path = str(match.get("file") or "").replace("\\", "/").strip()
                if file_path:
                    file_catalog.add(file_path)
                event = match.get("event", {}) if isinstance(match.get("event", {}), dict) else {}
                if str(event.get("file_path") or "").strip():
                    file_catalog.add(str(event.get("file_path")).replace("\\", "/").strip())
                match_id = f"{commit_index:04d}_{match_index:06d}"
                payload = {
                    "match_id": match_id,
                    "run_id": run_id,
                    "repo_id": repo_id,
                    "org_id": org_id,
                    "commit_sha": str(commit.get("sha") or "").strip(),
                    "file": file_path,
                    "lineOffset": match.get("lineOffset"),
                    "windowSize": match.get("windowSize"),
                    "matchType": str(match.get("matchType") or "").strip(),
                    "confidence": match.get("confidence"),
                    "category": str(match.get("category") or "").strip(),
                    "event_id": str(event.get("event_id") or "").strip(),
                    "event_file_path": str(event.get("file_path") or "").replace("\\", "/").strip(),
                    "event_timestamp": str(event.get("timestamp") or "").strip(),
                    "stored_at": _utc_now_iso(),
                }
                self._write_json(matches_dir / f"{match_id}.json", payload)
                stored_matches += 1

        run_record = {
            "run_id": run_id,
            "org_id": org_id,
            "repo_id": repo_id,
            "generated_at": str(run_obj.get("generated_at") or "").strip(),
            "repo": str(run_obj.get("repo") or "").strip(),
            "days_analysed": int(run_obj.get("days_analysed", 0) or 0),
            "summary": run_obj.get("summary", {}) if isinstance(run_obj.get("summary", {}), dict) else {},
            "commit_count": len(commits_meta),
            "stored_matches": stored_matches,
            "commits": commits_meta,
            "file_catalog": sorted(file_catalog),
            "saved_at": _utc_now_iso(),
        }
        self._write_json(run_dir / "run.json", run_record)
        return run_id, stored_matches

    def get_run(self, run_id: str, org_id: str, repo_id: str) -> dict[str, Any] | None:
        path = self._repo_dir(org_id, repo_id) / "runs" / run_id / "run.json"
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None

    def find_run(self, run_id: str, org_id: str) -> tuple[str, dict[str, Any]] | None:
        repos_root = self.root / "repos" / org_id
        if not repos_root.exists():
            return None
        for repo_dir in sorted(path for path in repos_root.iterdir() if path.is_dir()):
            payload = self.get_run(run_id, org_id, repo_dir.name)
            if isinstance(payload, dict):
                return repo_dir.name, payload
        return None

    def list_run_matches(self, run_id: str, org_id: str, repo_id: str) -> list[dict[str, Any]]:
        match_dir = self._repo_dir(org_id, repo_id) / "runs" / run_id / "matches"
        if not match_dir.exists():
            return []
        rows: list[dict[str, Any]] = []
        for path in sorted(match_dir.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                rows.append(payload)
        return rows

    def list_repo_runs(self, org_id: str, repo_id: str, limit: int = 20) -> list[dict[str, Any]]:
        run_root = self._repo_dir(org_id, repo_id) / "runs"
        if not run_root.exists():
            return []
        rows: list[dict[str, Any]] = []
        for run_dir in sorted(path for path in run_root.iterdir() if path.is_dir()):
            payload = self.get_run(run_dir.name, org_id, repo_id)
            if isinstance(payload, dict):
                rows.append(payload)
        rows.sort(key=lambda row: str(row.get("generated_at") or row.get("saved_at") or ""), reverse=True)
        return rows[: max(1, int(limit or 20))]

    def list_repo_events(self, org_id: str, repo_id: str, limit: int = 2000) -> list[dict[str, Any]]:
        event_root = self._repo_dir(org_id, repo_id) / "events"
        if not event_root.exists():
            return []
        rows: list[dict[str, Any]] = []
        for path in sorted(event_root.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                rows.append(payload)
        rows.sort(key=lambda row: str(row.get("timestamp") or row.get("ingested_at") or ""), reverse=True)
        return rows[: max(1, int(limit or 2000))]


class InMemoryCodeIntelligenceStore:
    def __init__(self):
        self.events: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.runs: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.matches: dict[tuple[str, str, str], list[dict[str, Any]]] = {}

    def insert_many(self, events: list[dict[str, Any]], org_id: str, repo_id: str) -> dict[str, int]:
        inserted = 0
        deduped = 0
        rejected = 0
        for event in events:
            event_id = str(event.get("event_id") or "").strip()
            if not event_id:
                rejected += 1
                continue
            key = (org_id, repo_id, event_id)
            if key in self.events:
                deduped += 1
                continue
            self.events[key] = {**event, "org_id": org_id, "repo_id": repo_id, "ingested_at": _utc_now_iso()}
            inserted += 1
        return {"inserted": inserted, "deduped": deduped, "rejected": rejected}

    def save_run(self, run_obj: dict[str, Any], org_id: str, repo_id: str) -> tuple[str, int]:
        run_id = str(run_obj.get("run_id") or stable_run_id(run_obj)).strip() or stable_run_id(run_obj)
        file_catalog: set[str] = set()
        commits_meta: list[dict[str, Any]] = []
        stored_matches = 0
        rows: list[dict[str, Any]] = []
        commits = run_obj.get("commits", []) if isinstance(run_obj.get("commits", []), list) else []
        for commit_index, commit in enumerate(commits):
            if not isinstance(commit, dict):
                continue
            matches = commit.get("matches", []) if isinstance(commit.get("matches", []), list) else []
            commit_meta = _commit_meta_payload(commit, matches)
            file_catalog.update(commit_meta.get("filesChanged", []))
            commits_meta.append(commit_meta)
            for match_index, match in enumerate(matches):
                if not isinstance(match, dict):
                    continue
                file_path = str(match.get("file") or "").replace("\\", "/").strip()
                if file_path:
                    file_catalog.add(file_path)
                event = match.get("event", {}) if isinstance(match.get("event", {}), dict) else {}
                if str(event.get("file_path") or "").strip():
                    file_catalog.add(str(event.get("file_path")).replace("\\", "/").strip())
                rows.append(
                    {
                        "match_id": f"{commit_index:04d}_{match_index:06d}",
                        "run_id": run_id,
                        "repo_id": repo_id,
                        "org_id": org_id,
                        "commit_sha": str(commit.get("sha") or "").strip(),
                        "file": file_path,
                        "lineOffset": match.get("lineOffset"),
                        "windowSize": match.get("windowSize"),
                        "matchType": str(match.get("matchType") or "").strip(),
                        "confidence": match.get("confidence"),
                        "category": str(match.get("category") or "").strip(),
                        "event_id": str(event.get("event_id") or "").strip(),
                        "event_file_path": str(event.get("file_path") or "").replace("\\", "/").strip(),
                        "event_timestamp": str(event.get("timestamp") or "").strip(),
                        "stored_at": _utc_now_iso(),
                    }
                )
                stored_matches += 1
        key = (org_id, repo_id, run_id)
        self.runs[key] = {
            "run_id": run_id,
            "org_id": org_id,
            "repo_id": repo_id,
            "generated_at": str(run_obj.get("generated_at") or "").strip(),
            "repo": str(run_obj.get("repo") or "").strip(),
            "days_analysed": int(run_obj.get("days_analysed", 0) or 0),
            "summary": run_obj.get("summary", {}) if isinstance(run_obj.get("summary", {}), dict) else {},
            "commit_count": len(commits_meta),
            "stored_matches": stored_matches,
            "commits": commits_meta,
            "file_catalog": sorted(file_catalog),
            "saved_at": _utc_now_iso(),
        }
        self.matches[key] = rows
        return run_id, stored_matches

    def get_run(self, run_id: str, org_id: str, repo_id: str) -> dict[str, Any] | None:
        return self.runs.get((org_id, repo_id, run_id))

    def find_run(self, run_id: str, org_id: str) -> tuple[str, dict[str, Any]] | None:
        for (stored_org, repo_id, stored_run_id), payload in self.runs.items():
            if stored_org == org_id and stored_run_id == run_id:
                return repo_id, payload
        return None

    def list_run_matches(self, run_id: str, org_id: str, repo_id: str) -> list[dict[str, Any]]:
        return list(self.matches.get((org_id, repo_id, run_id), []))

    def list_repo_runs(self, org_id: str, repo_id: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = [
            payload
            for (stored_org, stored_repo, _run_id), payload in self.runs.items()
            if stored_org == org_id and stored_repo == repo_id
        ]
        rows.sort(key=lambda row: str(row.get("generated_at") or row.get("saved_at") or ""), reverse=True)
        return rows[: max(1, int(limit or 20))]

    def list_repo_events(self, org_id: str, repo_id: str, limit: int = 2000) -> list[dict[str, Any]]:
        rows = [
            payload
            for (stored_org, stored_repo, _event_id), payload in self.events.items()
            if stored_org == org_id and stored_repo == repo_id
        ]
        rows.sort(key=lambda row: str(row.get("timestamp") or row.get("ingested_at") or ""), reverse=True)
        return rows[: max(1, int(limit or 2000))]


class FirestoreCodeIntelligenceStore:
    def __init__(self, collection: str = "provenance"):
        if firestore is None:
            raise RuntimeError("google-cloud-firestore is required for Firestore code intelligence backend")
        self.collection = str(collection or "provenance").strip() or "provenance"
        self.db = firestore.Client()

    def _repo_doc(self, org_id: str, repo_id: str):
        return (
            self.db.collection(self.collection)
            .document(org_id)
            .collection("repos")
            .document(repo_id)
        )

    def insert_many(self, events: list[dict[str, Any]], org_id: str, repo_id: str) -> dict[str, int]:
        inserted = 0
        deduped = 0
        rejected = 0
        repo_doc = self._repo_doc(org_id, repo_id)
        for event in events:
            event_id = str(event.get("event_id") or "").strip()
            if not event_id:
                rejected += 1
                continue
            payload = {
                **event,
                "org_id": org_id,
                "repo_id": repo_id,
                "ingested_at": _utc_now_iso(),
            }
            try:
                repo_doc.collection("events").document(event_id).create(payload)
                inserted += 1
            except AlreadyExists:
                deduped += 1
            except Exception:
                rejected += 1
        return {"inserted": inserted, "deduped": deduped, "rejected": rejected}

    def save_run(self, run_obj: dict[str, Any], org_id: str, repo_id: str) -> tuple[str, int]:
        run_id = str(run_obj.get("run_id") or stable_run_id(run_obj)).strip() or stable_run_id(run_obj)
        repo_doc = self._repo_doc(org_id, repo_id)
        run_doc = repo_doc.collection("runs").document(run_id)
        stored_matches = 0
        file_catalog: set[str] = set()
        commits_meta: list[dict[str, Any]] = []
        commits = run_obj.get("commits", []) if isinstance(run_obj.get("commits", []), list) else []
        for commit_index, commit in enumerate(commits):
            if not isinstance(commit, dict):
                continue
            matches = commit.get("matches", []) if isinstance(commit.get("matches", []), list) else []
            commit_meta = _commit_meta_payload(commit, matches)
            file_catalog.update(commit_meta.get("filesChanged", []))
            commits_meta.append(commit_meta)
            for match_index, match in enumerate(matches):
                if not isinstance(match, dict):
                    continue
                file_path = str(match.get("file") or "").replace("\\", "/").strip()
                if file_path:
                    file_catalog.add(file_path)
                event = match.get("event", {}) if isinstance(match.get("event", {}), dict) else {}
                if str(event.get("file_path") or "").strip():
                    file_catalog.add(str(event.get("file_path")).replace("\\", "/").strip())
                match_id = f"{commit_index:04d}_{match_index:06d}"
                run_doc.collection("matches").document(match_id).set(
                    {
                        "match_id": match_id,
                        "run_id": run_id,
                        "repo_id": repo_id,
                        "org_id": org_id,
                        "commit_sha": str(commit.get("sha") or "").strip(),
                        "file": file_path,
                        "lineOffset": match.get("lineOffset"),
                        "windowSize": match.get("windowSize"),
                        "matchType": str(match.get("matchType") or "").strip(),
                        "confidence": match.get("confidence"),
                        "category": str(match.get("category") or "").strip(),
                        "event_id": str(event.get("event_id") or "").strip(),
                        "event_file_path": str(event.get("file_path") or "").replace("\\", "/").strip(),
                        "event_timestamp": str(event.get("timestamp") or "").strip(),
                        "stored_at": _utc_now_iso(),
                    }
                )
                stored_matches += 1
        run_doc.set(
            {
                "run_id": run_id,
                "org_id": org_id,
                "repo_id": repo_id,
                "generated_at": str(run_obj.get("generated_at") or "").strip(),
                "repo": str(run_obj.get("repo") or "").strip(),
                "days_analysed": int(run_obj.get("days_analysed", 0) or 0),
                "summary": run_obj.get("summary", {}) if isinstance(run_obj.get("summary", {}), dict) else {},
                "commit_count": len(commits_meta),
                "stored_matches": stored_matches,
                "commits": commits_meta,
                "file_catalog": sorted(file_catalog),
                "saved_at": _utc_now_iso(),
            },
            merge=True,
        )
        return run_id, stored_matches

    def get_run(self, run_id: str, org_id: str, repo_id: str) -> dict[str, Any] | None:
        snap = self._repo_doc(org_id, repo_id).collection("runs").document(run_id).get()
        if not snap.exists:
            return None
        payload = snap.to_dict() or {}
        return payload if isinstance(payload, dict) else None

    def find_run(self, run_id: str, org_id: str) -> tuple[str, dict[str, Any]] | None:
        repo_snaps = self.db.collection(self.collection).document(org_id).collection("repos").stream()
        for repo_snap in repo_snaps:
            repo_id = str(repo_snap.id or "").strip()
            if not repo_id:
                continue
            payload = self.get_run(run_id, org_id, repo_id)
            if isinstance(payload, dict):
                return repo_id, payload
        return None

    def list_run_matches(self, run_id: str, org_id: str, repo_id: str) -> list[dict[str, Any]]:
        query = self._repo_doc(org_id, repo_id).collection("runs").document(run_id).collection("matches").stream()
        rows: list[dict[str, Any]] = []
        for snap in query:
            payload = snap.to_dict() or {}
            if isinstance(payload, dict):
                rows.append(payload)
        rows.sort(key=lambda row: str(row.get("match_id") or ""))
        return rows

    def list_repo_runs(self, org_id: str, repo_id: str, limit: int = 20) -> list[dict[str, Any]]:
        query = (
            self._repo_doc(org_id, repo_id)
            .collection("runs")
            .order_by("generated_at", direction=firestore.Query.DESCENDING)
            .limit(max(1, int(limit or 20)))
            .stream()
        )
        rows: list[dict[str, Any]] = []
        for snap in query:
            payload = snap.to_dict() or {}
            if isinstance(payload, dict):
                rows.append(payload)
        return rows

    def list_repo_events(self, org_id: str, repo_id: str, limit: int = 2000) -> list[dict[str, Any]]:
        query = (
            self._repo_doc(org_id, repo_id)
            .collection("events")
            .order_by("timestamp", direction=firestore.Query.DESCENDING)
            .limit(max(1, int(limit or 2000)))
            .stream()
        )
        rows: list[dict[str, Any]] = []
        for snap in query:
            payload = snap.to_dict() or {}
            if isinstance(payload, dict):
                rows.append(payload)
        return rows


def build_code_intelligence_store(root_dir: str):
    backend = str(os.getenv("CODE_INTELLIGENCE_STORE_BACKEND", "local")).strip().lower()
    if backend == "firestore":
        collection = str(os.getenv("CODE_INTELLIGENCE_FIRESTORE_COLLECTION", "provenance")).strip() or "provenance"
        return FirestoreCodeIntelligenceStore(collection=collection)
    if backend == "memory":
        return InMemoryCodeIntelligenceStore()
    return LocalFileCodeIntelligenceStore(root_dir)
