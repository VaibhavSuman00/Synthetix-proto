from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .artifacts import run_cmd, safe_name
from .cloud_deployer import CloudDeployer


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _expires_at(ttl_hours: int) -> str:
    ttl = max(1, int(ttl_hours or 0))
    return (datetime.now(timezone.utc) + timedelta(hours=ttl)).isoformat()


def infer_preview_routes(implementation: dict[str, Any]) -> list[dict[str, str]]:
    files = implementation.get("files", []) if isinstance(implementation.get("files", []), list) else []
    routes: list[dict[str, str]] = []
    seen: set[str] = set()
    for file_spec in files:
        if not isinstance(file_spec, dict):
            continue
        rel = str(file_spec.get("path", "") or "").replace("\\", "/").strip().lstrip("/")
        if rel == "Pages/Home.cshtml":
            route = "/"
            title = "Home"
        else:
            match = re.fullmatch(r"Pages/([^/]+)/Index\.cshtml", rel)
            if not match:
                continue
            screen = str(match.group(1) or "").strip()
            if not screen:
                continue
            route = f"/ui/{screen.lower()}"
            title = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", screen).replace("_", " ").strip() or screen
        if route in seen:
            continue
        seen.add(route)
        routes.append({"route": route, "title": title, "source_path": rel})
    routes.sort(key=lambda row: row.get("route", ""))
    return routes


def build_preview_service_name(prefix: str, run_id: str, component_name: str) -> str:
    base_prefix = safe_name(prefix) or "syn-preview"
    run_token = safe_name(run_id)[:12] or "run"
    component_token = safe_name(component_name) or "component"
    composed = f"{base_prefix}-{run_token}-{component_token}"
    if len(composed) <= 63:
        return composed
    room = max(8, 63 - len(base_prefix) - len(run_token) - 2)
    component_token = component_token[:room]
    return f"{base_prefix}-{run_token}-{component_token}".rstrip("-")


class PreviewDeployer:
    def __init__(
        self,
        *,
        run_id: str,
        output_dir: str,
        platform: str,
        region: str,
        project_id: str,
        credentials: str,
        service_prefix: str,
        ttl_hours: int = 24,
    ):
        self.run_id = str(run_id or "").strip()
        self.output_dir = str(output_dir or "./preview_output").strip() or "./preview_output"
        self.platform = str(platform or "gcp").strip().lower() or "gcp"
        self.region = str(region or "").strip()
        self.project_id = str(project_id or "").strip()
        self.credentials = str(credentials or "").strip() or "env:GOOGLE_CLOUD_PROJECT"
        self.service_prefix = str(service_prefix or "syn-preview").strip() or "syn-preview"
        self.ttl_hours = max(1, int(ttl_hours or 0))

    def _cloud_config_for(self, component_name: str) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "region": self.region,
            "project_id": self.project_id,
            "credentials": self.credentials,
            "service_name": build_preview_service_name(self.service_prefix, self.run_id, component_name),
        }

    def deploy_components(self, implementations: list[dict[str, Any]]) -> dict[str, Any]:
        deployer = CloudDeployer(self.output_dir, run_id=f"{self.run_id}-preview")
        services: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        for implementation in implementations:
            if not isinstance(implementation, dict):
                continue
            component_name = str(implementation.get("component_name", "")).strip()
            if not component_name:
                continue
            config = self._cloud_config_for(component_name)
            result = deployer.deploy(implementation, config)
            routes = infer_preview_routes(implementation)
            service_url = str(result.get("url", "")).strip()
            service_entry = {
                "component_name": component_name,
                "service_name": str(config.get("service_name", "")).strip(),
                "service_url": service_url,
                "status": str(result.get("status", "failed")).strip().lower() or "failed",
                "routes": routes,
                "page_urls": [
                    {
                        **row,
                        "url": f"{service_url.rstrip('/')}{row['route']}" if service_url else "",
                    }
                    for row in routes
                ],
                "component_dir": str(result.get("component_dir", "")).strip(),
                "metadata_path": str(result.get("metadata_path", "")).strip(),
                "written_files": int(result.get("written_files", 0) or 0),
                "reason": str(result.get("reason", "")).strip(),
            }
            if service_entry["status"] == "success":
                services.append(service_entry)
            else:
                failures.append(service_entry)

        status = "ready" if services and not failures else ("partial" if services else "failed")
        return {
            "status": status,
            "requested_at": _utc_now(),
            "updated_at": _utc_now(),
            "expires_at": _expires_at(self.ttl_hours),
            "platform": self.platform,
            "project_id": self.project_id,
            "region": self.region,
            "service_prefix": self.service_prefix,
            "total_requested_components": len(
                [
                    impl
                    for impl in implementations
                    if isinstance(impl, dict) and str(impl.get("component_name", "")).strip()
                ]
            ),
            "deployed_components": len(services),
            "failed_components": len(failures),
            "services": services,
            "failures": failures,
        }

    def delete_services(self, services: list[dict[str, Any]]) -> dict[str, Any]:
        deleted: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        for item in services:
            if not isinstance(item, dict):
                continue
            service_name = str(item.get("service_name", "")).strip()
            if not service_name:
                continue
            if self.platform != "gcp":
                failures.append(
                    {
                        "service_name": service_name,
                        "reason": f"preview delete unsupported for platform `{self.platform}`",
                    }
                )
                continue
            result = run_cmd(
                [
                    "gcloud",
                    "run",
                    "services",
                    "delete",
                    service_name,
                    "--region",
                    self.region,
                    "--project",
                    self.project_id,
                    "--quiet",
                ],
                cwd=Path(self.output_dir),
                timeout_sec=300,
            )
            if str(result.get("status", "")).lower() == "pass":
                deleted.append({"service_name": service_name})
            else:
                failures.append(
                    {
                        "service_name": service_name,
                        "reason": str(result.get("stderr", "") or result.get("stdout", "")).strip()
                        or "delete failed",
                    }
                )
        status = "deleted" if deleted and not failures else ("partial" if deleted else "failed")
        return {
            "status": status,
            "updated_at": _utc_now(),
            "deleted_services": deleted,
            "failures": failures,
        }
