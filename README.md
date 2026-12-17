<div align="center">

# trishul-snmp-suite

**Self-hosted SNMP lab, MIB compiler/browser, and modular FastAPI telemetry workbench.**

[![GitHub Release](https://img.shields.io/github/v/release/tosumitdhaka/trishul-snmp-suite?style=flat&color=E8792A)](https://github.com/tosumitdhaka/trishul-snmp-suite/releases)
[![GHCR Latest](https://ghcr-badge.egpl.dev/tosumitdhaka/trishul-snmp-suite/latest_tag?trim=major&label=ghcr)](https://github.com/tosumitdhaka/trishul-snmp-suite/pkgs/container/trishul-snmp-suite)
[![GHCR Image Size](https://ghcr-badge.egpl.dev/tosumitdhaka/trishul-snmp-suite/size)](https://github.com/tosumitdhaka/trishul-snmp-suite/pkgs/container/trishul-snmp-suite)
[![CI](https://img.shields.io/github/actions/workflow/status/tosumitdhaka/trishul-snmp-suite/ci.yml?branch=main&style=flat&label=CI)](https://github.com/tosumitdhaka/trishul-snmp-suite/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/tosumitdhaka/trishul-snmp-suite?style=flat&color=16A34A)](LICENSE)

[![GitHub Stars](https://img.shields.io/github/stars/tosumitdhaka/trishul-snmp-suite?style=flat&logo=github&color=F59E0B)](https://github.com/tosumitdhaka/trishul-snmp-suite/stargazers)
[![trishul-smi monthly](https://img.shields.io/pypi/dm/trishul-smi?style=flat&label=trishul-smi%20monthly&color=0EA5E9)](https://pypistats.org/packages/trishul-smi)
[![trishul-snmp monthly](https://img.shields.io/pypi/dm/trishul-snmp?style=flat&label=trishul-snmp%20monthly&color=0EA5E9)](https://pypistats.org/packages/trishul-snmp)

**73 MiB container** · **7 workspaces** · **0.23 ms median GET (52× faster)** · **SQLite & PostgreSQL**

[Quick Start](#quick-start) · [Workspaces](#workspaces) · [Architecture](#architecture--embedding) · [Benchmarks](#benchmarks) · [Documentation](#documentation) · [Commercial Support](#commercial-support--consulting)

<sub>Part of the <a href="https://www.trishul-dev.com">Trishul Ecosystem</a> · Container registry: <a href="https://github.com/tosumitdhaka/trishul-snmp-suite/pkgs/container/trishul-snmp-suite">GHCR</a> · Docs: <a href="https://tosumitdhaka.github.io/trishul-snmp-suite/">GitHub Pages</a></sub>

</div>

<img src="./assets/cover.svg" alt="Trishul SNMP Suite" width="100%" />

**Trishul SNMP Suite** is a single-container, zero-Net-SNMP workbench for compiling and versioning vendor MIBs, browsing OID trees, simulating UDP SNMP agents, walking and parsing live subtrees, and receiving, replaying, or decoding traps and informs—built on FastAPI, React 19, `trishul-smi`, and `trishul-snmp`, and split into two embeddable backend packages (`trishul-mib-manager` and `trishul-snmp-lab`) with full PostgreSQL parity.

## Quick Start

### 1. 30-Second Disposable Local Lab

Test the built-in UDP simulator and walker with no external hardware or UDP port publishing:

```bash
docker run --rm -d --name trishul-lab -p 127.0.0.1:8980:8000 \
  ghcr.io/tosumitdhaka/trishul-snmp-suite:2.5.1
```

Once `http://localhost:8980/api/health` returns `{"status":"ok",...}`:

1. Open **`http://localhost:8980`** (API docs at `http://localhost:8980/docs`) and sign in with the [first-login credentials](docs/installation_guide.md#first-login), then rotate them in **Settings**.
2. In **Simulator**, set **Custom OID Overrides** to `{"1.3.6.1.2.1.1.5.0":"lab-switch-01"}`, click **Save**, and click **Start** on port `1061`.
3. In **Walk & Parse**, select **Local Sim**, set **Root OID / Symbol** to `1.3.6.1.2.1.1`, and click **Run Walk** to see `lab-switch-01` resolved against the active MIB bundle.

Stop and clean up anytime with `docker stop trishul-lab`.

[![Play the one-minute Trishul SNMP Suite local lab demo](./assets/snmp-suite-local-lab-poster.webp)](./assets/snmp-suite-local-lab.mp4?raw=true)

[Watch or download the full demo (1 minute, MP4)](./assets/snmp-suite-local-lab.mp4?raw=true)

Recorded in Trishul SNMP Suite v2.5.1 on loopback, without external hardware. The demo sets `sysName.0` to `lab-switch-01`, walks 14 entries from the system subtree, then sends and verifies a `coldStart` test trap.

### 2. Persistent Self-Hosted Deployment

For persistent MIB bundles, settings, and exposed UDP ports (`1061/udp` simulator, `1162/udp` trap receiver), use the installer or [`docker-compose.yml`](docker-compose.yml):

```bash
curl -LfsS -o install-trishul-snmp-suite.sh \
  https://raw.githubusercontent.com/tosumitdhaka/trishul-snmp-suite/main/install-trishul-snmp-suite.sh \
  && bash install-trishul-snmp-suite.sh up
```

<details>
<summary>Installer options, pinned releases, and local builds</summary>

The [installer](install-trishul-snmp-suite.sh) defaults to `:latest`; pass `--image` to pin a specific tag and `--platform` for `linux/amd64` or `linux/arm64`:

```bash
./install-trishul-snmp-suite.sh up --image ghcr.io/tosumitdhaka/trishul-snmp-suite:2.5.1
./install-trishul-snmp-suite.sh up --platform linux/arm64
./install-trishul-snmp-suite.sh up-local  # build and run current checkout
```

Environment overrides: `TRISHUL_IMAGE`, `DOCKER_PLATFORM`, `TRISHUL_DOCKER_PLATFORM`. See the [Installation Guide](docs/installation_guide.md) for Compose, TLS, PostgreSQL, backups, and upgrades.

</details>

## Workspaces

Seven focused workspaces in a light/dark React 19 UI with `⌘K` / `Ctrl+K` Command Palette and real-time `/api/ws` updates. Live lab workflows operate over **SNMPv2c** today (SNMPv1 walks and SNMPv3 UI parity are on the [roadmap](docs/roadmap.md); the underlying `trishul-snmp` library supports SNMPv1/v2c/v3).

| Workspace | Capabilities |
|---|---|
| **Overview** | Live runtime status pills, start/stop controls, 8-counter activity telemetry, recent live event stream, and quick workspace navigation |
| **Simulator** | UDP responder (`1061/udp`), JSON custom OID override editor with MIB OID picker, startup warnings, and exportable live traffic log |
| **Walk & Parse** | Root OID / symbol typeahead, flat/grouped/raw result tables, column sorting, inline search, walk cancellation, history, and JSON/CSV/TSV export |
| **Traps** | Listener (`1162/udp`), live-filtered trap catalog templates, varbind builder, Trap/Inform sending with ACK checks, paginated stream, replay overrides, and offline BER decoder |
| **MIB Browser** | Dual By-Module / By-OID trees (depth 1–5), symbol/OID resolution, formatted SMI constraint badges (`range`, `size`, `enums`, `bits`), and detail inspector |
| **MIB Manager** | Single-button upload with pre-flight non-MIB rejection, per-file add/remove, strict or permissive SMIv2 compilation (`mib_permissive_mode`), auto dependency fetch, per-module compile errors, content-hash bundle diffs, and one-click rollback |
| **Settings** | 4-section left-rail configuration: credential rotation with strength meter, persisted app defaults, configurable MIB upload limits, `@mib@` remote source validation, and stats reset/export |

<details>
<summary>UI Screenshots (all workspaces)</summary>

| Overview | Walk & Parse |
|---|---|
| ![Overview](./assets/snips/dashboard.png) | ![Walk & Parse](./assets/snips/walk-n-parse.png) |

| Traps | MIB Browser |
|---|---|
| ![Traps](./assets/snips/traps.png) | ![MIB Browser](./assets/snips/browser.png) |

| MIB Manager | Simulator |
|---|---|
| ![MIB Manager](./assets/snips/manager.png) | ![Simulator](./assets/snips/simulator.png) |

</details>

## Architecture & Embedding

Trishul SNMP Suite runs standalone in one container and exposes two mountable Python/FastAPI packages for embedding into larger FCAPS or network-operations portals with injectable `UserPrincipal`, `MibProvider`, and `EventBus` dependency injection:

```mermaid
flowchart LR
  UI["React 19 + Vite UI<br/>(MIB_API_BASE / SNMP_API_BASE)"]
  API["FastAPI Host App<br/>(REST + /api/ws)"]
  MIB["trishul-mib-manager<br/>trishul-smi 0.6.0 · .tsmi bundles"]
  LAB["trishul-snmp-lab<br/>trishul-snmp 0.7.2 · SnmpClientPool"]
  DB[("SQLite (WAL)<br/>or PostgreSQL (tsvector)")]
  UDP["UDP Runtime<br/>Simulator 1061/udp · Traps 1162/udp"]

  UI <-->|HTTP / WS| API
  API --> MIB
  API --> LAB
  MIB <-->|InProcessMibProvider + EventBus| LAB
  MIB --> DB
  LAB --> DB
  LAB <--> UDP
```

| Package / Layer | Location | Role |
|---|---|---|
| **`trishul-mib-manager`** | `backend/packages/trishul_mib_manager` | Embeddable MIB catalog, strict/permissive SMIv2 compilation, versioned `.tsmi` bundle lifecycle, `InProcessMibProvider`, and MIB Browser API |
| **`trishul-snmp-lab`** | `backend/packages/trishul_snmp_lab` | Mountable SNMP simulator, `SnmpClientPool` walker, trap/inform listener & replay engine, and BER decoder |
| **Storage & Migrations** | `backend/app/db`, `backend/alembic` | SQLite WAL (`backend/data/trishul_v2.sqlite3`) out of the box with full PostgreSQL parity (`NotificationSearchAdapter` / `tsvector` full-text search and Alembic migrations) |
| **Frontend** | `frontend/` | React 19, TypeScript, Vite, and Tailwind CSS v4 compiled into `frontend/dist` with configurable split API base paths (`MIB_API_BASE`, `SNMP_API_BASE`) |

## Benchmarks

Apples-to-apples comparison between the last pre-sprint release (**`v2.3.0`**, 2026-11-22, `trishul-smi 0.5.3` / `trishul-snmp 0.6.2`) and current **`v2.5.1`** (`trishul-smi 0.6.0` / `trishul-snmp 0.7.2`, `InProcessMibProvider`, `SnmpClientPool` on 1 shared UDP socket, lazy `.tsmi` loading, debounced WS stats, and SQLite WAL). Both versions were measured back-to-back on the same host (Linux 6.12 x86_64, 2 vCPU, Python 3.11.2) against the suite's 7 bundled starter MIBs and 108-object loopback UDP responder (`127.0.0.1`):

| Workload | Pre-Sprint (v2.3.0) | Current (v2.5.1) | v2.5.1 Throughput | Speedup |
|---|---:|---:|---:|---:|
| SNMP GET (3 varbinds) | 11.9 ms | **0.23 ms** | 4,348 req/s | **51.9×** |
| SNMP GETBULK (20 repetitions) | 17.7 ms | **0.66 ms** | 1,511 req/s | **26.7×** |
| SNMP Walk (105 OIDs) | 148.8 ms | **8.42 ms** | 12,470 OIDs/s | **17.7×** |
| 20× Concurrent GET | 506.3 ms | **10.0 ms** | 1,992 req/s | **50.4×** |
| Cold `.tsmi` Compile (7 MIBs) | 889 ms | **126.2 ms** | — | **7.0×** |
| Bundle Load (eager → lazy) | 11.0 ms | **1.84 ms** | — | **6.0×** |
| Cold `import trishul_snmp` | 205.6 ms | **19.2 ms** | — | **10.7×** |
| Cold `import trishul_smi` | 192.2 ms | **27.0 ms** | — | **7.1×** |
| FastAPI App Peak RSS (`app.main`) | 72.6 MB | **66.3 MB** | — | **−8.7%** |

> *Methodology:* Medians over n = 25 (`RuntimeService.manager_get`, `manager_get_bulk`, bundle load), n = 20 (`manager_walk`), n = 15 (20× concurrent `manager_get`), n = 9 (cold imports and `app.main` RSS; −6.3 MB delta), and n = 5 (warm-Lark `.tsmi` compile). Loopback medians isolate backend and SNMP wire performance without browser or WAN latency; pre-sprint throughputs were 83.7 req/s (GET), 56.5 req/s (GETBULK), 706 OIDs/s (walk), and 39.5 req/s (20× concurrent). Extended methodology lives in [docs/benchmarks.md](docs/benchmarks.md).

## Trishul SNMP Stack

Use `trishul-snmp-suite` for the self-hosted web workbench, or embed its standalone pure-Python libraries directly in your own services:

| Project | Role | Replaces |
|---|---|---|
| **[trishul-snmp-suite](https://github.com/tosumitdhaka/trishul-snmp-suite)** *(this repo)* | Self-hosted FastAPI + React 19 workbench & embeddable `trishul-mib-manager` / `trishul-snmp-lab` modules | iReasoning MIB Browser, `snmptrapd`, ad-hoc CLI scripts |
| **[trishul-snmp](https://github.com/tosumitdhaka/trishul-snmp)** ([PyPI](https://pypi.org/project/trishul-snmp/)) | Async pure-Python SNMPv1/v2c/v3 runtime, `SnmpClientPool`, trap/inform engine, and UDP agent simulator | `pysnmp`, `snmpsim`, Net-SNMP CLI |
| **[trishul-smi](https://github.com/tosumitdhaka/trishul-smi)** ([PyPI](https://pypi.org/project/trishul-smi/)) | Pure-Python SMIv1/SMIv2 MIB compiler, dependency resolver, `.tsmi` cache builder, and SARIF linter | `pysmi`, `smilint` |

## Documentation

| Core Guides | Operator Guides | Development & Release |
|---|---|---|
| [Docs Home](docs/index.md) | [MIB Manager Guide](docs/mib_manager_guide.md) | [Development Setup](docs/development_setup.md) |
| [Installation Guide](docs/installation_guide.md) | [MIB Browser Guide](docs/mib_browser_guide.md) | [Release Process](docs/release_process.md) |
| [First Steps](docs/first_steps.md) | [Simulator Guide](docs/snmp_simulator_guide.md) | [Roadmap](docs/roadmap.md) |
| [Workspaces](docs/workspaces.md) | [Walk & Parse Guide](docs/walker_guide.md) | [Issue Tracker](docs/issue_tracker.md) |
| [Architecture Overview](docs/architecture_overview.md) | [Traps Guide](docs/trap_manager_guide.md) | [GitHub Workflow](docs/github_workflow.md) |
| [API Reference](docs/api_reference.md) · [Benchmarks](docs/benchmarks.md) | | [Contributing](.github/CONTRIBUTING.md) |

## Development

Run the full verification suite from the repository root:

```bash
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
.venv/bin/python -m pytest backend/ -q
.venv/bin/python scripts/check_backend_coverage.py
docker build -t trishul-snmp-suite-local:rc .
```

## Roadmap

Upcoming milestones focus on protocol depth and operator ergonomics:

- Display hints, SMIv1 generic-trap decoding, and a compile-time MIB lint gate
- SNMPv1 walker support, SNMPv3 runtime/UI parity, and writable `SET` responder behavior
- Saved target profiles, system diagnostics, and portable bundle import/export

See [docs/roadmap.md](docs/roadmap.md), [docs/issue_tracker.md](docs/issue_tracker.md), and [docs/changelog.md](docs/changelog.md) for the maintained release record.

## Commercial Support & Consulting

Available for fixed-scope engineering sprints, architecture reviews, and 48-hour fixes built on Trishul SNMP Suite:

- **Vendor MIB onboarding & schema workflows**: strict or permissive SMIv2 compilation, custom bundle versioning/diffing, and MIB Browser integration via `trishul-mib-manager`.
- **SNMP simulation, walking & trap pipelines**: bespoke UDP agent responders, high-throughput walk/parse tooling, and trap/inform reception, replay, or BER decoding workflows via `trishul-snmp-lab`.
- **Production deployment & portal embedding**: PostgreSQL + SSO/RBAC integration (`UserPrincipal`, `MibProvider`, `EventBus`), hardened Docker rollouts, and custom FCAPS UI embedding.

Book a sprint or request support at **[trishul-dev.com/hire](https://www.trishul-dev.com/hire)** or email **[sumit.dhaka@trishul-dev.com](mailto:sumit.dhaka@trishul-dev.com)**.

## License

MIT. See [LICENSE](LICENSE).

<div align="center">
<sub>Built by <a href="https://www.trishul-dev.com">Trishul Dev</a> · Open-source network telemetry &amp; SNMP infrastructure</sub>
</div>
