<div align="center">

# Trishul SNMP Suite

**Test an SNMPv2c integration without a physical device.**

[![GitHub Release](https://img.shields.io/github/v/release/tosumitdhaka/trishul-snmp-suite?style=flat&color=E8792A)](https://github.com/tosumitdhaka/trishul-snmp-suite/releases)
[![SNMPv2c lab](https://img.shields.io/badge/SNMP-v2c-2563EB?style=flat)](#workspaces)
[![CI](https://img.shields.io/github/actions/workflow/status/tosumitdhaka/trishul-snmp-suite/ci.yml?branch=main&style=flat&label=CI)](https://github.com/tosumitdhaka/trishul-snmp-suite/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/tosumitdhaka/trishul-snmp-suite?style=flat&color=16A34A)](LICENSE)

[![GHCR tag](https://ghcr-badge.egpl.dev/tosumitdhaka/trishul-snmp-suite/latest_tag?trim=major&label=ghcr)](https://github.com/tosumitdhaka/trishul-snmp-suite/pkgs/container/trishul-snmp-suite)
[![GHCR image size](https://ghcr-badge.egpl.dev/tosumitdhaka/trishul-snmp-suite/size)](https://github.com/tosumitdhaka/trishul-snmp-suite/pkgs/container/trishul-snmp-suite)

**[7 workspaces](#workspaces)** · **[0.294 ms median GET](docs/benchmarks.md)** on a local 67-object simulator (v2.5.0)

[Quick start](#quick-start) · [Workspaces](#workspaces) · [Performance](#performance) · [Docs](https://tosumitdhaka.github.io/trishul-snmp-suite/)

<sub>Part of the <a href="https://www.trishul-dev.com/">Trishul Ecosystem</a></sub>

</div>

Start a simulated agent, walk its data, and inspect the results in your browser. The same self-hosted lab lets you compile vendor MIBs, look up OIDs, and test traps and informs.

![Walk & Parse showing a table of SNMP results](assets/snips/walk-n-parse.png)

## Quick Start

Try the built-in simulator with Docker and a free TCP port `8980`. This command runs a disposable lab on your machine. The walker and simulator share a container, so you don't need to publish any UDP ports.

```sh
docker run --rm -d --name trishul-lab -p 127.0.0.1:8980:8000 ghcr.io/tosumitdhaka/trishul-snmp-suite:2.5.1
```

Once the [health endpoint](http://localhost:8980/api/health) returns `"status":"ok"`:

1. Open [the lab](http://localhost:8980) and sign in using the [first-login credentials](docs/installation_guide.md#first-login). Change them in **Settings**, then sign in again.
2. In **Simulator**, set **Custom OID Overrides** to `{"1.3.6.1.2.1.1.5.0":"lab-switch-01"}`. Choose **Save**, then **Start** on port `1061` with the default lab community.
3. In **Walk & Parse**, choose **Local Sim**. Set **Root OID / Symbol** to `1.3.6.1.2.1.1` and select **Run Walk**. Look for `lab-switch-01` in the results.

When you're done, `docker stop trishul-lab` removes the demo container and its data.

### Persistent installation

To keep MIBs and settings between runs, use the [installation guide](docs/installation_guide.md). It covers the installer, Docker Compose, port mappings, TLS, backups, and upgrades. The running app serves [API documentation](http://localhost:8980/docs) on the same port.

<details>
<summary>Installer, local builds, and platform options</summary>

From a local checkout, choose one of the following:

```bash
./install-trishul-snmp-suite.sh up        # run the published image
./install-trishul-snmp-suite.sh up-local  # build and run this checkout
```

The [installer](install-trishul-snmp-suite.sh) pulls `:latest` by default, even when you download the script from a release tag. Use `--image` to select a specific image tag and `--platform` to select `linux/amd64` or `linux/arm64`:

```bash
./install-trishul-snmp-suite.sh up --image ghcr.io/tosumitdhaka/trishul-snmp-suite:2.5.1
./install-trishul-snmp-suite.sh up --platform linux/arm64
./install-trishul-snmp-suite.sh up-local --image trishul-snmp-suite-local:test --platform linux/amd64
```

Environment overrides: `TRISHUL_IMAGE`, `DOCKER_PLATFORM`, `TRISHUL_DOCKER_PLATFORM`.

</details>

## Workspaces

The suite's live lab workflows use **SNMPv2c**. SNMPv1 walks and SNMPv3 support in the web UI are on the [roadmap](docs/roadmap.md).

| Workspace | What you can do |
|---|---|
| **Overview** | Check service status and activity counters, start or stop services, and follow live events. |
| **Simulator** | Run a UDP responder, override individual OIDs with JSON, and inspect request logs. |
| **Walk & Parse** | Walk a subtree, filter or group results, export data, and revisit earlier walks. |
| **Traps** | Receive and replay traps, check inform acknowledgements, and decode offline BER data. |
| **MIB Browser** | Browse by module or OID, resolve symbols, and inspect types and constraints. |
| **MIB Manager** | Upload and compile MIBs, fetch dependencies, compare bundles, and roll back changes. |
| **Settings** | Change credentials, configure defaults, and export or reset statistics. |

<details>
<summary>Demo and screenshots</summary>

![Trishul SNMP Suite Demo](./assets/trishul_snmp_demo.gif)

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

## Performance

These are median backend timings against a local simulator with 67 objects, not browser or real-network latencies. The [benchmark report](docs/benchmarks.md) includes the hardware, workloads, and sample sizes.

| Operation | v2.3.0 | v2.4.0 | Speedup |
|---|---:|---:|---:|
| GET (3 varbinds) | 6.926 ms | 0.772 ms | 8.97× |
| Walk (60 OIDs) | 17.257 ms | 2.284 ms | 7.56× |
| Batch of 20 concurrent GETs (per-call clients vs. pooled socket) | 61.509 ms | 3.542 ms | 17.37× |

A separate v2.5.0 run measured the effect of using the in-process MIB provider over 20 iterations after three warmups:

| Operation | v2.4.0 | v2.5.0 | Speedup |
|---|---:|---:|---:|
| GET | 0.772 ms | 0.294 ms | 2.63× |
| Walk | 2.284 ms | 1.988 ms | 1.15× |

## Trishul SNMP Stack

Use the suite for the web lab. For Python applications, the two underlying libraries are also available separately:

| Project | Role |
|---|---|
| [trishul-snmp](https://github.com/tosumitdhaka/trishul-snmp) ([PyPI](https://pypi.org/project/trishul-snmp/)) | Async SNMP runtime, client pool, notifications, and agent simulation. The library's protocol support is broader than the suite's UI. |
| [trishul-smi](https://github.com/tosumitdhaka/trishul-smi) ([PyPI](https://pypi.org/project/trishul-smi/)) | SMIv1/SMIv2 MIB compiler, dependency resolver, `.tsmi` cache builder, and SARIF linter. |

## Architecture & Embedding

Trishul SNMP Suite runs standalone in a single container and also exposes two modular backend packages for embedding into larger FCAPS / network-operations portals:

- **Backend (`backend/app`)**: FastAPI + `/api/ws` real-time event stream, split into `trishul-mib-manager` and `trishul-snmp-lab` with injectable `UserPrincipal` auth, `MibProvider`, and `EventBus` dependency injection.
- **Storage**: SQLite (`backend/data/trishul_v2.sqlite3`) by default, with optional PostgreSQL support (`NotificationSearchAdapter` / `tsvector` search and Alembic migrations).
- **Frontend (`frontend/`)**: React 19, Vite, TypeScript, and Tailwind CSS v4 compiled into `frontend/dist` with configurable API base paths (`MIB_API_BASE` / `SNMP_API_BASE`).
- **Artifacts**: Versioned MIB bundles (`backend/data/bundles/sets/`), `.tsmi` cache (`backend/data/bundles/cache/tsmi/`), and simulator overrides (`backend/data/configs/custom_data.json`).

## Documentation

Start with:

- [Docs Home](docs/index.md)
- [Installation Guide](docs/installation_guide.md)
- [First Steps](docs/first_steps.md)
- [Workspaces](docs/workspaces.md)
- [Architecture Overview](docs/architecture_overview.md)
- [API Reference](docs/api_reference.md)
- [Benchmarks](docs/benchmarks.md)

Operator guides:

- [MIB Manager Guide](docs/mib_manager_guide.md)
- [MIB Browser Guide](docs/mib_browser_guide.md)
- [Simulator Guide](docs/snmp_simulator_guide.md)
- [Walk & Parse Guide](docs/walker_guide.md)
- [Traps Guide](docs/trap_manager_guide.md)

Development and release:

- [Development Setup](docs/development_setup.md)
- [Release Process](docs/release_process.md)
- [Roadmap](docs/roadmap.md)
- [Issue Tracker](docs/issue_tracker.md)
- [GitHub Workflow](docs/github_workflow.md)

## Development

Verification commands from the repository root:

```bash
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
.venv/bin/python -m pytest backend/ -q
.venv/bin/python scripts/check_backend_coverage.py
docker build -t trishul-snmp-suite-local:rc .
```

Local Docker validation:

```bash
./install-trishul-snmp-suite.sh up-local
./install-trishul-snmp-suite.sh logs
./install-trishul-snmp-suite.sh status
```

## Roadmap

Upcoming milestones focus on protocol depth and operator ergonomics:

- Display hints, SMIv1 generic-trap decoding, and a compile-time MIB lint gate
- SNMPv1 walker support, SNMPv3 runtime/UI parity, and writable `SET` responder behavior
- Saved target profiles, system diagnostics, and portable bundle import/export

See [docs/roadmap.md](docs/roadmap.md), [docs/issue_tracker.md](docs/issue_tracker.md), and [docs/changelog.md](docs/changelog.md) for the maintained release record.

## Contributing

Contributions are welcome.

Useful starting points:

- [docs/development_setup.md](docs/development_setup.md)
- [docs/github_workflow.md](docs/github_workflow.md)
- [docs/issue_tracker.md](docs/issue_tracker.md)
- [.github/CONTRIBUTING.md](.github/CONTRIBUTING.md)

## Commercial Support & Custom Work

Part of the [Trishul ecosystem](https://www.trishul-dev.com).

Available for fixed-scope engineering sprints, architecture reviews, and 48-hour fixes built on Trishul SNMP Suite:

- **Vendor MIB onboarding & schema workflows**: strict or permissive SMIv2 compilation, custom bundle versioning/diffing, and MIB Browser integration via `trishul-mib-manager`.
- **SNMP simulation, walking & trap pipelines**: bespoke UDP agent responders, high-throughput walk/parse tooling, and trap/inform reception, replay, or BER decoding workflows via `trishul-snmp-lab`.
- **Production deployment & portal embedding**: PostgreSQL + SSO/RBAC integration (`UserPrincipal`, `MibProvider`, `EventBus`), hardened Docker rollouts, and custom FCAPS UI embedding.

Book a sprint or request support at [trishul-dev.com/hire](https://www.trishul-dev.com/hire) or email [sumit.dhaka@trishul-dev.com](mailto:sumit.dhaka@trishul-dev.com).

## License

MIT. See [LICENSE](LICENSE).
