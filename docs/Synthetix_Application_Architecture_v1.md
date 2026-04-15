# Synthetix Application Architecture v1

## 1. Purpose
Synthetix is a brownfield and greenfield modernization platform that combines deterministic analysis, multi-agent orchestration, document generation, collaboration, and estimation in a single web application. It supports:
- Brownfield repo scan and imported-analysis discovery
- Legacy modernization workflows, currently strongest for VB6 and an emerging PHP lane
- Multi-stage build orchestration with human approval gates
- Structured outputs such as Analyst Markdown, BA Brief, Tech Workbook, and BRD
- A run-scoped knowledge layer and collaboration surface
- A deterministic estimation subsystem for brownfield planning

This document is intended as a maintenance and enhancement handover for a development team taking ownership of the codebase.

## 2. High-Level System Context
Synthetix is a server-rendered SPA backed by a single Starlette application and an asynchronous worker deployment. The web server exposes a broad API surface, persists runs and artifacts to shared storage, and orchestrates agent execution and document export.

```mermaid
flowchart LR
    User["Browser UI"] --> Web["Starlette app\nweb/server.py"]
    Web --> Settings["Settings + team data\nutils/settings_store.py\nteam_data/"]
    Web --> Runs["Run manager\nPipelineRunManager"]
    Runs --> Queue["Cloud Tasks / direct worker dispatch"]
    Queue --> Worker["Cloud Run worker\n/internal/run-worker"]
    Runs --> Store["Run store\nFirestore/GCS/local\nutils/run_store.py"]
    Runs --> Artifacts["run_artifacts/ + pipeline_runs/"]
    Web --> Discover["Deterministic discovery\nrepo snapshot / landscape / evidence"]
    Web --> Estimates["Deterministic estimation kernel\nestimations/"]
    Web --> Knowledge["Knowledge projection + queries\nutils/knowledge_*.py"]
    Worker --> Agents["8-stage agent pipeline\nagents/ + orchestrator/pipeline.py"]
    Worker --> Docgen["Markdown + DOCX generation\nscripts/ + synthetix-docgen/"]
    Discover --> GitHub["GitHub API / repo fetch"]
    Agents --> LLM["Anthropic/OpenAI\nutils/llm.py"]
    Docgen --> NodeDocgen["Node docgen runtime\nsynthetix-docgen/"]
```

## 3. Deployment Topology
### 3.1 Runtime services
The production deployment currently uses two Cloud Run services built from the same image:
- `synthetix`: primary web/API service
- `synthetix-worker`: background execution service for queued runs

### 3.2 Queue and worker execution
Queued runs are launched through Cloud Tasks where configured:
- `RUN_TASK_QUEUE_PATH`
- `RUN_WORKER_URL`

Fallback direct dispatch logic exists for stale queued runs and local execution.

### 3.3 Shared persistence
The app supports multiple persistence modes, but the recommended cloud topology is:
- Live run state: Firestore (`RUN_STORE_BACKEND=firestore`)
- Artifacts and large stage payloads: GCS (`utils/run_store.py` blob support)
- Settings / integration metadata: GCS or Secret Manager-backed settings stores

### 3.4 Local development
Local execution is typically:
- `python web/server.py`
- UI at `http://127.0.0.1:8788`
- local filesystem persistence under:
  - `pipeline_runs/`
  - `run_artifacts/`
  - `team_data/`
  - `context_vault/`
  - `deploy_output/`

## 4. Major Subsystems
## 4.1 Web API and SPA shell
Core files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/web/server.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/web/static/index.html`
- `/Users/vishak/Projects/Codex Projects/Synthetix/web/static/app.js`

Responsibilities:
- hosts static SPA assets
- exposes all JSON/stream/download APIs
- owns run creation, run control, history, approvals, exports, and collaboration APIs
- contains deterministic discovery endpoints
- bridges UI workflows to the pipeline, knowledge layer, docgen, and estimation subsystems

Important characteristics:
- The server file is the current integration spine of the application.
- It contains route definitions for health, settings, discovery, evidence, context, runs, artifacts, collaboration, knowledge, and estimates.
- It includes application-level orchestration and therefore is a primary maintenance hotspot.

Representative route groups:
- discovery:
  - `/api/discover/landscape`
  - `/api/discover/analyst-brief`
  - `/api/discover/github/tree`
  - `/api/evidence/bundles`
- runs:
  - `/api/runs`
  - `/api/runs/{run_id}`
  - `/api/runs/{run_id}/stream`
  - `/api/runs/{run_id}/logs`
  - `/internal/run-worker`
- artifacts and docs:
  - `/api/runs/{run_id}/analyst-markdown`
  - `/api/runs/{run_id}/analyst-docx`
  - `/api/runs/{run_id}/analyst-docgen-docx`
  - `/api/runs/{run_id}/artifacts`
- knowledge:
  - `/api/runs/{run_id}/knowledge/...`
- estimates:
  - `/api/estimates`
  - `/api/estimates/intake`
  - `/api/estimates/{estimate_id}`
  - `/api/runs/{run_id}/estimates`

## 4.2 Run orchestration layer
Core files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/orchestrator/pipeline.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/agents/`
- `/Users/vishak/Projects/Codex Projects/Synthetix/agents/base.py`

The pipeline is a LangGraph state machine over a typed `PipelineState`.

Current stages:
1. Analyst Agent
2. Architect Agent
3. Developer Agent
4. Database Engineer Agent
5. Security Engineer Agent
6. Tester Agent
7. Validator Agent
8. Deployment Agent

Pipeline characteristics:
- Each stage produces an `AgentResult`
- State carries both coarse outputs and full serialized agent result rows
- Downstream stages can be gated by context contracts and delivery constitution rules
- Errors short-circuit via `_should_continue`

Important nuance:
- The orchestrator is only one execution path. There are additional deterministic “Discover” and “Estimate” paths that do not require the full LangGraph pipeline.

## 4.3 Unified LLM layer
Core file:
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/llm.py`

Responsibilities:
- provider abstraction over Anthropic and OpenAI
- model/token/sampling normalization
- tool-calling support
- Anthropic-to-OpenAI fallback on billing exhaustion when OpenAI is configured

Important behavior:
- `LLMClient.invoke(...)` and `invoke_with_tools(...)` are the central entrypoints
- fallback behavior is already implemented for Anthropic billing failures
- model compatibility logic handles GPT-5/o-series token parameter differences

## 4.4 Run persistence and state model
Core file:
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/run_store.py`

Responsibilities:
- local filesystem, Firestore, and GCS-backed run persistence
- stage snapshots
- run summary/state compaction
- artifact payload offloading
- tail-log handling

Current architectural direction:
- summary state is small and frequent
- large stage payloads are blob-backed
- logs and state are split enough to support cross-instance UI refresh

Maintenance hotspot:
- queue/worker bugs, stale UI state, and stage hydration issues usually trace back to `web/server.py` + `utils/run_store.py` interaction.

## 4.5 Discover / deterministic analysis
Discover is a large subsystem, not a single endpoint.

Core files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/repo_snapshot.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/symbol_index.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/repo_dependency_graph.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/repo_componentizer.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/large_repo_context.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/chunk_merge.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/landscape_router.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/evidence_mode.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/php_*.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/legacy_skills*.py`

Discover responsibilities:
- GitHub repo inspection
- source/evidence intake
- repo snapshot creation
- large-repo routing
- chunk manifest generation
- landscape analysis
- evidence import and normalization
- language/framework-specific extraction for VB6 and PHP

Current source modes:
- brownfield repo scan
- imported analysis / evidence mode
- hybrid
- greenfield planning inputs

Key deterministic artifacts:
- `repo_snapshot_v1`
- `symbol_index_v1`
- `global_dependency_graph_v1`
- `component_inventory_v1`
- `chunk_manifest_v1`
- `legacy_chunk_context_v1`
- `chunk_qa_report_v1`
- `merged_analysis_coverage_v1`
- `analysis_plan_v1`

Language lanes:
- VB6 lane: strongest and deepest support
- PHP lane: landscape, extraction, markdown/docgen are present; build generation is still limited

## 4.6 Analyst report and markdown/docgen layer
Core files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/analyst_report.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/scripts/run_vb6_analyst_markdown.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/markdown_common.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/markdown_vb6.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/markdown_php.py`

Responsibilities:
- normalize agent/discovery output into shareable Analyst Markdown
- support language-specific materialization for VB6 and PHP
- generate JSON/MD artifacts for later docgen

Important architectural point:
- This layer was historically VB6-centric and has been split into language-specific builders.
- Current shared entrypoint is still named `run_vb6_analyst_markdown.py`, but it now dispatches internally by language.
- A future cleanup should rename the shared entrypoint to reflect cross-language behavior.

## 4.7 DOCX generation subsystem
Core folder:
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen/`

Key files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen/scripts/parse-md.js`
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen/generators/ba-brief.js`
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen/generators/tech-workbook.js`
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen/scripts/compose-brd.js`
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen/generators/brd-doc.js`
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen/scripts/brd-qa.js`

Responsibilities:
- parse Analyst Markdown into a structured JS data bundle
- generate BA Brief, Tech Workbook, BRD
- perform BRD QA and block rendering when structurally invalid
- support both VB6 and PHP document branches

Maintenance note:
- Docgen is a separate Node-based subsystem and should be treated as such in deployment and troubleshooting.
- Many quality issues live at the boundary between Python artifact shaping and JS template rendering.

## 4.8 Knowledge layer and interaction assistant
Core files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/knowledge_contract.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/knowledge_projection.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/knowledge_queries.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/knowledge_context_assembly.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/interaction_intents.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/agents/interaction_agent.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/knowledge_proposals.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/knowledge_store.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/knowledge_store_sqlite.py`

Responsibilities:
- project run artifacts into a queryable knowledge graph shape
- support run-scoped read-only knowledge queries
- support typed proposal workflows
- power the knowledge-grounded collaboration UI

Current implementation notes:
- the graph is a projection, not the source of truth
- SQLite-backed implementation exists for now
- Postgres/pgvector style future path is anticipated but not current

## 4.9 Collaboration layer
Core files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/web/server.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/web/static/app.js`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/tenant_memory.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/context_vault.py`

Responsibilities:
- stage-scoped chat
- directives and proposal handling
- review/approval flow
- context memory and audit surfaces
- knowledge-grounded answers inside the collaboration UI

## 4.10 Estimation subsystem
Core folder:
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/`

Key files:
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/types.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/intake.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/kernel.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/calibration.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/storage.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/service.py`
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations/agent.py`

Responsibilities:
- deterministic brownfield estimation kernel
- normalized intake for brownfield/greenfield/NL shells
- estimate storage and retrieval
- explanation shell over deterministic outputs
- UI workspace for summary, team, workstreams, assumptions, and WBS

Important architectural rule:
- the kernel is deterministic
- the LLM shell may explain or probe gaps, but must not invent hours/timelines outside kernel math

## 5. Request and workflow lifecycles
## 5.1 Discover lifecycle
1. User selects source mode and supplies repo/evidence/spec inputs
2. `POST /api/discover/landscape`
   - deterministic landscape generation
   - repo snapshot / component inventory / route plan / analysis plan
3. `POST /api/discover/analyst-brief`
   - deeper structured brief generation using deterministic artifacts + LLM
4. Discover results can then feed:
   - Build run start
   - Analyst markdown export
   - Estimates

## 5.2 Build run lifecycle
1. `POST /api/runs/preflight`
2. `POST /api/runs`
3. run is queued or started
4. worker executes pipeline or stage subset
5. state and logs are persisted continuously
6. UI consumes:
   - `/api/runs/{run_id}`
   - `/api/runs/{run_id}/status`
   - `/api/runs/{run_id}/logs`
   - `/api/runs/{run_id}/stream`
7. artifacts become available for download and docgen

## 5.3 Document generation lifecycle
1. Run produces or infers Analyst data
2. Analyst markdown is materialized
3. Docgen meta + markdown are passed into Node docgen
4. JS templates render BA Brief / Tech Workbook / BRD
5. BRD may be blocked by QA

## 5.4 Estimation lifecycle
1. User opens `Estimates`
2. Brownfield path uses either:
   - `run_id` only, with server-side artifact resolution
   - or explicit artifacts
3. estimation input is normalized
4. deterministic kernel produces:
   - WBS
   - assumption ledger
   - estimate summary
5. optional explanation shell enriches interpretation
6. UI renders tabbed estimate views

## 6. Data and artifact model
Artifacts are the real system boundary in Synthetix.

Three broad classes exist:
1. deterministic discovery artifacts
2. agent outputs and stage snapshots
3. rendered documents and exports

Examples in active use:
- `repo_landscape_v1`
- `component_inventory_v1`
- `chunk_manifest_v1`
- `analyst_report_v2`
- `risk_register`
- `sql_catalog`
- `php_route_inventory_v1`
- `brd_package_v1`
- `estimate_summary_v1`

Architectural rule for maintainers:
- prefer adding new capabilities as artifacts first
- then wire them into UI, docs, knowledge, and estimation
- avoid letting the UI or LLM become the first source of truth

## 7. Language and source lanes
## 7.1 VB6 lane
Strongest supported lane.

Capabilities:
- repo scan and evidence-supported discovery
- detailed form/module/rule/sql/risk extraction
- BA/Tech/BRD generation
- large-repo chunking and coverage
- knowledge queries
- estimation from brownfield artifacts

## 7.2 PHP lane
Emerging but functional.

Capabilities currently present:
- landscape/framework detection
- route/controller/template/sql/session/auth/background-job/file-I/O extraction
- PHP-native markdown/docgen path
- knowledge projection support

Current limitations:
- build generation is still not at VB6 depth
- some cloud/live paths may still lag the local extractor richness if deterministic artifact promotion regresses

## 7.3 Evidence/imported-analysis lane
Supports imported analysis bundles via providers.

Core pieces:
- `/Users/vishak/Projects/Codex Projects/Synthetix/providers/`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils/evidence_mode.py`

Architectural principle:
- imported evidence is normalized into canonical artifacts, not treated as a loose file attachment

## 8. Configuration and environment
Key configuration file:
- `/Users/vishak/Projects/Codex Projects/Synthetix/config.py`

Important runtime controls are environment-driven, especially:
- LLM provider and model selection
- run store backend
- task queue / worker URL
- repo scan limits
- snapshot cache buckets
- settings persistence backends

Operational note:
- many production behaviors are controlled from env rather than static config files
- handover should include an environment variable inventory as a separate operations artifact

## 9. External integrations
Current major integrations:
- GitHub API / repo fetch
- Anthropic API
- OpenAI API
- Google Cloud Run
- Google Cloud Build
- Google Cloud Tasks
- Firestore
- GCS
- Secret Manager (optional)
- optional deployment targets via Docker/K8s/cloud helpers

## 10. Testing strategy
Current test types in repo:
- Python unit tests under `/Users/vishak/Projects/Codex Projects/Synthetix/tests/`
- Playwright E2E under `/Users/vishak/Projects/Codex Projects/Synthetix/e2e/`
- docgen smoke/golden checks
- fixture-backed estimation tests

Recommended handover rule:
Every change should run, at minimum:
- core Python unit tests for touched subsystems
- Playwright smoke suite
- one VB6 regression path
- one PHP regression path where relevant
- one estimation regression when touching estimates

## 11. Operational hotspots and maintenance risks
### 11.1 `web/server.py` centralization
This file currently owns too much:
- routing
- run management
- discovery orchestration
- export logic
- estimation API
- collaboration plumbing

Risk:
- local fixes can have wide blast radius

Recommendation:
- continue moving subsystem logic into dedicated modules and keep server as routing/composition glue

### 11.2 Cross-language leakage
Historically common issue:
- VB6 assumptions leaking into PHP and vice versa

Mitigation already started:
- language-specific markdown builders
- language-aware landscape rendering

Recommendation:
- continue isolating language lanes at artifact normalization boundaries

### 11.3 Queue/run-state UX drift
Common symptom:
- backend run is progressing while UI appears queued or stale

Mitigation already present:
- shared run store
- queue rescue
- live stream and poll bootstrap

Recommendation:
- keep validating both backend state and UI refresh behavior together

### 11.4 Docgen quality vs artifact quality
A document issue may come from:
- discovery artifact quality
- analyst/architect synthesis
- markdown normalization
- JS docgen templates

Recommendation:
- debug docs from the artifact boundary inward, not by editing templates first

## 12. Extension guidelines
### 12.1 Adding a new source technology
Preferred pattern:
1. add deterministic landscape detection
2. add source-specific extractors
3. normalize into canonical artifacts
4. add language-specific markdown/docgen branch
5. add knowledge projection support
6. later add build generation

### 12.2 Adding a new document type
Preferred pattern:
1. extend markdown normalization payload
2. add docgen parser mapping
3. create isolated generator template
4. add quality gates

### 12.3 Adding a new estimate model
Preferred pattern:
1. extend deterministic kernel/config
2. preserve schema versioning
3. update explanation shell after kernel behavior is stable

## 13. Recommended next structural refactors
These are maintainability recommendations, not emergency fixes.

1. Split `web/server.py` into routed modules
- discovery
- runs
- documents
- knowledge
- estimation
- settings/admin

2. Rename `run_vb6_analyst_markdown.py`
- it is now multi-language in practice
- move to a neutral name and keep VB6/PHP builders separate

3. Formalize an artifact registry
- central place listing canonical artifact ids, versions, and producers/consumers

4. Add architecture decision records
- especially for queue/store topology, language lanes, and docgen boundaries

## 14. Recommended team ownership model
A practical handover ownership split:
- Platform/API owner
  - `web/server.py`, run management, settings, queue/store integration
- Discovery/analysis owner
  - `utils/repo_*`, `utils/php_*`, `utils/legacy_skills*`, `agents/analyst.py`
- Document/markdown owner
  - `utils/analyst_report.py`, `scripts/run_vb6_analyst_markdown.py`, `synthetix-docgen/`
- Collaboration/knowledge owner
  - `utils/knowledge_*`, `agents/interaction_agent.py`, collaboration APIs/UI
- Estimation owner
  - `estimations/` and estimate UI flows
- Frontend owner
  - `web/static/app.js`, `web/static/index.html`, Playwright

## 15. Handover checklist
Before another team takes over, provide:
- this architecture document
- environment variable inventory
- current cloud deployment topology and service accounts
- current regression suite commands
- known-good sample repos for:
  - VB6 single-project
  - VB6 multi-project
  - PHP repo
  - evidence-mode bundle
- current open issues and intentionally deferred refactors

## 16. Canonical repo map
Top-level directories of interest:
- `/Users/vishak/Projects/Codex Projects/Synthetix/agents`
- `/Users/vishak/Projects/Codex Projects/Synthetix/orchestrator`
- `/Users/vishak/Projects/Codex Projects/Synthetix/utils`
- `/Users/vishak/Projects/Codex Projects/Synthetix/web`
- `/Users/vishak/Projects/Codex Projects/Synthetix/synthetix-docgen`
- `/Users/vishak/Projects/Codex Projects/Synthetix/estimations`
- `/Users/vishak/Projects/Codex Projects/Synthetix/providers`
- `/Users/vishak/Projects/Codex Projects/Synthetix/tests`
- `/Users/vishak/Projects/Codex Projects/Synthetix/e2e`

## 17. Final architectural stance
Synthetix is best understood as:
- a deterministic artifact engine
- wrapped by selective LLM synthesis
- orchestrated through a multi-agent workflow
- surfaced through a run-centric web application

If maintainers preserve that architecture rule, the system remains explainable and defensible.
If they let chat/UI/LLM responses become the source of truth, quality will degrade quickly.
