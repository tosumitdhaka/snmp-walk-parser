# Trishul SNMP Suite — Performance Benchmarks (`v2.4.0`)

This document records the verified end-to-end performance benchmarks for **Trishul SNMP Suite `v2.4.0`** (`release/v2.4.0-hardening`), comparing three configurations on the same host:

1. **Before (`v2.3.0`)**: baseline `v2.3.0` suite with `trishul-smi 0.5.3` and `trishul-snmp 0.6.2`.
2. **Upgrade-Only (`v2.3.0` + upstream)**: unmodified `v2.3.0` suite code running on upgraded `trishul-smi 0.5.5` and `trishul-snmp 0.7.2`.
3. **After (`v2.4.0`)**: `v2.4.0` hardening release with `trishul-smi 0.6.0` and `trishul-snmp 0.7.2`.

## Executive v2.4.0 Performance Highlights

| Benchmark | Before (`v2.3.0`) | Upgrade-Only (`0.5.5`/`0.7.2`) | After (`v2.4.0` + `0.6.0`/`0.7.2`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|
| `import trishul_snmp` (cold) | `57.066 ms` | `2.579 ms` | **`3.011 ms`** | **18.95×** |
| `import trishul_smi` (cold) | `64.243 ms` | `2.900 ms` | **`3.203 ms`** | **20.06×** |
| `import app.main` (FastAPI startup) | `678.525 ms` (`84.27 MB` RSS) | `639.286 ms` (`84.82 MB` RSS) | **`587.799 ms`** (`77.16 MB` RSS) | **1.15×** (`-7.11 MB` RSS) |
| Cold MIB compile (warm Lark, cold `.tsmi`) | `235.191 ms` | `139.085 ms` | **`95.310 ms`** | **2.47×** |
| Bundle load (`eager` → `lazy`) | `2.937 ms` (eager) | `1.036 ms` (lazy) | **`1.011 ms`** (lazy) | **2.91×** |
| `RuntimeService.manager_get` (3 varbinds) | `6.926 ms` (`144.4 req/s`) | `7.866 ms` (`127.1 req/s`) | **`0.772 ms`** (`1,295.3 req/s`) | **8.97×** |
| `RuntimeService.manager_get_bulk` (`r=20`) | `7.498 ms` (`133.4 req/s`) | `8.170 ms` (`122.4 req/s`) | **`1.105 ms`** (`905.0 req/s`) | **6.79×** |
| `RuntimeService.manager_walk` (60 OIDs) | `17.257 ms` (`3,476.8 oids/s`) | `18.758 ms` (`3,198.6 oids/s`) | **`2.284 ms`** (`26,269.7 oids/s`) | **7.56×** |
| Direct reused `V2cManager` GET (3 varbinds) | `2.714 ms` (`368.5 req/s`) | `3.108 ms` (`321.8 req/s`) | **`0.181 ms`** (`5,524.9 req/s`) | **14.99×** |
| 20× concurrent GET (`per-call` → `SnmpClientPool`) | `61.509 ms` (`325.2 req/s`) | `62.736 ms` (`318.8 req/s`, 1 sock) | **`3.542 ms`** (`5,646.5 req/s`, 1 sock) | **17.37×** |

All latency values in the tables below are medians unless labeled otherwise (`p95`, `min`, `mean`).

## Environment & Methodology

- **OS / Kernel**: `Linux 6.12.105+ x86_64 GNU/Linux`
- **CPU**: `2` vCPUs
- **Python**: `3.11.2`
- **Core Packages**:
  - Baseline: `trishul-smi 0.5.3`, `trishul-snmp 0.6.2`
  - Upgrade-Only: `trishul-smi 0.5.5`, `trishul-snmp 0.7.2`
  - `v2.4.0`: `trishul-smi 0.6.0`, `trishul-snmp 0.7.2`
- **MIB Corpus**: 7 bundled starter MIBs in `backend/mibs_bundled/` (`IANAifType-MIB.txt`, `IF-MIB.mib`, `SNMP-FRAMEWORK-MIB.txt`, `SNMPv2-CONF.txt`, `SNMPv2-MIB.mib`, `SNMPv2-SMI.txt`, `SNMPv2-TC.txt`).
- **Live SNMP Target**: localhost UDP simulator responder serving `67` active MIB objects on loopback (`127.0.0.1`).
- **Warmup & Measured Iterations**:
  - Cold imports (`import trishul_snmp`, `import trishul_smi`, `import app.main`): `2` warmup + `9` measured isolated subprocesses (`n = 9`).
  - Cold MIB compilation (`compile_cold_all`, `compile_warm_lark_cold_tsmi`): `1` warmup + `5` measured isolated subprocesses (`n = 5`).
  - Warm-cache MIB compilation (`compile_warm_cache`): `2` warmup + `8` measured runs (`n = 8`).
  - Bundle loading (`load_bundle_eager`, `load_bundle_lazy`, `load_bundle_lazy_plus_1_lookup`) and `browser_service` lookups: `3` warmup + `25` measured runs (`n = 25`).
  - Live loopback SNMP:
    - `RuntimeService.manager_get` (3 varbinds) & `manager_get_bulk` (`max_repetitions=20`): `3` warmup + `25` measured runs (`n = 25`).
    - `RuntimeService.manager_walk` (60 OIDs): `3` warmup + `20` measured runs (`n = 20`).
    - Direct reused `V2cManager` GET (3 varbinds) & `SnmpClientPool` sequential GET: `10` warmup + `100` measured runs (`n = 100`).
    - Direct reused `V2cManager` bulkwalk (60 OIDs): `5` warmup + `30` measured runs (`n = 30`).
    - Per-call `V2cManager` cached-bundle GET: `5` warmup + `50` measured runs (`n = 50`).
    - 20× concurrent GET (`per-call` and `SnmpClientPool`): `3` warmup + `15` measured batches (`n = 15`).

## Detailed Benchmark Results

### 1. Cold Import & FastAPI Startup

| Metric (`n = 9`) | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0` + `0.6.0`/`0.7.2`) | Delta (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|
| `import trishul_snmp` (median / p95) | `57.066 ms` / `57.883 ms` | `2.579 ms` / `2.640 ms` | **`3.011 ms`** / `4.375 ms` | **18.95× faster** |
| `import trishul_snmp` (Peak RSS) | `21.95 MB` | `22.45 MB` | **`20.69 MB`** | `-1.26 MB` |
| `import trishul_smi` (median / p95) | `64.243 ms` / `65.018 ms` | `2.900 ms` / `2.964 ms` | **`3.203 ms`** / `3.811 ms` | **20.06× faster** |
| `import trishul_smi` (Peak RSS) | `24.07 MB` | `22.45 MB` | **`20.85 MB`** | `-3.22 MB` |
| `import app.main` (median / p95) | `678.525 ms` / `689.102 ms` | `639.286 ms` / `643.698 ms` | **`587.799 ms`** / `592.291 ms` | **1.15× faster** (`-90.7 ms`) |
| `import app.main` (Peak RSS) | `84.27 MB` (p95 `84.31 MB`) | `84.82 MB` (p95 `84.87 MB`) | **`77.16 MB`** (p95 `77.30 MB`) | **`-7.11 MB`** (`-8.4%`) |

### 2. MIB Compilation, Bundle Loading & Browser Service

| Metric | `n` | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0` + `0.6.0`/`0.7.2`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|---:|
| `compile_cold_all` (cold Lark + cold `.tsmi`) | 5 | `219.474 ms` (p95 `230.843 ms`) | `263.722 ms` (p95 `275.305 ms`) | **`276.047 ms`** (p95 `283.176 ms`) | `0.80×` |
| `compile_warm_lark_cold_tsmi` | 5 | `235.191 ms` (p95 `246.198 ms`) | `139.085 ms` (p95 `142.172 ms`) | **`95.310 ms`** (p95 `97.075 ms`) | **2.47×** |
| `compile_warm_cache` | 8 | `13.796 ms` (p95 `14.431 ms`) | `16.876 ms` (p95 `17.781 ms`) | **`14.739 ms`** (p95 `15.810 ms`) | `0.94×` |
| `load_bundle_eager` | 25 | `2.937 ms` (p95 `3.202 ms`) | `3.312 ms` (p95 `3.671 ms`) | **`3.286 ms`** (p95 `3.567 ms`) | `0.89×` |
| `load_bundle_lazy` | 25 | — *(not available in 0.5.3)* | `1.036 ms` (p95 `1.125 ms`) | **`1.011 ms`** (p95 `1.076 ms`) | **2.91×** *(vs eager baseline)* |
| `load_bundle_lazy_plus_1_lookup` | 25 | — *(not available in 0.5.3)* | `2.069 ms` (p95 `2.215 ms`) | **`2.031 ms`** (p95 `2.140 ms`) | **1.45×** *(vs eager baseline)* |
| `browser_service.get_module_tree()` (178 nodes) | 25 | `0.139 ms` (p95 `0.179 ms`) | `0.116 ms` (p95 `0.131 ms`) | **`0.118 ms`** (p95 `0.128 ms`) | **1.18×** |
| `browser_service.get_oid_tree()` (22 descendants) | 25 | `0.079 ms` (p95 `0.095 ms`) | `0.078 ms` (p95 `0.089 ms`) | **`0.061 ms`** (p95 `0.072 ms`) | **1.30×** |
| `browser_service.resolve()` (100× lookups) | 25 | `0.257 ms` (`389,105.1 ops/s`) | `0.278 ms` (`359,712.2 ops/s`) | **`0.265 ms`** (`377,358.5 ops/s`) | `0.97×` |

### 3. Live Loopback SNMP Runtime (67-Object Responder)

#### Suite `RuntimeService` End-to-End Operations

| Operation | `n` | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0` + `0.6.0`/`0.7.2`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|---:|
| `RuntimeService.manager_get` (3 varbinds) | 25 | `6.926 ms` (p95 `8.058 ms`, `144.4 req/s`) | `7.866 ms` (p95 `8.651 ms`, `127.1 req/s`) | **`0.772 ms`** (p95 `0.921 ms`, **`1,295.3 req/s`**) | **8.97×** |
| `RuntimeService.manager_get_bulk` (`r=20`) | 25 | `7.498 ms` (p95 `9.179 ms`, `133.4 req/s`) | `8.170 ms` (p95 `9.261 ms`, `122.4 req/s`) | **`1.105 ms`** (p95 `1.317 ms`, **`905.0 req/s`**) | **6.79×** |
| `RuntimeService.manager_walk` (60 OIDs) | 20 | `17.257 ms` (p95 `27.860 ms`, `57.9 walks/s`, `3,476.8 oids/s`) | `18.758 ms` (p95 `20.380 ms`, `53.3 walks/s`, `3,198.6 oids/s`) | **`2.284 ms`** (p95 `2.363 ms`, **`437.8 walks/s`**, **`26,269.7 oids/s`**) | **7.56×** |

#### Direct `V2cManager` & `SnmpClientPool` Throughput Against Suite Responder

| Benchmark | `n` | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0` + `0.6.0`/`0.7.2`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|---:|
| Direct reused `V2cManager` GET (3 varbinds) | 100 | `2.714 ms` (p95 `2.964 ms`, `368.5 req/s`) | `3.108 ms` (p95 `3.459 ms`, `321.8 req/s`) | **`0.181 ms`** (p95 `0.208 ms`, **`5,524.9 req/s`**) | **14.99×** |
| Direct reused `V2cManager` bulkwalk (60 OIDs) | 30 | `12.801 ms` (p95 `13.463 ms`, `78.1 walks/s`, `4,687.1 oids/s`) | `13.500 ms` (p95 `14.530 ms`, `74.1 walks/s`, `4,444.4 oids/s`) | **`1.266 ms`** (p95 `1.316 ms`, **`789.9 walks/s`**, **`47,393.4 oids/s`**) | **10.11×** |
| Per-call `V2cManager` (cached bundle) GET (3 vb) | 50 | `3.087 ms` (p95 `3.378 ms`, `323.9 req/s`) | `3.627 ms` (p95 `4.139 ms`, `275.7 req/s`) | **`0.578 ms`** (p95 `0.847 ms`, **`1,730.1 req/s`**) | **5.34×** |
| Per-call `V2cManager` 20× concurrent GET | 15 | `61.509 ms` (p95 `75.387 ms`, `325.2 req/s`) | `68.397 ms` (p95 `73.772 ms`, `292.4 req/s`) | **`7.289 ms`** (p95 `9.164 ms`, **`2,743.9 req/s`**) | **8.44×** |
| `SnmpClientPool` sequential GET (3 vb, `1` socket) | 100 | — *(new in 0.7.x)* | `3.091 ms` (p95 `3.628 ms`, `323.5 req/s`) | **`0.183 ms`** (p95 `0.197 ms`, **`5,464.5 req/s`**) | **16.89×** *(vs upgrade-only)* |
| `SnmpClientPool` 20× concurrent GET (`1` socket) | 15 | — *(new in 0.7.x)* | `62.736 ms` (p95 `65.471 ms`, `318.8 req/s`) | **`3.542 ms`** (p95 `3.756 ms`, **`5,646.5 req/s`**) | **17.71×** *(vs upgrade-only)* / **17.37×** *(vs baseline per-call)* |

## Why `v2.4.0` Unlocked the 7–9× Runtime Speedup

The **Upgrade-Only** column demonstrates an important engineering lesson: upgrading `trishul-smi` (`0.5.3 → 0.5.5` and now `0.6.0`) and `trishul-snmp` (`0.6.2 → 0.7.2`) immediately dropped cold library imports by **~19–20×** (`57–64 ms → 3.0–3.2 ms`) and warm-Lark compilation by **2.47×**, yet **did not improve live `RuntimeService` latency on its own** (`6.926 ms → 7.866 ms` on `manager_get`, `17.257 ms → 18.758 ms` on `manager_walk`).

Suite-side overhead completely masked upstream `trishul-snmp 0.7.2` wire speed until `v2.4.0` eliminated five bottlenecks across the backend:

1. **Eliminated per-call disk `load_bundle()` (`RT-01`)**: Previously, `RuntimeService._load_active_bundle()` deserialized the active `.tsmi` bundle from disk on every SNMP request (~`3 ms` of pure I/O and deserialization per call). `v2.4.0` reuses the in-memory `MibBundle` singleton from `backend/app/services/bundle_state.py`, invalidating only when `active_bundle_id` changes.
2. **Adopted `SnmpClientPool` (`RT-02`)**: Replaced per-request `async with V2cManager(...)` socket creation and teardown with a managed `SnmpClientPool` that multiplexes concurrent requests over a single shared UDP socket (`socket_count = 1`), cutting 20× concurrent GET batch latency from `61.509 ms` to `3.542 ms` (**17.37× faster**).
3. **Debounced stats broadcasts on the responder and WebSocket path (`API-01`)**: Previously, every incoming SNMP packet on the simulator responder triggered immediate stats/telemetry fan-out on the event loop, throttling even direct reused `V2cManager` requests against the local responder to ~`2.7–3.1 ms` per packet. Debouncing broadcasts and running concurrent bounded WS fan-out unlocked the responder to `0.181 ms` median (`5,524.9 req/s`).
4. **SQLite WAL mode & throttled session touches (`DB-01`)**: Enabled `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`, `PRAGMA synchronous=NORMAL`, and `PRAGMA foreign_keys=ON`, combined with throttled session activity writes so high-rate SNMP and trap workloads no longer stall on SQLite write locks.
5. **Lazy imports & lazy bundle loading (`RT-04`)**: Combined `trishul-smi 0.6.0` / `trishul-snmp 0.7.2` lazy top-level imports with `load_bundle(path, lazy=True)` at lifespan startup and bundle activation, reducing FastAPI startup (`import app.main`) by `90.7 ms` (`678.525 ms → 587.799 ms`), peak RSS by `7.11 MB` (`84.27 MB → 77.16 MB`), and bundle load time by **2.91×** (`2.937 ms → 1.011 ms`).

## `v2.5.0` Loopback Verification (`InProcessMibProvider`)

A follow-up loopback verification on `v2.5.0` (`release/v2.5.0-modularization`) confirmed that wiring `trishul-snmp-lab`'s `RuntimeService` directly to `InProcessMibProvider` eliminated remaining per-call bundle-lookup overhead on the same `67`-object localhost agent (`n = 20` measured iterations after `3` warmups):

| Operation (`67`-object localhost agent, `n = 20`, `3` warmups) | `v2.4.0` Baseline | `v2.5.0` (`InProcessMibProvider`) | Speedup (`v2.4.0 → v2.5.0`) |
|---|---:|---:|---:|
| `RuntimeService.manager_get` | `0.772 ms` (`1,295.3 req/s`, p95 `0.921 ms`) | **`0.294 ms`** (**`3,405.1 req/s`**, p95 `0.359 ms`) | **2.63×** |
| `RuntimeService.manager_walk` | `2.284 ms` (`437.8 walks/s`, p95 `2.363 ms`) | **`1.988 ms`** (**`503.1 walks/s`**, p95 `2.063 ms`) | **1.15×** |

## Unreleased Backend Optimization Benchmarks (#84, #87)

Measured on Linux (Python 3.11.2) comparing clean `main` baseline against the PR branch:

| Workload | Baseline (main) | PR Branch | Speedup |
|---|---:|---:|---:|
| Filtered OID index (`get_oid_tree`, 2,000 nodes, 50 calls) | 42.35 ms | **29.40 ms** | **1.44×** |
| `/api/mibs/objects` top-25 ranking (5,000 nodes, 50 queries) | 328.74 ms | **295.79 ms** | **1.11×** |
| Uploaded MIB source count (`rglob`, 200 files, 50 calls) | 56.66 ms | **1.67 ms** | **33.93×** |
| Event-loop max lag during `save_custom_data` (25 ms `fsync`) | 46.07 ms | **2.96 ms** | **15.56×** |

## Future Optimization Reference / Backlog

The following optimizations are tracked for post-`v2.4.0` releases:

- **Virtualized large MIB trees & walk tables**: Adopt row virtualization in `BrowserWorkspace` and `WalkerWorkspace` for multi-hundred-MIB corpora and 50,000+ varbind walks beyond current pagination/windowing.
- **Streaming walks via `iter_bulkwalk`**: Stream walk results incrementally from `trishul-snmp`'s async `iter_bulkwalk` iterator over WebSockets/SSE so operators see rows immediately on large device tables and can cancel mid-walk with zero wasted buffer allocation.
- **Per-upload permissive-mode overrides & warning UI badges**: Extend the suite-wide opt-in **Permissive MIB Validation** setting (`mib_permissive_mode`, shipped in `v2.4.0` with `trishul-smi 0.6.0` to fix Issue #44) with per-upload override controls and inline compiler warning badges in `MibsWorkspace`.

## Related Documentation

- [Documentation Home](index.md)
- [Architecture Overview](architecture_overview.md)
- [v2.5.0 UI/UX Polish Audit & v2.5.1 Plan](reviews/v2.5.0-ui-polish-audit-and-plan.md)
- [v2.4.0 Hardening & Remediation Plan](reviews/v2.4.0-remediation-plan.md)
- [v2.3.0 Comprehensive Audit](reviews/v2.3.0-comprehensive-audit.md)
