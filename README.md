# Triagen

**Autonomous AI-Powered Pull Request Reviews & Triage**

Triagen is a multi-tenant GitHub Pull Request review platform that automates first-pass code reviews using a specialized multi-agent AI pipeline powered by **OpenAI** (`gpt-4o-mini` / `gpt-4o`). It combines fast parallel code analysis, on-demand codebase RAG via Pinecone (`text-embedding-3-small`), persistent organization/repository/developer memory, and real-time progress streaming to deliver actionable inline review comments directly on GitHub.

---

## Table of Contents

- [How It Works](#how-it-works)
- [System Architecture](#system-architecture)
- [Multi-Agent Review Pipeline](#multi-agent-review-pipeline)
- [Codebase Context (RAG) & Memory](#codebase-context-rag--memory)
- [Key Capabilities](#key-capabilities)
- [Tech Stack](#tech-stack)
- [Repository Structure](#repository-structure)
- [Getting Started](#getting-started)
- [API Overview](#api-overview)
- [Development Roadmap](#development-roadmap)
- [License](#license)

---

## How It Works

When a developer opens or updates a Pull Request on GitHub, Triagen runs an automated end-to-end review pipeline without blocking the webhook response:

1. **Webhook Ingestion** — GitHub sends a `pull_request` event to the FastAPI backend, which validates the `HMAC-SHA256` signature, stores the raw audit event in PostgreSQL, enqueues a Celery task, and returns `202 Accepted` in under 100ms.
2. **Triage & Agent Routing** — A Celery worker fetches the PR diff and repository configuration, then invokes the **Triage Agent** to classify the PR's size, risk, and which review agents should run.
3. **Parallel Specialist Review** — Enabled specialist agents (**Security**, **Style**, **Test Coverage**) inspect the diff concurrently.
4. **Context Enrichment (RAG & Memory)** — The **Codebase Context Agent** indexes changed and related files on-demand into Pinecone and queries team/repo conventions so findings match your actual codebase.
5. **Synthesis & Posting** — The **Aggregator Agent** de-duplicates, prioritizes, and formats findings into a structured summary plus inline line-by-line comments posted back to the GitHub PR.
6. **Live Dashboard Updates** — Progress events flow over Redis Pub/Sub and Server-Sent Events (SSE) to the Next.js dashboard in real time.

<p align="center">
  <img src="assets/images/high-level-workflow-diagram.png" alt="Triagen High-Level Workflow" width="420" />
</p>

---

## System Architecture

<p align="center">
  <img src="assets/images/arctecture-overview-diagram.png" alt="Triagen Architecture Overview" width="760" />
</p>

Triagen is structured as a monorepo deployed to **Google Cloud Run** (with **Docker Compose** for local development):

- **Frontend (`client/`)**: Next.js App Router (Server Components by default), Clerk authentication, Tailwind CSS v4, shadcn/ui, TanStack Query, and Zustand.
- **Backend API (`server/`)**: Domain-driven FastAPI service exposing versioned `/api/v1/` REST routes, SSE review progress streams, Clerk JWT verification, and GitHub/Clerk webhook endpoints.
- **Async Workers (`server/`)**: Celery workers backed by Redis queues (`reviews`, `reviews-priority`, `indexing`, `sync`, `cleanup`) executing the OpenAI multi-agent pipeline with exponential backoff retries and a dead-letter queue (DLQ).
- **Data & Vector Layer**:
  - **PostgreSQL 16** (Docker `postgres` locally / Cloud SQL in GCP) via async SQLAlchemy 2.0 & Alembic for multi-tenant data, reviews, findings, telemetry, and persistent memories.
  - **Redis 7** (Memorystore) for Celery brokering, caching, Pub/Sub streaming, temporary session memory, and per-org rate limiting.
  - **Pinecone Serverless** for on-demand per-repository code embeddings (`text-embedding-3-small`).
- **Infrastructure (`infrastructure/`)**: Terraform modules for GCP Cloud Run, Cloud SQL, Memorystore, Secret Manager, Artifact Registry, VPC Connector, and IAM.

---

## Multi-Agent Review Pipeline

Triagen uses a hybrid selection model (repository settings + dynamic triage) and splits model tiers for speed and cost efficiency:

| Agent | Model | Role |
|---|---|---|
| **Triage Agent** | `gpt-4o-mini` | Classifies PR size, type, and risk level; decides whether to skip, run a lightweight pass, or trigger full review. |
| **Security Agent** | `gpt-4o-mini` | Scans for OWASP Top 10 patterns, injection risks, exposed secrets, and risky dependency changes. |
| **Style Agent** | `gpt-4o-mini` | Reviews naming conventions, formatting, and repository linting/style standards. |
| **Test Coverage Agent** | `gpt-4o-mini` | Evaluates test-to-code ratio and identifies missing unit/edge-case tests. |
| **Codebase Context Agent** | `gpt-4o-mini` | Embeds changed & related files into Pinecone and enriches findings using repository, organization, and developer memory. |
| **Aggregator Agent** | `gpt-4o` | Synthesizes all agent outputs, removes duplicates, ranks severity (`critical`, `warning`, `suggestion`, `info`), and generates the final PR review. |

> **Extensible by design**: New agents only require a class implementing the base agent interface, a markdown prompt in `domains/agents/prompts/`, and registration in `AGENT_CONFIGS`. Extensibility hooks are also reserved for future **Duplication Detection** and **Architecture Consistency** agents.

---

## Codebase Context (RAG) & Memory

### On-Demand Per-PR RAG
Instead of continuously indexing entire repositories, Triagen indexes only what is relevant when a PR is opened:
- Fetches changed files alongside import targets, directory siblings, related test files, and package configs.
- Chunks code by function/class, embeds with `text-embedding-3-small`, and upserts to Pinecone under isolated `{org_id}/{repo_id}` namespaces.
- Queries top-K semantic matches during review and optionally cleans up PR-scoped vectors afterward.

### Multi-Tier Memory

| Memory Tier | Storage | Purpose | Example |
|---|---|---|---|
| **Temporary** | Redis (1h TTL) | Intermediate agent outputs per review session | Triage classification & partial findings |
| **Developer** | PostgreSQL (`developer_memories`) | Individual preferences & recurring feedback | *"Prefers functional style"* |
| **Repository** | PostgreSQL (`repo_memories`) | Repo architecture, conventions, and tech debt | *"Uses hexagonal architecture; auth lives in `/src/auth/`"* |
| **Organization** | PostgreSQL (`org_memories`) | Org-wide engineering policies & compliance | *"All public APIs must include OpenAPI docs"* |

---

## Key Capabilities

- **Inline GitHub PR Reviews**: Posts non-blocking (`COMMENT`) reviews with line-level annotations and severity-grouped summaries.
- **Multi-Tenant Isolation**: Strict `organization_id` row-level scoping across database tables, Pinecone namespaces, and API queries.
- **Resilient Execution**: Redis token-bucket rate limiting (default 100 reviews/hr per org), circuit breaker for GitHub API calls, idempotent webhook deduplication via `delivery_id`, and DLQ handling.
- **Role-Based Access Control**: Clerk organization roles (`admin`, `member`) paired with repository-level permissions.
- **Observability**: Structured JSON logs (`structlog`) with PII scrubbing, per-agent token/latency telemetry (`review_agent_runs`), and health/readiness probes (`/health`, `/ready`).

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | Next.js (App Router, RSC), React 19, TypeScript, Tailwind CSS v4, shadcn/ui, TanStack Query, Zustand, Clerk |
| **Backend** | Python 3.13+, FastAPI, Pydantic Settings, SQLAlchemy 2.0 (async), Alembic, `uv`, `structlog` |
| **AI & RAG** | OpenAI (`gpt-4o-mini`, `gpt-4o`, `text-embedding-3-small`), Pinecone Serverless |
| **Workers & Cache** | Celery 5, Redis 7 |
| **Database** | PostgreSQL 16 (`asyncpg`) |
| **Testing & Quality** | `pytest`, `ruff`, `mypy`, ESLint, Playwright |
| **Infra & CI/CD** | Docker, Docker Compose, Terraform, Google Cloud Platform (Cloud Run, Cloud SQL, Memorystore, Secret Manager), GitHub Actions |

---

## Repository Structure

```text
Triagen/
├── client/                     # Next.js frontend (App Router, dashboard, Playwright E2E)
├── server/                     # FastAPI backend, Celery workers, ADK agents, Alembic migrations
│   ├── src/server/
│   │   ├── domains/            # auth, webhooks, repositories, reviews, agents, memory, analytics, github
│   │   ├── infrastructure/     # database, redis, pinecone, celery_app, sse, rate_limiter, logging
│   │   └── workers/            # Celery task definitions
│   ├── migrations/             # Alembic database migrations
│   └── tests/                  # Unit & integration tests
├── infrastructure/
│   └── terraform/              # GCP modules & staging/production environments
├── scripts/                    # Setup, OpenAPI client generation, and DB seed scripts
├── assets/
│   ├── docs/implementation_plan.md
│   └── images/                 # Architecture & workflow diagrams
├── .github/workflows/          # CI and deployment workflows
├── docker-compose.yml          # Local stack (Redis, API, Celery Worker, Next.js Client)
├── Makefile                    # Common dev, lint, test, migration, and Terraform commands
└── LICENSE                     # MIT License
```

---

## Getting Started

### Prerequisites

- **Python 3.13+** and [`uv`](https://docs.astral.sh/uv/)
- **Node.js 20+** and `npm`
- **Docker & Docker Compose** (runs **PostgreSQL 16** and **Redis 7** locally — no manual DB install required)
- Accounts/keys for **Clerk**, a **GitHub App**, **OpenAI**, and **Pinecone**

### 1. Clone & Install Dependencies

```bash
git clone <your-repo-url>
cd Triagen
make install
```

### 2. Configure Environment Variables

Copy the backend example file and fill in your credentials:

```bash
cp server/.env.example server/.env
```

Create `client/.env.local` with your Clerk and API settings:

```bash
NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=pk_test_...
NEXT_PUBLIC_CLERK_SIGN_IN_URL=/sign-in
NEXT_PUBLIC_CLERK_SIGN_UP_URL=/sign-up
NEXT_PUBLIC_API_URL=http://localhost:8000
CLERK_SECRET_KEY=sk_test_...
```

> Refer to [`server/.env.example`](server/.env.example) and [Section 13 of the Implementation Plan](assets/docs/implementation_plan.md#13-configuration-environment-variables) for the full list of variables.

### 3. Run Database Migrations

```bash
make db-migrate
```

### 4. Start the Stack

**Option A — Docker Compose (recommended):**

```bash
make dev
```

**Option B — Run services individually:**

```bash
# Terminal 1: FastAPI backend (http://localhost:8000)
make dev-server

# Terminal 2: Celery worker
make dev-worker

# Terminal 3: Next.js frontend (http://localhost:3000)
make dev-client
```

*(Optional)* Seed demo review data once the API is running:

```bash
make seed-demo
```

### Useful Development Commands

| Command | Description |
|---|---|
| `make lint` | Run `ruff` (backend) and ESLint + `tsc --noEmit` (frontend) |
| `make format` | Auto-fix and format backend Python code with `ruff` |
| `make test` | Run backend `pytest` suite |
| `make test-coverage` | Run backend tests with coverage report |
| `make test-e2e` | Run Playwright E2E tests |
| `make openapi-sync` | Regenerate TypeScript API client from OpenAPI schema |
| `make tf-plan` / `make tf-apply` | Plan or apply GCP Terraform infrastructure |

---

## API Overview

All application endpoints are versioned under `/api/v1/`:

- **Users & Auth**: `/api/v1/users/me`, `/api/v1/users/me/organizations`
- **Webhooks**: `POST /api/v1/webhooks/github` (HMAC-SHA256), `POST /api/v1/webhooks/clerk` (Svix)
- **Organizations**: `/api/v1/organizations/:org_id`, members & settings
- **Repositories**: `/api/v1/organizations/:org_id/repositories` and per-repo agent `/config`
- **Pull Requests & Reviews**: `/pull-requests`, `/reviews/:review_id`, `/re-review`, and `/stream` (SSE)
- **Memory**: Org, repository, and developer memory endpoints
- **Analytics**: `/analytics/overview`, `/reviews`, `/agents`, `/developers`
- **GitHub App**: `/api/v1/github/install-url`, `/repositories`, `/repositories/connect`
- **Health**: `GET /health`, `GET /ready`

---

## Development Roadmap

1. **Phase 1 — Foundation**: Next.js + FastAPI + Docker Compose scaffolding, Alembic schema, Clerk auth sync, GitHub App installation, and CI pipeline.
2. **Phase 2 — Core Review Pipeline**: GitHub webhook receiver, Celery workers, Triage/Security/Style/Aggregator agents, inline PR comments, and SSE progress.
3. **Phase 3 — Full Multi-Agent Review**: Test Coverage Agent, parallel Celery `group()` execution, per-repo agent configuration, re-reviews, rate limiting, and circuit breaker.
4. **Phase 4 — Intelligence (RAG & Memory)**: Pinecone on-demand indexing, Codebase Context Agent, and developer/repo/org memory management.
5. **Phase 5 — Dashboard, Analytics & Production**: Analytics & usage insights, Terraform GCP deployment (staging & production), Playwright E2E tests, and monitoring/alerting.

---

## License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.
