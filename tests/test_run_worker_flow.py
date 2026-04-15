import asyncio
import json
import unittest
import zipfile
from io import BytesIO
from unittest.mock import Mock
from unittest.mock import patch

from utils.llm import LLMProvider, PipelineConfig
from utils.context_vault import context_gate_issues
from web.server import (
    DEVELOPER_STAGE_INDEX,
    DEVELOPER_STAGE_NUM,
    PipelineRunManager,
    RunRecord,
    _enqueue_run_worker_task,
    api_create_preview_deployment,
    api_delete_preview_deployment,
    api_download_developer_output,
    api_get_developer_output_preview,
    api_get_preview_deployment,
    api_download_ui_scaffold_output,
    api_view_developer_output_preview_source,
    api_internal_run_worker,
)


async def _collect_stream_body(response):
    chunks = []
    async for chunk in response.body_iterator:
        chunks.append(chunk)
    return chunks


class RunWorkerFlowTest(unittest.TestCase):
    class _ImmediateThread:
        def __init__(self, *, target=None, args=(), daemon=None, name=None):
            self._target = target
            self._args = args

        def start(self):
            if self._target:
                self._target(*self._args)

    def test_resume_thread_prefers_direct_worker_dispatch_with_force_resume(self):
        store = Mock()
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_resume_thread",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="running",
        )

        with patch("web.server.threading.Thread", self._ImmediateThread), patch(
            "web.server._dispatch_worker_direct", return_value=True
        ) as dispatch, patch("web.server._enqueue_run_worker_task") as enqueue, patch.object(
            manager, "_execute_run"
        ) as execute:
            manager._resume_thread(record)

        dispatch.assert_called_once_with("run_resume_thread", force_resume=True)
        enqueue.assert_not_called()
        execute.assert_not_called()

    def test_launch_deferred_run_force_resume_executes_running_run(self):
        store = Mock()
        store.load_run.return_value = {
            "pipeline_status": "running",
            "pipeline_state": {"stage_agent_ids": {"1": "analyst-modernization"}},
            "stage_status": {"1": "running"},
            "saved_at": "2026-03-14T00:00:00+00:00",
        }
        store.load_meta.return_value = {"updated_at": "2026-03-16T00:00:00+00:00"}
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_force_resume",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="running",
            pipeline_state={"stage_agent_ids": {"1": "analyst-modernization"}},
        )

        with patch.object(manager, "_get_record", return_value=record), patch.object(
            manager, "_persist"
        ) as persist, patch.object(manager, "_execute_run") as execute:
            result = manager.launch_deferred_run("run_force_resume", force_resume=True)

        self.assertTrue(result["ok"])
        self.assertTrue(result.get("resumed"))
        persist.assert_called()
        execute.assert_called_once_with("run_force_resume")

    def test_launch_deferred_run_force_resume_refreshes_stale_waiting_approval_record(self):
        store = Mock()
        store.load_run.return_value = {
            "pipeline_status": "running",
            "pipeline_state": {"stage_agent_ids": {"1": "analyst-modernization"}, "pending_approval": None},
            "stage_status": {"1": "running"},
            "saved_at": "2026-03-16T00:00:00+00:00",
        }
        store.load_meta.return_value = {"updated_at": "2026-03-16T00:00:00+00:00"}
        manager = PipelineRunManager(store)
        stale = RunRecord(
            run_id="run_stale_resume",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="running",
            pending_approval={"type": "developer_plan", "stage": DEVELOPER_STAGE_NUM},
            pipeline_state={"stage_agent_ids": {"1": "analyst-modernization"}, "pending_approval": {"type": "developer_plan", "stage": DEVELOPER_STAGE_NUM}},
        )
        fresh = RunRecord(
            run_id="run_stale_resume",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="running",
            pending_approval=None,
            pipeline_state={"stage_agent_ids": {"1": "analyst-modernization"}, "pending_approval": None},
        )
        manager._records["run_stale_resume"] = stale

        with patch.object(manager, "_hydrate_record", return_value=fresh) as hydrate, patch.object(
            manager, "_persist"
        ) as persist, patch.object(manager, "_execute_run") as execute:
            result = manager.launch_deferred_run("run_stale_resume", force_resume=True)

        self.assertTrue(result["ok"])
        self.assertTrue(result.get("resumed"))
        hydrate.assert_called_once_with("run_stale_resume")
        persist.assert_called()
        execute.assert_called_once_with("run_stale_resume")

    def test_launch_deferred_run_keeps_waiting_approval_runs_stable(self):
        store = Mock()
        store.load_run.return_value = {
            "pipeline_status": "waiting_approval",
            "pipeline_state": {
                "pending_approval": {
                    "type": "developer_plan",
                    "stage": DEVELOPER_STAGE_NUM,
                    "message": "Review developer plan and approve with selected options.",
                }
            },
            "stage_status": {"1": "success", "2": "success", str(DEVELOPER_STAGE_NUM): "waiting_approval"},
            "saved_at": "2026-03-14T00:00:00+00:00",
        }
        store.finalize_run = Mock()
        manager = PipelineRunManager(store)

        result = manager.launch_deferred_run("run_waiting")

        self.assertEqual(result, {"ok": True, "status": "waiting_approval", "run_id": "run_waiting"})
        store.finalize_run.assert_not_called()

    def test_launch_deferred_run_recovers_missing_developer_plan_pending_approval(self):
        store = Mock()
        store.load_run.return_value = {
            "pipeline_status": "waiting_approval",
            "pipeline_state": {
                "developer_plan": {"options": {"split_strategy": ["domain-driven"]}},
                "developer_plan_approved": False,
                "current_stage": DEVELOPER_STAGE_NUM,
            },
            "stage_status": {"1": "success", "2": "success", str(DEVELOPER_STAGE_NUM): "waiting_approval"},
            "saved_at": "2026-03-16T00:00:00+00:00",
        }
        store.load_meta.return_value = {
            "config": {"provider": "openai", "model": "gpt-4o"},
            "updated_at": "2026-03-16T00:00:00+00:00",
        }
        store.finalize_run = Mock()
        manager = PipelineRunManager(store)

        with patch(
            "web.server.SETTINGS_STORE.resolve_llm_credentials",
            return_value={"api_key": "test-key", "model": "gpt-4o"},
        ):
            result = manager.launch_deferred_run("run_waiting_recover")

        self.assertEqual(result, {"ok": True, "status": "waiting_approval", "run_id": "run_waiting_recover"})
        store.finalize_run.assert_called()
        persisted_state = store.finalize_run.call_args.kwargs["pipeline_state"]
        self.assertEqual(persisted_state["pending_approval"]["type"], "developer_plan")
        self.assertEqual(persisted_state["pending_approval"]["stage"], DEVELOPER_STAGE_NUM)

    def test_rerun_stage_preserves_collaboration_state_from_current_run(self):
        store = Mock()
        store.load_stage_snapshot.return_value = {
            "pipeline_state": {
                "stage_agent_ids": {"1": "analyst-modernization", "2": "architect-modernization"},
                "analyst_output": {"summary": "old"},
            },
            "stage_status": {"1": "success"},
        }
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_rerun_preserve",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 banking app",
            status="waiting_approval",
            stage_status={1: "success", 2: "waiting_approval"},
            pipeline_state={
                "stage_agent_ids": {"1": "analyst-modernization", "2": "architect-modernization"},
                "architect_output": {"summary": "latest architect output"},
                "agent_results": [
                    {"stage": 2, "summary": "Architect stage ready", "output": {"summary": "latest architect output"}}
                ],
                "global_directives": [{"stage": 2, "text": "Address service boundary gaps.", "status": "active"}],
                "agent_collaboration": {
                    "2": {
                        "directives": [{"text": "Address service boundary gaps.", "status": "active"}],
                        "critiques": [{"critiqueId": "crit-1"}],
                    }
                },
            },
        )

        with patch.object(manager, "_hydrate_record", return_value=record), patch.object(
            manager, "_persist"
        ), patch.object(manager, "_resume_thread") as resume_thread:
            result = manager.rerun_stage("run_rerun_preserve", 2)

        self.assertTrue(result["ok"])
        self.assertEqual(record.pipeline_state["global_directives"][0]["text"], "Address service boundary gaps.")
        self.assertEqual(record.pipeline_state["agent_collaboration"]["2"]["directives"][0]["text"], "Address service boundary gaps.")
        self.assertEqual(record.pipeline_state["agent_collaboration"]["2"]["critiques"][0]["critiqueId"], "crit-1")
        self.assertEqual(record.pipeline_state["rerun_context"]["2"]["baseline_output"]["summary"], "latest architect output")
        self.assertEqual(record.pipeline_state["rerun_context"]["2"]["latest_critique_id"], "crit-1")
        resume_thread.assert_called_once()

    def test_rerun_stage_preserves_approved_developer_plan_for_stage_four(self):
        store = Mock()
        store.load_stage_snapshot.return_value = {
            "pipeline_state": {
                "stage_agent_ids": {
                    "1": "analyst-modernization",
                    "2": "planning-modernization",
                    "3": "architect-modernization",
                    "4": "ui-scaffold-modernization",
                    "5": "ui-developer-modernization",
                },
                "architect_output": {"summary": "baseline architect output"},
            },
            "stage_status": {"1": "success", "2": "success", "3": "success"},
        }
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_rerun_keep_dev_plan",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 banking app",
            status="completed",
            stage_status={1: "success", 2: "success", 3: "success", 4: "success", 5: "success"},
            pipeline_state={
                "stage_agent_ids": {
                    "1": "analyst-modernization",
                    "2": "planning-modernization",
                    "3": "architect-modernization",
                    "4": "ui-scaffold-modernization",
                    "5": "ui-developer-modernization",
                },
                "developer_plan": {"options": {"split_strategy": ["domain-driven"]}},
                "developer_choices": {"split_strategy": "domain-driven", "microservices_count": 6},
                "developer_plan_approved": True,
                "developer_output": {"generated_components": ["TransactionService"]},
            },
        )

        with patch.object(manager, "_hydrate_record", return_value=record), patch.object(
            manager, "_persist"
        ), patch.object(manager, "_resume_thread") as resume_thread:
            result = manager.rerun_stage("run_rerun_keep_dev_plan", 4)

        self.assertTrue(result["ok"])
        self.assertTrue(record.pipeline_state["developer_plan_approved"])
        self.assertEqual(
            record.pipeline_state["developer_choices"]["split_strategy"],
            "domain-driven",
        )
        self.assertEqual(
            record.pipeline_state["developer_plan"]["options"]["split_strategy"],
            ["domain-driven"],
        )
        resume_thread.assert_called_once()

    def test_rerun_stage_forces_fresh_resume_even_with_stale_thread_handle(self):
        store = Mock()
        store.load_stage_snapshot.return_value = {
            "pipeline_state": {
                "stage_agent_ids": {
                    "1": "analyst-modernization",
                    "2": "architect-modernization",
                    "3": "ui-scaffold-modernization",
                    "4": "developer-modernization",
                },
                "architect_output": {"summary": "ready"},
            },
            "stage_status": {"1": "success", "2": "success", "3": "success"},
        }
        manager = PipelineRunManager(store)
        stale_thread = Mock()
        stale_thread.is_alive.return_value = True
        record = RunRecord(
            run_id="run_rerun_stage4",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 banking app",
            status="paused",
            current_stage=3,
            next_stage_idx=3,
            stage_status={1: "success", 2: "success", 3: "success", 4: "pending"},
            pipeline_state={
                "stage_agent_ids": {
                    "1": "analyst-modernization",
                    "2": "architect-modernization",
                    "3": "ui-scaffold-modernization",
                    "4": "developer-modernization",
                },
            },
            thread=stale_thread,
        )

        with patch.object(manager, "_hydrate_record", return_value=record), patch.object(
            manager, "_persist"
        ), patch.object(manager, "_resume_thread") as resume_thread:
            result = manager.rerun_stage("run_rerun_stage4", 4)

        self.assertTrue(result["ok"])
        self.assertIsNone(record.thread)
        self.assertEqual(record.current_stage, 3)
        self.assertEqual(record.next_stage_idx, 3)
        resume_thread.assert_called_once_with(record)
    def test_internal_worker_endpoint_schedules_background_launch(self):
        class _Request:
            headers = {}

            async def body(self):
                return b'{"run_id":"run_async"}'

        with patch("web.server.RUN_WORKER_TOKEN", ""), patch("web.server.threading.Thread", self._ImmediateThread), patch.object(
            PipelineRunManager, "launch_deferred_run", return_value={"ok": True, "status": "running", "run_id": "run_async"}
        ) as launch:
            response = asyncio.run(api_internal_run_worker(_Request()))

        self.assertEqual(response.status_code, 202)
        self.assertIn(b'"status":"accepted"', response.body)
        launch.assert_called_once_with("run_async", force_resume=False)

    def test_internal_worker_endpoint_forwards_force_resume(self):
        class _Request:
            headers = {}

            async def body(self):
                return b'{"run_id":"run_resume","force_resume":true}'

        with patch("web.server.RUN_WORKER_TOKEN", ""), patch("web.server.threading.Thread", self._ImmediateThread), patch.object(
            PipelineRunManager,
            "launch_deferred_run",
            return_value={"ok": True, "status": "running", "run_id": "run_resume"},
        ) as launch:
            response = asyncio.run(api_internal_run_worker(_Request()))

        self.assertEqual(response.status_code, 202)
        launch.assert_called_once_with("run_resume", force_resume=True)

    def test_internal_worker_endpoint_logs_request_and_result(self):
        class _Request:
            headers = {}

            async def body(self):
                return b'{"run_id":"run_trace","force_resume":true}'

        with patch("web.server.RUN_WORKER_TOKEN", ""), patch("web.server.threading.Thread", self._ImmediateThread), patch.object(
            PipelineRunManager,
            "launch_deferred_run",
            return_value={"ok": True, "status": "completed", "run_id": "run_trace", "resumed": True},
        ), patch("web.server._append_persisted_run_log") as append_log:
            response = asyncio.run(api_internal_run_worker(_Request()))

        self.assertEqual(response.status_code, 202)
        self.assertEqual(append_log.call_count, 2)
        self.assertIn("force_resume=true", append_log.call_args_list[0].args[1])
        self.assertIn("status=completed", append_log.call_args_list[1].args[1])

    def test_enqueue_run_worker_task_uses_direct_dispatch_when_cloud_tasks_unavailable(self):
        with patch("web.server.tasks_v2", None), patch("web.server.RUN_TASK_QUEUE_PATH", "projects/demo/locations/us-central1/queues/q"), patch(
            "web.server.RUN_WORKER_URL", "https://worker.example/internal/run-worker"
        ), patch("web.server.threading.Thread", self._ImmediateThread), patch(
            "web.server._dispatch_worker_direct", return_value=True
        ) as dispatch, patch("web.server._local_worker_fallback", return_value=True) as local_fallback:
            ok, warning = _enqueue_run_worker_task("run_async")

        self.assertTrue(ok)
        self.assertIn("direct worker dispatch", warning)
        dispatch.assert_called_once_with("run_async", False)
        local_fallback.assert_not_called()

    def test_enqueue_run_worker_task_falls_back_to_direct_dispatch_when_create_task_fails(self):
        class _FailingTasks:
            class HttpMethod:
                POST = "POST"

            class CloudTasksClient:
                def create_task(self, *args, **kwargs):
                    raise RuntimeError("boom")

        with patch("web.server.tasks_v2", _FailingTasks), patch(
            "web.server.RUN_TASK_QUEUE_PATH", "projects/demo/locations/us-central1/queues/q"
        ), patch("web.server.RUN_WORKER_URL", "https://worker.example/internal/run-worker"), patch(
            "web.server.threading.Thread", self._ImmediateThread
        ), patch("web.server._dispatch_worker_direct", return_value=True) as dispatch, patch(
            "web.server._local_worker_fallback", return_value=True
        ) as local_fallback:
            ok, warning = _enqueue_run_worker_task("run_async")

        self.assertTrue(ok)
        self.assertIn("direct worker dispatch", warning)
        dispatch.assert_called_once_with("run_async", False)
        local_fallback.assert_not_called()

    def test_download_developer_output_streams_zip_archive(self):
        class _Request:
            path_params = {"run_id": "run_zip"}

        run_payload = {
            "pipeline_state": {
                "developer_output": {
                    "total_components": 1,
                    "total_files": 2,
                    "total_loc": 10,
                    "execution": {"generated_at": "2026-03-16T00:00:00Z"},
                    "implementations": [
                        {
                            "component_name": "AuthenticationService",
                            "files": [
                                {"path": "Program.cs", "code": "var app = WebApplication.Create();"},
                                {"path": "README.md", "code": "# Auth"},
                            ],
                        }
                    ],
                }
            }
        }

        with patch("web.server.MANAGER.get_run", return_value=run_payload):
            response = asyncio.run(api_download_developer_output(_Request()))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.media_type, "application/zip")
        body = b"".join(asyncio.run(_collect_stream_body(response)))
        with zipfile.ZipFile(BytesIO(body), "r") as archive:
            names = sorted(archive.namelist())
            self.assertIn("manifest.json", names)
            self.assertIn("generated_code/authenticationservice/program.cs", names)
            self.assertIn("generated_code/authenticationservice/readme.md", names)

    def test_download_ui_scaffold_output_streams_zip_archive(self):
        class _Request:
            path_params = {"run_id": "run_ui_zip"}

        run_payload = {
            "pipeline_state": {
                "ui_scaffold_output": {
                    "total_components": 1,
                    "total_files": 2,
                    "total_loc": 10,
                    "execution": {"generated_at": "2026-03-19T00:00:00Z"},
                    "implementations": [
                        {
                            "component_name": "CustomerPortal",
                            "files": [
                                {"path": "Pages/Frmcustomer/Index.cshtml", "code": "<!-- UI_SCAFFOLD -->"},
                                {"path": "Scaffolds/frmcustomer.ui_scaffold_package.json", "code": "{\"artifact_type\":\"ui_scaffold_package_v1\"}"},
                            ],
                        }
                    ],
                }
            }
        }

        with patch("web.server.MANAGER.get_run", return_value=run_payload):
            response = asyncio.run(api_download_ui_scaffold_output(_Request()))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.media_type, "application/zip")
        body = b"".join(asyncio.run(_collect_stream_body(response)))
        with zipfile.ZipFile(BytesIO(body), "r") as archive:
            names = sorted(archive.namelist())
            self.assertIn("manifest.json", names)
            self.assertIn("ui_scaffolds/customerportal/pages/frmcustomer/index.cshtml", names)
            self.assertIn("ui_scaffolds/customerportal/scaffolds/frmcustomer.ui_scaffold_package.json", names)

    def test_developer_output_preview_lists_components_and_routes(self):
        class _Request:
            path_params = {"run_id": "run_preview"}

        run_payload = {
            "pipeline_state": {
                "developer_output": {
                    "total_components": 2,
                    "total_files": 4,
                    "total_loc": 42,
                    "execution": {"generated_at": "2026-03-20T20:36:03Z"},
                    "implementations": [
                        {
                            "component_name": "AuthenticationService",
                            "files": [
                                {"path": "Pages/Home.cshtml", "code": "<h1>Home</h1>", "lines_of_code": 4},
                                {
                                    "path": "Pages/FrmLogin1/Index.cshtml",
                                    "code": "<form></form>",
                                    "lines_of_code": 12,
                                },
                            ],
                        },
                        {
                            "component_name": "TransactionService",
                            "files": [
                                {
                                    "path": "Pages/Frmdeposit/Index.cshtml",
                                    "code": "<form></form>",
                                    "lines_of_code": 20,
                                },
                                {"path": "Program.cs", "code": "var builder = WebApplication.CreateBuilder(args);", "lines_of_code": 6},
                            ],
                        },
                    ],
                }
            }
        }

        with patch("web.server.MANAGER.get_run", return_value=run_payload):
            response = asyncio.run(api_get_developer_output_preview(_Request()))

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.body.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["total_components"], 2)
        component_names = {row["component_name"] for row in payload["components"]}
        self.assertIn("AuthenticationService", component_names)
        self.assertIn("TransactionService", component_names)
        all_routes = {
            route["route"]
            for component in payload["components"]
            for route in component.get("routes", [])
        }
        self.assertIn("/", all_routes)
        self.assertIn("/ui/frmlogin1", all_routes)
        self.assertIn("/ui/frmdeposit", all_routes)
        self.assertIn("/runs/run_preview/developer-preview", payload["html_preview_url"])

    def test_developer_output_preview_source_renders_generated_file(self):
        class _Request:
            path_params = {"run_id": "run_preview"}
            query_params = {"component": "transactionservice", "path": "Pages/Frmdeposit/Index.cshtml"}

        run_payload = {
            "pipeline_state": {
                "developer_output": {
                    "implementations": [
                        {
                            "component_name": "TransactionService",
                            "files": [
                                {
                                    "path": "Pages/Frmdeposit/Index.cshtml",
                                    "code": "<form method=\"post\"></form>",
                                    "lines_of_code": 5,
                                }
                            ],
                        }
                    ]
                }
            }
        }

        with patch("web.server.MANAGER.get_run", return_value=run_payload):
            response = asyncio.run(api_view_developer_output_preview_source(_Request()))

        self.assertEqual(response.status_code, 200)
        body = response.body.decode("utf-8")
        self.assertIn("TransactionService", body)
        self.assertIn("Pages/Frmdeposit/Index.cshtml", body)
        self.assertIn("&lt;form method=&quot;post&quot;&gt;&lt;/form&gt;", body)

    def test_create_preview_deployment_persists_ready_state(self):
        class _Request:
            path_params = {"run_id": "run_preview_deploy"}

            async def body(self):
                return b'{"components":["TransactionService"]}'

        record = RunRecord(
            run_id="run_preview_deploy",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            pipeline_state={
                "developer_output": {
                    "implementations": [
                        {
                            "component_name": "TransactionService",
                            "language": "C#",
                            "files": [{"path": "Pages/Frmdeposit/Index.cshtml", "code": "<form></form>"}],
                        }
                    ]
                }
            },
            cloud_config={"platform": "gcp", "region": "us-central1", "project_id": "arcmason"},
        )

        with patch("web.server.MANAGER._hydrate_record", return_value=record), patch(
            "web.server.MANAGER._get_record", return_value=record
        ), patch("web.server.MANAGER._persist"), patch(
            "web.server.MANAGER._append_log"
        ), patch(
            "web.server.PreviewDeployer.deploy_components",
            return_value={
                "status": "ready",
                "requested_at": "2026-03-22T00:00:00+00:00",
                "updated_at": "2026-03-22T00:00:00+00:00",
                "expires_at": "2026-03-23T00:00:00+00:00",
                "platform": "gcp",
                "project_id": "arcmason",
                "region": "us-central1",
                "service_prefix": "syn-preview",
                "total_requested_components": 1,
                "deployed_components": 1,
                "failed_components": 0,
                "services": [
                    {
                        "component_name": "TransactionService",
                        "service_name": "syn-preview-run-preview-transactionservice",
                        "service_url": "https://preview.example",
                        "routes": [{"route": "/ui/frmdeposit", "title": "Frmdeposit", "source_path": "Pages/Frmdeposit/Index.cshtml"}],
                        "page_urls": [{"route": "/ui/frmdeposit", "url": "https://preview.example/ui/frmdeposit"}],
                    }
                ],
                "failures": [],
            },
        ):
            response = asyncio.run(api_create_preview_deployment(_Request()))

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.body.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["preview_deployments"]["status"], "ready")
        self.assertEqual(record.pipeline_state["preview_deployments"]["services"][0]["component_name"], "TransactionService")

    def test_get_preview_deployment_returns_state(self):
        class _Request:
            path_params = {"run_id": "run_preview_deploy"}

        run_payload = {
            "pipeline_state": {
                "preview_deployments": {
                    "status": "ready",
                    "services": [{"component_name": "TransactionService", "service_url": "https://preview.example"}],
                }
            }
        }

        with patch("web.server.MANAGER.get_run", return_value=run_payload):
            response = asyncio.run(api_get_preview_deployment(_Request()))

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.body.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["preview_deployments"]["status"], "ready")

    def test_delete_preview_deployment_marks_deleted_state(self):
        class _Request:
            path_params = {"run_id": "run_preview_deploy"}

        record = RunRecord(
            run_id="run_preview_deploy",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            pipeline_state={
                "preview_deployments": {
                    "status": "ready",
                    "ttl_hours": 24,
                    "services": [{"service_name": "syn-preview-run-preview-transactionservice"}],
                }
            },
            cloud_config={"platform": "gcp", "region": "us-central1", "project_id": "arcmason"},
        )

        with patch("web.server.MANAGER._hydrate_record", return_value=record), patch(
            "web.server.MANAGER._get_record", return_value=record
        ), patch("web.server.MANAGER._persist"), patch(
            "web.server.MANAGER._append_log"
        ), patch(
            "web.server.PreviewDeployer.delete_services",
            return_value={"status": "deleted", "updated_at": "2026-03-22T00:00:00+00:00", "deleted_services": [{"service_name": "syn-preview-run-preview-transactionservice"}], "failures": []},
        ):
            response = asyncio.run(api_delete_preview_deployment(_Request()))

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.body.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["preview_deployments"]["status"], "deleted")

    def test_execute_run_completes_immediately_after_last_active_stage(self):
        store = Mock()
        store.finalize_run = Mock()
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_complete_after_developer",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="running",
            current_stage=DEVELOPER_STAGE_NUM,
            next_stage_idx=DEVELOPER_STAGE_INDEX,
            stage_status={
                1: "success",
                2: "success",
                3: "success",
                4: "success",
                5: "pending",
                6: "skipped_team",
                7: "skipped_team",
                8: "skipped_team",
                9: "skipped_team",
                10: "skipped_team",
            },
            pipeline_state={
                "sil_ready": True,
                "stage_agent_ids": {
                    "1": "analyst-modernization",
                    "2": "planning-modernization",
                    "3": "architect-modernization",
                    "4": "ui-scaffold-modernization",
                    "5": "developer-modernization",
                },
                "developer_plan_approved": True,
                "developer_plan": {
                    "proposed_components": [
                        {"name": "AuthenticationService", "service": "AuthenticationService"}
                    ]
                },
                "agent_results": [],
            },
        )
        manager._records[record.run_id] = record

        with patch("web.server.run_single_stage") as run_stage, patch(
            "web.server.context_gate_issues", return_value=[]
        ), patch(
            "web.server._discover_review_state",
            return_value={"overall_status": "PASS", "unresolved_blocking": [], "checks": []},
        ), patch.object(
            manager, "_ensure_repo_scan_legacy_code", return_value=True
        ), patch.object(manager, "_attempt_github_export") as export:
            run_stage.return_value = {
                **record.pipeline_state,
                "agent_results": [
                    {
                        "agent_name": "Developer Agent",
                        "status": "success",
                        "summary": "Generated code.",
                        "output": {"execution": {}, "implementations": [], "total_files": 0, "total_loc": 0},
                        "tokens_used": 0,
                        "latency_ms": 0.0,
                        "logs": [],
                    }
                ],
            }

            manager._execute_run(record.run_id)

        self.assertEqual(record.status, "completed")
        self.assertEqual(record.pipeline_state["pipeline_status"], "completed")
        self.assertEqual(record.stage_status[DEVELOPER_STAGE_NUM], "success")
        self.assertEqual(export.call_count, 1)
        self.assertTrue(export.call_args_list[0].kwargs.get("final", False))
        self.assertTrue(any("🏁 Pipeline completed successfully" in line for line in record.progress_logs))

    def test_execute_run_repairs_stale_next_stage_idx_after_stage_four_success(self):
        store = Mock()
        store.finalize_run = Mock()
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_repair_after_ui_scaffold",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="running",
            current_stage=4,
            next_stage_idx=3,
            stage_status={
                1: "success",
                2: "success",
                3: "success",
                4: "success",
                5: "pending",
                6: "skipped_team",
                7: "skipped_team",
                8: "skipped_team",
                9: "skipped_team",
                10: "skipped_team",
            },
            pipeline_state={
                "sil_ready": True,
                "stage_agent_ids": {
                    "1": "analyst-modernization",
                    "2": "planning-modernization",
                    "3": "architect-modernization",
                    "4": "ui-scaffold-modernization",
                    "5": "ui-developer-modernization",
                },
                "developer_plan_approved": True,
                "developer_plan": {
                    "proposed_components": [
                        {"name": "AuthenticationService", "service": "AuthenticationService"}
                    ]
                },
                "agent_results": [],
            },
        )
        manager._records[record.run_id] = record

        with patch("web.server.run_single_stage") as run_stage, patch(
            "web.server.context_gate_issues", return_value=[]
        ), patch(
            "web.server._discover_review_state",
            return_value={"overall_status": "PASS", "unresolved_blocking": [], "checks": []},
        ), patch.object(
            manager, "_ensure_repo_scan_legacy_code", return_value=True
        ), patch.object(manager, "_attempt_github_export"):
            run_stage.return_value = {
                **record.pipeline_state,
                "agent_results": [
                    {
                        "agent_name": "Developer Agent",
                        "status": "success",
                        "summary": "Enriched UI scaffold.",
                        "output": {"execution": {}, "implementations": [], "total_files": 0, "total_loc": 0},
                        "tokens_used": 0,
                        "latency_ms": 0.0,
                        "logs": [],
                    }
                ],
            }

            manager._execute_run(record.run_id)

        self.assertEqual(record.stage_status[5], "success")
        self.assertEqual(record.current_stage, 5)
        self.assertTrue(any("🛠️ Repaired stage cursor" in line for line in record.progress_logs))
        self.assertTrue(any("⏳ Stage 5 started: Developer Agent" in line for line in record.progress_logs))

    def test_approve_clears_waiting_approval_stage_status_before_resume(self):
        store = Mock()
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_approve",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="waiting_approval",
            current_stage=DEVELOPER_STAGE_NUM,
            next_stage_idx=DEVELOPER_STAGE_INDEX,
            pending_approval={"type": "developer_plan", "stage": DEVELOPER_STAGE_NUM},
            stage_status={1: "success", 2: "success", DEVELOPER_STAGE_NUM: "waiting_approval"},
            pipeline_state={
                "developer_plan": {
                    "default_microservices_count": 5,
                    "default_split_strategy": "domain-driven",
                    "default_target_language": "C#",
                    "default_target_platform": "docker-local",
                },
                "pending_approval": {"type": "developer_plan", "stage": DEVELOPER_STAGE_NUM},
            },
        )
        manager._records[record.run_id] = record

        with patch.object(manager, "_hydrate_record", return_value=record), patch.object(
            manager, "_resume_thread"
        ) as resume:
            result = manager.approve("run_approve", {"decision": "approve"})

        self.assertTrue(result["ok"])
        self.assertEqual(record.stage_status[DEVELOPER_STAGE_NUM], "pending")
        self.assertIsNone(record.pending_approval)
        resume.assert_called_once_with(record)

    def test_approve_recovers_missing_pending_approval_from_developer_plan(self):
        store = Mock()
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_approve_recover",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="waiting_approval",
            current_stage=DEVELOPER_STAGE_NUM,
            next_stage_idx=DEVELOPER_STAGE_INDEX,
            pending_approval=None,
            stage_status={1: "success", 2: "success", DEVELOPER_STAGE_NUM: "waiting_approval"},
            pipeline_state={
                "developer_plan": {
                    "default_microservices_count": 4,
                    "default_split_strategy": "domain-driven",
                    "default_target_language": "C#",
                    "default_target_platform": "docker-local",
                    "options": {"target_language": ["C#"]},
                },
                "developer_plan_approved": False,
                "pending_approval": None,
            },
        )
        manager._records[record.run_id] = record

        with patch.object(manager, "_hydrate_record", return_value=record), patch.object(
            manager, "_resume_thread"
        ) as resume:
            result = manager.approve("run_approve_recover", {"decision": "approve"})

        self.assertTrue(result["ok"])
        self.assertTrue(record.pipeline_state["developer_plan_approved"])
        self.assertEqual(record.stage_status[DEVELOPER_STAGE_NUM], "pending")
        self.assertIsNone(record.pending_approval)
        resume.assert_called_once_with(record)

    def test_mark_stage_running_sets_current_stage_and_stage_activity(self):
        store = Mock()
        manager = PipelineRunManager(store)
        record = RunRecord(
            run_id="run_stage_activity",
            config=PipelineConfig(provider=LLMProvider.OPENAI),
            objectives="Modernize VB6 app",
            status="running",
            current_stage=0,
            stage_status={},
            pipeline_state={},
        )

        with patch.object(manager, "_persist"), patch.object(manager, "_start_stage_heartbeat"):
            manager._mark_stage_running(record, 2, "Architect Agent")

        self.assertEqual(record.current_stage, 2)
        self.assertEqual(record.stage_status[2], "running")
        self.assertEqual(record.pipeline_state["stage_activity"]["stage"], 2)
        self.assertEqual(record.pipeline_state["stage_activity"]["agent_name"], "Architect Agent")
        self.assertEqual(record.pipeline_state["stage_activity"]["state"], "running")

    def test_hydrate_record_restores_context_gate_state_from_compact_snapshot(self):
        store = Mock()
        store.load_run.return_value = {
            "pipeline_status": "running",
            "pipeline_state": {
                "sil_ready": True,
                "context_vault_ref": {"version_id": "ctx-v1", "vault_path": "/tmp/context"},
                "context_contract_validation": {"is_valid": True},
                "context_gate_snapshot": {
                    "sil_ready": True,
                    "system_context_model": {"version": "scm-v1", "nodes": [{"id": "svc-auth"}]},
                    "convention_profile": {"version": "cp-v1", "rules": [{"id": "rule-1"}]},
                    "health_assessment": {"version": "ha-v1", "summary": {"status": "healthy"}},
                    "remediation_backlog": [],
                    "context_vault_ref": {"version_id": "ctx-v1", "vault_path": "/tmp/context"},
                    "context_bundle": {"bundle_id": "bundle-1"},
                    "context_contracts": {"system_context_model": {"id": "scm-contract"}},
                    "context_contract_validation": {"is_valid": True},
                },
            },
            "stage_status": {"1": "pending"},
            "progress_logs": [],
            "saved_at": "2026-03-20T00:00:00+00:00",
        }
        store.load_meta.return_value = {
            "updated_at": "2026-03-20T00:00:00+00:00",
            "business_objectives": "Modernize VB6 app",
            "config": {"provider": "openai", "model": "gpt-4o"},
        }
        store.load_stage_snapshot.return_value = None

        with patch(
            "web.server.SETTINGS_STORE.resolve_llm_credentials",
            return_value={"api_key": "test-key", "model": "gpt-4o"},
        ):
            manager = PipelineRunManager(store)
            record = manager._hydrate_record("run_context_restore")

        self.assertIsNotNone(record)
        self.assertEqual(context_gate_issues(record.pipeline_state), [])
        self.assertEqual(record.pipeline_state["context_bundle"]["bundle_id"], "bundle-1")
        self.assertEqual(record.pipeline_state["system_context_model"]["version"], "scm-v1")

    def test_hydrate_record_refreshes_existing_record_when_next_stage_advances(self):
        store = Mock()
        store.load_run.return_value = {
            "pipeline_status": "running",
            "pipeline_state": {
                "next_stage_idx": 3,
                "current_stage": 3,
                "stage_activity": {"stage": 4, "agent_name": "Developer Agent", "state": "running", "heartbeat_count": 1},
            },
            "stage_status": {"1": "success", "2": "success", "3": "success", "4": "running"},
            "progress_logs": ["[2026-03-20] stage 4 started"],
            "saved_at": "2026-03-20T12:30:00+00:00",
        }
        store.load_meta.return_value = {
            "updated_at": "2026-03-20T12:30:00+00:00",
            "business_objectives": "Modernize VB6 app",
            "config": {"provider": "openai", "model": "gpt-4o"},
        }
        store.load_stage_snapshot.return_value = None

        with patch(
            "web.server.SETTINGS_STORE.resolve_llm_credentials",
            return_value={"api_key": "test-key", "model": "gpt-4o"},
        ):
            manager = PipelineRunManager(store)
            stale = RunRecord(
                run_id="run_stage_advance",
                config=PipelineConfig(provider=LLMProvider.OPENAI),
                objectives="Modernize VB6 app",
                status="running",
                current_stage=3,
                next_stage_idx=2,
                stage_status={1: "success", 2: "success", 3: "success"},
                progress_logs=[],
                pipeline_state={"next_stage_idx": 2, "current_stage": 3, "stage_activity": {"stage": 3, "agent_name": "UI Scaffold Agent", "state": "running", "heartbeat_count": 0}},
            )
            manager._records["run_stage_advance"] = stale

            refreshed = manager._hydrate_record("run_stage_advance")

        self.assertIsNotNone(refreshed)
        self.assertEqual(refreshed.next_stage_idx, 3)
        self.assertEqual(refreshed.current_stage, 4)
        self.assertEqual(refreshed.pipeline_state["stage_activity"]["agent_name"], "Developer Agent")


if __name__ == "__main__":
    unittest.main()
