# 6-Agent Software Development Pipeline

A full-stack multi-agent orchestration system powered by **LangGraph** with a **Tailwind CSS + Starlette** web UI, with configurable support for both **Anthropic (Claude)** and **OpenAI (GPT-4)**.

This version supports a concrete modernization workflow:
- Paste legacy ASP code
- Upload business objectives and legacy code files
- Choose a target modernization language
- Generate requirements + architecture + rewritten implementation
- Execute QA checks against generated artifacts
- Deploy the modernized service as a live Docker container

## Screen Contract IR

The platform now supports a versioned **Screen Contract** as the canonical behavioral intermediate representation for screen modernization.

What it is:
- a strict JSON contract for screen behavior and structure
- schema-validated with JSON Schema Draft 2020-12
- synthesized from analyst/legacy artifacts and architect handoff context
- consumed downstream by developer-side scaffold/code generation hints and test assets

What it includes:
- screen metadata, legacy origin, traceability, fidelity, risk/HITL gates
- fields, bindings, validation rules, errors, events, navigation, permissions
- accessibility baseline, deviation ledger, render handoff markers, and test asset refs

What it explicitly does **not** include:
- visual design, wireframes, typography, spacing, colors, or styled component decisions

Repository locations:
- schema: [schemas/screen_contract_v1.schema.json](/Users/vishak/Projects/Codex%20Projects/Synthetix/schemas/screen_contract_v1.schema.json)
- example fixture: [contracts/examples/screen_contract.example.frmcustomer.v1.json](/Users/vishak/Projects/Codex%20Projects/Synthetix/contracts/examples/screen_contract.example.frmcustomer.v1.json)
- validation and synthesis utility: [utils/screen_contracts.py](/Users/vishak/Projects/Codex%20Projects/Synthetix/utils/screen_contracts.py)

Pipeline placement:
- Analyst/raw artifacts provide form dossier, events, business rules, golden flows, and legacy references
- Architect handoff synthesizes and validates `brownfield_context.screen_contracts`
- Architect scaffolding emits `ui_scaffold_contracts` derived from the Screen Contracts
- UI Scaffold Agent consumes those contracts to emit structural frontend scaffolds
- Developer consumes `ui_scaffold_output` and avoids regenerating those frontend components by default
- a stage-4 **UI Developer** persona can instead enrich those scaffolds into behavior-complete, style-light screens

UI scaffold lane:
- Stage 3 is the UI Scaffold Agent for screen-driven frontend components
- it emits structural Razor/UI files, state wiring, validation wiring, navigation/API hooks, accessibility baseline, and serialized `ui_scaffold_package_v1` artifacts
- it does **not** emit final visual design; the output is explicitly marked `UI_SCAFFOLD`
- run artifacts can be downloaded at `/api/runs/<run_id>/ui-scaffold-output/download`
- Developer artifacts can be downloaded at `/api/runs/<run_id>/developer-output/download`
- Developer source can be browsed in-app via `/api/runs/<run_id>/developer-output/preview`
- Agent Studio now exposes stage-4 `ui-developer-*` agents for teams that want frontend-focused implementation on top of scaffold output

Preview deploy:
- generated services can be staged on Cloud Run via `POST /api/runs/<run_id>/preview-deploy`
- current MVP is manual and per-run; it persists preview metadata under `pipeline_state.preview_deployments`
- status can be polled at `GET /api/runs/<run_id>/preview-deploy`
- staged preview services can be torn down with `DELETE /api/runs/<run_id>/preview-deploy`
- current MVP supports GCP/Cloud Run only and requires the app/worker image to have `google-cloud-cli` available plus deploy permissions on the runtime service account

Validation:
- each synthesized Screen Contract is validated against Draft 2020-12 before being placed into the handoff
- invalid contracts fail fast with an actionable path in the validation error

## Render Profile

The platform now supports a versioned **Render Profile** as the presentation-layer control plane for Screen Contract driven UI generation.

Boundary:
- Screen Contract = behavior, data bindings, validation, events, navigation, permissions, fidelity
- Render Profile = layout recipes, visual tokens, approved component mappings, state presentation, and output quality gates

Current default:
- `enterprise-neutral` is the default active Render Profile for screen-driven UI generation
- it adds a UI Render Agent meta-prompt before frontend code generation
- it wires a preloaded stylesheet/theme asset into generated services
- it keeps business behavior contract-faithful and does not mutate Screen Contract semantics

Repository locations:
- schema: [schemas/render_profile_v1.schema.json](/Users/vishak/Projects/Codex%20Projects/Synthetix/schemas/render_profile_v1.schema.json)
- profile fixture: [contracts/render_profiles/render_profile.enterprise-neutral.v1.json](/Users/vishak/Projects/Codex%20Projects/Synthetix/contracts/render_profiles/render_profile.enterprise-neutral.v1.json)
- render-profile utility: [utils/render_profiles.py](/Users/vishak/Projects/Codex%20Projects/Synthetix/utils/render_profiles.py)
- UI Render Agent prompt: [prompts/ui-render-agent-enterprise-neutral.prompt.md](/Users/vishak/Projects/Codex%20Projects/Synthetix/prompts/ui-render-agent-enterprise-neutral.prompt.md)
- preloaded CSS asset: [assets/ui/render-profile.enterprise-neutral.preload.css](/Users/vishak/Projects/Codex%20Projects/Synthetix/assets/ui/render-profile.enterprise-neutral.preload.css)

How it is applied:
- UI Scaffold Agent loads and validates the selected Render Profile before generating structural UI
- Developer/UI Developer receives the Render Profile summary plus a UI Render Agent meta-prompt when Screen Contracts are in scope
- generated pages include the profile’s preloaded CSS asset from `wwwroot/css/`

Validation:
- Render Profiles are validated with JSON Schema Draft 2020-12
- missing or invalid profile assets fail fast in the generator/test path

## Pipeline Stages

| Stage | Agent | Role |
|-------|-------|------|
| 1 | Analyst Agent | Parses business objectives → structured requirements with acceptance criteria |
| 2 | Architect Agent | Designs architecture optimized for latency, security, scalability |
| 3 | UI Scaffold Agent | Generates structural frontend/UI scaffolds from Screen Contracts |
| 4 | Developer Agent | Decomposes backend/runtime work into components and spawns parallel sub-agents for code generation |
| 5 | Database Engineer Agent | Produces migration scripts, schema plans, and rollback guidance |
| 6 | Security Engineer Agent | Produces threat models, controls, and release-gating security guidance |
| 7 | Tester Agent | Generates and executes unit, integration, load, security, and E2E test suites |
| 8 | Analyst (Validation) | Re-verifies functional requirements against acceptance criteria |
| 9 | Deployment Agent | Containerizes and deploys to Docker with health checks |

## Python Version

This repo expects **Python 3.12**.

Why this matters:
- the dependency set now requires Python `>=3.10`
- stale virtualenvs can break if their interpreter symlink points to a removed Homebrew/Python install

For `pyenv`/`asdf` style workflows, the repo includes a pinned [.python-version](/Users/vishak/Projects/Codex%20Projects/Synthetix/.python-version) file set to `3.12`.

## Quick Start

```bash
# 0. Install Python 3.12 first (recommended)
brew install python@3.12

# 1. Rebuild the virtualenv from a supported interpreter
bash scripts/bootstrap_env.sh

# 2. Activate it
source .venv/bin/activate

# 3. Set your API key (optional for deterministic mode)
export ANTHROPIC_API_KEY="sk-ant-..."
# or
export OPENAI_API_KEY="sk-..."

# 4. Run the app from repo root
python web/server.py
# Open http://127.0.0.1:8788
```

If Python 3.12 is installed in a non-default location, pass it explicitly:

```bash
bash scripts/bootstrap_env.sh /path/to/python3.12
```

## Repairing a Broken `.venv`

If `.venv/bin/python` points at a missing interpreter, the fastest recovery path is:

```bash
rm -rf .venv
bash scripts/bootstrap_env.sh
```

Then verify:

```bash
source .venv/bin/activate
python --version
python -m unittest tests.test_architect_hld tests.test_architect_package tests.test_architect_handoff tests.test_analyst_coverage
```

## Docker Compose (Recommended for start/stop)

Use Docker Compose if you want one-command lifecycle management and a consistent runtime environment.

```bash
# from repo root
docker compose up -d --build
# Open http://127.0.0.1:8788
```

Stop/remove container:

```bash
docker compose down
```

Useful operations:

```bash
docker compose logs -f synthetix
docker compose restart synthetix
```

## Settings Persistence (Cloud)

To keep Settings credentials persistent across container refresh/restart in cloud deployments:

- Set `SYNTHETIX_SECRET_BACKEND=gcp_secret_manager`
- Set `GOOGLE_CLOUD_PROJECT=<your-project-id>`
- (Optional) set `SYNTHETIX_SECRET_PREFIX=synthetix`

This stores integration and LLM keys in Google Secret Manager, while UI/API still returns masked values only.

To persist the full Settings state (users, policies, knowledge hub config, integration/LLM connection metadata) across Cloud Run instances:

- Set `SYNTHETIX_SETTINGS_BACKEND=auto` (default) or `gcs`
- Set `SYNTHETIX_SETTINGS_GCS_BUCKET=<shared-bucket>` (or reuse `RUN_STORE_GCS_BUCKET`)
- (Optional) set `SYNTHETIX_SETTINGS_GCS_PREFIX=settings`

In `auto` mode, settings automatically use GCS when a shared run-store bucket is configured; otherwise local file storage is used.

For non-secret settings persistence (users, policies, knowledge config), point `team_data` to persistent storage:

- Set `SYNTHETIX_TEAM_DATA_DIR=/path/to/persistent/team_data`

For stateless multi-instance Cloud Run behavior (recommended):

- Set `RUN_STORE_BACKEND=firestore` (or `gcs`)
- If Firestore: set `RUN_STORE_FIRESTORE_COLLECTION=pipeline_runs`
- If GCS: set `RUN_STORE_GCS_BUCKET=<shared-bucket>` and optional `RUN_STORE_GCS_PREFIX=pipeline_runs`

For async non-blocking run start (recommended for large repos):

- Set `ASYNC_RUN_QUEUE_ENABLED=true`
- Option A (managed queue): set `RUN_TASK_QUEUE_PATH=projects/<project>/locations/<region>/queues/<queue>` and `RUN_WORKER_URL=https://<service-url>/internal/run-worker`
- Option B (local fallback): leave queue vars unset; server uses in-process fallback worker thread.
- Optional hardening: set `RUN_WORKER_TOKEN=<shared-secret>` and send same value in `X-Run-Worker-Token` for worker callback invocations.

For repo snapshot caching + chunked repo scan (recommended for huge repos):

- `REPO_SCAN_MAX_FILES=220` (max candidate files per scan)
- `REPO_SCAN_CHUNK_SIZE=24` (files per chunk)
- `REPO_SCAN_CHUNK_WORKERS=4` (parallel file fetches inside each chunk)
- `REPO_SCAN_BUNDLE_MAX_CHARS=420000` (legacy code bundle cap)
- Optional shared snapshot cache in GCS: `REPO_SNAPSHOT_GCS_BUCKET=<bucket>` and `REPO_SNAPSHOT_GCS_PREFIX=repo_snapshots`

Incremental scan behavior:

- Each snapshot is pinned by repo/branch/commit + scan filters.
- A family pointer tracks the latest snapshot for `(owner, repo, branch, include/exclude, max_files)`.
- On new commits, scanner calls GitHub compare API and reuses unchanged file contents from prior snapshot; only changed files are fetched.

Persistent data is mounted to local folders so history/artifacts survive container restarts:

- `pipeline_runs/`
- `run_artifacts/`
- `team_data/`
- `context_vault/`
- `.deliveryos/`
- `deploy_output/`

Set provider keys in your shell (or `.env`) before `docker compose up`:

```bash
export OPENAI_API_KEY="..."
export ANTHROPIC_API_KEY="..."
```

In the UI:
- Paste legacy ASP source in **Legacy ASP Code**
- Set **Target Modernization Language**
- Run pipeline to produce artifacts + Docker deployment endpoint

## CLI Analyst Export (No UI)

Generate the Analyst technical requirements markdown directly from terminal:

```bash
# Direct mode (no API server needed): clones repo, runs Analyst stage, writes markdown + JSON.
python scripts/run_vb6_analyst_markdown.py \
  --execution-mode direct \
  --repo-url auto \
  --provider openai \
  --model gpt-4o \
  --mode full

# API mode (uses running local server):
python scripts/run_vb6_analyst_markdown.py \
  --execution-mode api \
  --base-url http://127.0.0.1:8788 \
  --repo-url auto \
  --mode full

`--repo-url auto` resolves the same source repository as the latest web/API run (falling back to Settings > GitHub owner/repository if no recent run exists).
Use `--execution-mode api` when you need CLI output to follow the same server pipeline path as the web UI.
```

Outputs are written under `run_artifacts/manual_exports/` by default.

## CLI BRD Generation (No UI)

Generate BRD artifacts directly from an existing Analyst markdown file:

```bash
python scripts/generate_brd_doc.py \
  --md run_artifacts/<run-id>/docgen_exports/<timestamp>/analyst-output.md \
  --out run_artifacts/manual_exports/brd_check \
  --template-family JHA_OpenAnywhere_v1
```

This writes:
- `brd.docx` (when BRD QA is not hard-blocked)
- `brd_package_v1.json`
- `brd_qa_report_v1.json`
- `brd_render_manifest_v1.json`

## Architecture

```
agent_pipeline/
├── config.py                # Configuration & sample objectives
├── requirements.txt
├── web/
│   ├── server.py            # Starlette API + static file server
│   └── static/
│       ├── index.html       # Tailwind frontend
│       └── app.js           # Frontend orchestration + SSE streaming
├── agents/
│   ├── base.py              # Base agent class (LLM interaction patterns)
│   ├── analyst.py           # Stage 1: Requirements analysis
│   ├── architect.py         # Stage 2: Architecture design
│   ├── developer.py         # Stage 3: Code generation (parallel sub-agents)
│   ├── tester.py            # Stage 4: Test suite generation
│   ├── validator.py         # Stage 5: Requirements validation
│   └── deployer.py          # Stage 6: K8s deployment
├── orchestrator/
│   └── pipeline.py          # LangGraph state graph definition
└── utils/
    ├── llm.py               # Unified Anthropic/OpenAI client (+ tool calling)
    └── run_store.py         # Persistent run storage
```

## Features

- **LangGraph orchestration** with typed state, conditional edges, and failure handling
- **Tool-calling Developer planner** that selects sub-agent work, then executes in parallel
- **Tailwind web UI** with animated progress, SSE live log stream, current-agent focus, tabs, run history, and artifact browser
- **Legacy modernization inputs** — legacy ASP code + target language
- **Use-case selector** — business-objective flow vs code-modernization flow
- **Human approval gates** at every stage (optional), plus mandatory Developer planning approval
- **Developer planning checkpoint** with selectable microservice count, split strategy, target language/platform
- **Executable QA** against generated artifacts (not synthetic-only reports)
- **Deployment target choice**: local Docker execution or cloud execution adapters (AWS/Azure/GCP) with required details
- **Live Docker deployment** with endpoint + health-check evidence (local target)
- **Dual provider support** — switch between Claude and GPT-4 from the sidebar
- **Persistent run history** — stage outputs/logs are saved to disk and can be reloaded
- **Export** full pipeline results as JSON
- **Sample objectives** for quick demos (e-commerce, chat app, ML platform, SaaS)
- **Analyst Agent-as-a-Service endpoint** with LangGraph DAG, persona registry, tenant memory, and knowledge retrieval

## Analyst AAS API

New API endpoints:

- `GET /api/agents/personas?role=analyst`
- `POST /api/agents/personas`
- `POST /api/agents/analyst/analyze-requirement`
- `POST /api/memory/constraints`
- `GET /api/memory/thread`

Example:

```bash
curl -X POST http://127.0.0.1:8788/api/agents/analyst/analyze-requirement \
  -H "Content-Type: application/json" \
  -d '{
    "workspace_id": "ws-demo",
    "client_id": "acme",
    "project_id": "payments-modernization",
    "thread_id": "th-001",
    "persona_id": "senior-banking-analyst",
    "requirement": "Enable instant payment initiation with idempotency and audit logging."
  }'
```

## Provenance Demo API

Minimal code-intelligence demo flow:

1. Ingest VS Code acceptance events
2. Ingest a correlation report as an analysis run
3. Fetch a module-aware rollup for that run

Optional auth:

- Set `SYNT_PROVENANCE_INGEST_TOKEN=<shared-token>`
- Send `Authorization: Bearer <shared-token>` on `POST` ingest calls
- If the env var is unset, ingest runs in demo mode without auth

Post JSONL events:

```bash
curl -X POST http://127.0.0.1:8788/api/v1/provenance/events \
  -H "Content-Type: application/x-ndjson" \
  --data-binary @.provenance/acceptance_events.jsonl
```

Post a correlation report JSON:

```bash
curl -X POST http://127.0.0.1:8788/api/v1/provenance/runs \
  -H "Content-Type: application/json" \
  -d @/Users/vishak/Projects/testPyth/.provenance/correlation_report_2026-03-17.json
```

Get the module rollup for a stored run:

```bash
curl "http://127.0.0.1:8788/api/v1/provenance/runs/prov_<run-id>/modules?mode=folder"
```

Use `mode=intelligent` to let Synthetix attempt a component-aware mapping first, then fall back to folder/package mapping.

Browser demo page:

```bash
export SYNT_PROVENANCE_DEMO_PAGE_ENABLED=1
# start the server, then open:
# http://127.0.0.1:8788/provenance/demo
```

Enter `repo_id`, pick a stored run, and the page will render the module table in `folder` or `intelligent` mode without needing curl or Postman.

Main UI workspace:

- Open the app and switch to `Code Intelligence`
- Enter a local git repository path such as `/Users/vishak/Projects/testPyth`, or a repo URL such as `https://github.com/example/testPyth.git`
- Optionally provide a `repo_id` override or choose a stored provenance run
- If the repo contains `.provenance/acceptance_events.jsonl` or `correlation_report_*.json`, Synthetix auto-imports them before overlaying AI metrics
- Use `Run Correlator` to generate a native provenance run directly from the checked-out git history and stored acceptance events
- If GitHub is connected in `Settings -> Integrations -> GitHub`, native provenance runs enrich matching commits with pull request metadata
- If Jira is connected in `Settings -> Integrations -> Jira`, the `Agile ROI` tab switches from mock data to Jira-backed sprint metrics including stories per developer, cycle time, PR lead time, and AI adoption tier comparisons
- Click `Analyze Repo` to compute live commit, hotspot, module, AI-density trend, and provenance overlay analytics

## Runtime Prerequisites

- Python 3.11+
- Docker CLI + Docker daemon running (for live deployment stage)
- Optional for richer QA:
  - `pytest` for Python test execution
  - `node`/`npm` for Node test execution
  - `playwright` for browser E2E (`cd e2e && npm install && npx playwright install chromium`)
  - `go` for Go test execution
