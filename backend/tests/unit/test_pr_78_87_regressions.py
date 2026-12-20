from __future__ import annotations

import asyncio
import json
import socket
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.api.routes.ws import _extract_ws_token
from app.services import app_settings, browser_service, mibs_service, simulator_service, stats_service
from app.services.bundles import BundleServiceError
from app.services.history import EventHistoryService
from app.services.mib_mutations import ShellMibMutationService
from app.services.realtime import WebSocketManager
from app.services.state_store import StateStore


# ---------------------------------------------------------------------------
# #78: Per-connection WebSocket asyncio.Lock serializes concurrent sends
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_ws_manager_serializes_concurrent_sends_per_connection(monkeypatch):
    manager = WebSocketManager()
    in_flight = 0
    max_in_flight = 0
    sent: list[str] = []

    class FakeWebSocket:
        async def accept(self):
            return None

        async def send_text(self, text: str):
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            await asyncio.sleep(0.02)
            sent.append(text)
            in_flight -= 1

        async def close(self, code: int = 1000, reason: str = ""):
            return None

    class FakeSessionService:
        def __init__(self, _settings=None):
            pass

        def validate_token(self, token, touch=False):
            return True, "admin", None

    monkeypatch.setattr("app.services.realtime.SessionService", FakeSessionService)
    ws = FakeWebSocket()
    await manager.connect(ws, token="tok-1")

    await asyncio.gather(
        manager.broadcast({"type": "event", "seq": 1}),
        manager.broadcast({"type": "event", "seq": 2}),
        manager.send_text_to(ws, "pong"),
        manager.send_to(ws, {"type": "direct", "seq": 3}),
    )

    assert max_in_flight == 1
    assert len(sent) == 4


# ---------------------------------------------------------------------------
# #79: Failed MIB upload rolls back created files and restores overwrites
# ---------------------------------------------------------------------------
def test_mib_upload_rollback_on_compile_failure(tmp_path):
    upload_dir = tmp_path / "mibs"
    upload_dir.mkdir(parents=True)

    existing = upload_dir / "common" / "EXISTING-MIB.mib"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"ORIGINAL CONTENT")

    def _failing_compile(_req):
        raise BundleServiceError("Syntax error")

    svc = ShellMibMutationService(
        error_cls=RuntimeError,
        bundle_service=SimpleNamespace(compile_bundle=_failing_compile),
        session_factory=lambda: None,
        upload_dir=lambda: upload_dir,
        bundled_mibs_dir=tmp_path / "bundled",
        emit_operation_log=lambda *a, **kw: None,
        increment_counter=lambda *a, **kw: 0,
        load_mib_status=lambda: {},
        analyze_upload_batch=lambda uploaded, source_group=None: {
            "files": [
                {
                    "filename": name,
                    "valid": True,
                    "errors": [],
                    "target_relative_path": f"common/{name}",
                    "mib_name": Path(name).stem,
                }
                for name, _ in uploaded
            ],
            "can_upload": True,
            "global_missing_deps": [],
        },
        apply_upload_batch_policy=lambda *a, **kw: None,
        remote_fetch_policy=lambda: {"enabled": False, "sources": []},
        select_upload_targets=lambda batch, **kw: [f["mib_name"] for f in batch["files"]],
        normalize_source_group=lambda g: g or "common",
        reset_source_caches=lambda: None,
        compile_target_mib_names=lambda targets: targets,
        compile_source_dirs=lambda: [upload_dir],
        uploaded_bundle_label=lambda g: f"upload-{g}",
        materialize_cached_remote_modules=lambda *a, **kw: None,
        upload_result_rows=lambda **kw: [{"status": kw["status"], "mib_name": t} for t in kw["selected_targets"]],
        dependency_fetch_payload=lambda **kw: {"resolved": [], "failed": list(kw.get("failed") or [])},
        missing_dependencies_from_error=lambda _err: [],
        uploaded_mib_names=lambda: [],
        reload_uploaded_mibs=lambda: {},
        uploaded_target_path=lambda rel: upload_dir / rel,
        relative_upload_path=lambda p: str(p.relative_to(upload_dir)),
        prune_empty_upload_dirs=lambda start: None,
        active_source_map=lambda: {},
        promoted_active_sources=lambda: [],
        available_source_mib_names=lambda: [],
        mib_reload_count_key="stats.mib_reload_count",
    )

    result = svc.save_uploaded_mibs(
        [("NEW-BAD-MIB.mib", b"BAD"), ("EXISTING-MIB.mib", b"CORRUPTED")],
        source_group="common",
    )
    assert all(r["status"] == "failed" for r in result["results"])
    assert not (upload_dir / "common" / "NEW-BAD-MIB.mib").exists()
    assert existing.read_bytes() == b"ORIGINAL CONTENT"


# ---------------------------------------------------------------------------
# #80: Generation-guarded cache prevents stale reads overwriting fresh writes
# ---------------------------------------------------------------------------
def test_state_store_stale_snapshot_does_not_overwrite_fresh_write(isolated_db):
    session_factory = isolated_db["session_factory"]
    store = StateStore(session_factory)
    store.set_value("settings.simulator_port", 1061)

    entered_db = threading.Event()
    proceed_db = threading.Event()

    orig_factory = store._session_factory

    def _slow_first_factory():
        ctx = orig_factory()
        if not entered_db.is_set():
            entered_db.set()
            proceed_db.wait(timeout=2.0)
        return ctx

    store._session_factory = _slow_first_factory

    reader_result: dict = {}

    def _stale_reader():
        reader_result["snap"] = store.snapshot()

    t = threading.Thread(target=_stale_reader)
    t.start()
    assert entered_db.wait(timeout=2.0)

    # While reader is mid-flight, commit a newer value and invalidate cache.
    store._session_factory = orig_factory
    store.set_value("settings.simulator_port", 2061)

    # Release stale reader — it must NOT cache the stale 1061 value.
    proceed_db.set()
    t.join(timeout=2.0)

    fresh = store.snapshot()
    assert fresh["settings.simulator_port"] == 2061


def test_app_settings_stale_read_does_not_overwrite_fresh_update(isolated_db):
    settings = isolated_db["settings"]
    app_settings.reset_settings_read_cache()
    svc = app_settings.AppSettingsService(settings)
    svc.update_settings({"overview_refresh_interval_seconds": 10})
    app_settings.reset_settings_read_cache()

    entered_load = threading.Event()
    proceed_load = threading.Event()
    orig_resolved = svc._resolved_values
    stale_snapshot: list[dict] = []

    def _delayed_load(*args, **kwargs):
        data = orig_resolved(*args, **kwargs)
        entered_load.set()
        proceed_load.wait(timeout=2.0)
        return data

    # Start a stale reader thread that captures the old value (10) and pauses
    # before writing back to the cache.
    orig_method = svc._resolved_values
    svc._resolved_values = _delayed_load  # type: ignore[method-assign]

    def _reader():
        stale_snapshot.append(svc._cached_or_load_values())

    t = threading.Thread(target=_reader)
    t.start()
    assert entered_load.wait(timeout=2.0)

    # Restore original loader and commit a fresh update (42) while the stale
    # reader is paused mid-flight.
    svc._resolved_values = orig_method  # type: ignore[method-assign]
    svc.update_settings({"overview_refresh_interval_seconds": 42})

    # Release the stale reader; generation guard must prevent it from
    # overwriting the cache with the stale 10 value.
    proceed_load.set()
    t.join(timeout=2.0)

    assert not t.is_alive()
    assert stale_snapshot[0]["overview_refresh_interval_seconds"] == 10
    assert svc.get_int("overview_refresh_interval_seconds") == 42


# ---------------------------------------------------------------------------
# #81: SSRF checks fail closed on DNS error when requested & block IPv4-mapped
# ---------------------------------------------------------------------------
def test_ssrf_validation_blocks_dns_error_and_ipv4_mapped_loopback(monkeypatch):
    # IPv4-mapped IPv6 loopback must be rejected unconditionally
    _norm, err = app_settings.validate_remote_sources(["http://[::ffff:127.0.0.1]/@mib@"])
    assert err is not None

    # DNS OSError fails closed when fail_closed_on_dns_error=True
    def _raise_oserror(_host, _port):
        raise socket.gaierror("DNS failure")

    monkeypatch.setattr(socket, "getaddrinfo", _raise_oserror)
    _norm, err = app_settings.validate_remote_sources(
        ["https://rebind.example/@mib@"],
        fail_closed_on_dns_error=True,
    )
    assert err is not None
    assert "resolve" in err.lower()

    # Single URL helper blocks private redirect targets
    err_redirect = app_settings.validate_remote_url("http://169.254.169.254/latest/meta-data/")
    assert err_redirect is not None


# ---------------------------------------------------------------------------
# #82 & #84: save_custom_data persists BEFORE mutating responder & restores on error
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_save_custom_data_persists_before_mutating_responder(tmp_path, monkeypatch):
    settings = SimpleNamespace(config_dir=tmp_path / "cfg")
    settings.config_dir.mkdir(parents=True)
    custom_path = settings.config_dir / "custom_data.json"
    custom_path.write_text(json.dumps({"1.3.6.1.2.1.1.1.0": "old"}), encoding="utf-8")

    monkeypatch.setattr("app.services.bundle_state.get_bundle", lambda: None)
    monkeypatch.setattr(simulator_service, "_bundle_objects", lambda _s: [])
    monkeypatch.setattr(
        simulator_service,
        "_runtime_objects_from_custom_data",
        lambda payload, bundle=None, reject_invalid=False: (
            [{"target": k, "value": {"type": "octet-string", "value": str(v)}} for k, v in payload.items()],
            [],
        ),
    )
    monkeypatch.setattr(simulator_service, "_log", lambda *a, **kw: None)

    async def _noop_stats(*a, **kw):
        return None

    monkeypatch.setattr(simulator_service, "broadcast_stats", _noop_stats)

    # 1. Disk write failure must NOT mutate live responder
    called = {"set_responder_objects": False}

    class FakeRuntime:
        async def set_responder_objects(self, *, objects, replace=True):
            called["set_responder_objects"] = True

    def _boom_write(_path, _serialized):
        raise OSError("disk full")

    monkeypatch.setattr(simulator_service, "_write_custom_data_atomic", _boom_write)
    with pytest.raises(simulator_service.SimulatorError, match="Failed to persist"):
        await simulator_service.save_custom_data(
            {"1.3.6.1.2.1.1.1.0": "new"},
            settings=settings,
            runtime_service=FakeRuntime(),
        )
    assert called["set_responder_objects"] is False

    # 2. Responder failure must restore previous custom_data.json
    from app.services.runtime import RuntimeServiceError

    monkeypatch.undo()
    monkeypatch.setattr("app.services.bundle_state.get_bundle", lambda: None)
    monkeypatch.setattr(simulator_service, "_bundle_objects", lambda _s: [])
    monkeypatch.setattr(
        simulator_service,
        "_runtime_objects_from_custom_data",
        lambda payload, bundle=None, reject_invalid=False: (
            [{"target": k, "value": {"type": "octet-string", "value": str(v)}} for k, v in payload.items()],
            [],
        ),
    )
    monkeypatch.setattr(simulator_service, "_log", lambda *a, **kw: None)

    class FailingRuntime:
        async def set_responder_objects(self, *, objects, replace=True):
            raise RuntimeServiceError("responder error")

    with pytest.raises(simulator_service.SimulatorError, match="responder error"):
        await simulator_service.save_custom_data(
            {"1.3.6.1.2.1.1.1.0": "new"},
            settings=settings,
            runtime_service=FailingRuntime(),
        )
    assert json.loads(custom_path.read_text(encoding="utf-8")) == {"1.3.6.1.2.1.1.1.0": "old"}


# ---------------------------------------------------------------------------
# #83: CSV formula injection, escaped APP_VERSION, WS token extraction
# ---------------------------------------------------------------------------
def test_csv_export_neutralizes_formula_injection(isolated_db, monkeypatch):
    settings = isolated_db["settings"]
    monkeypatch.setattr(
        mibs_service,
        "export_catalog",
        lambda **kw: {
            "metadata": {"bundle_label": "=CMD|' /C calc'!A0", "bundle_key": "+1+1"},
            "summary": {"note": "@SUM(1+1)"},
            "filters": {"q": "-2+3"},
        },
    )
    result = mibs_service.export_catalog_file(
        export_type="summary",
        format="csv",
        settings=settings,
        state=MagicMock(),
        bundle_service=MagicMock(),
    )
    text = result["content"].decode("utf-8")
    assert "'=CMD|' /C calc'!A0" in text
    assert "'+1+1" in text
    assert "'@SUM(1+1)" in text
    assert "'-2+3" in text


def test_ws_token_extraction_prefers_headers_over_query():
    ws_bearer = SimpleNamespace(
        headers={"authorization": "Bearer hdr-tok"},
        query_params={"token": "query-tok"},
    )
    assert _extract_ws_token(ws_bearer) == ("hdr-tok", None)

    ws_proto = SimpleNamespace(
        headers={"sec-websocket-protocol": "bearer.proto-tok"},
        query_params={"token": "query-tok"},
    )
    assert _extract_ws_token(ws_proto) == ("proto-tok", "bearer.proto-tok")

    ws_query = SimpleNamespace(
        headers={},
        query_params={"token": "query-tok"},
    )
    assert _extract_ws_token(ws_query) == ("query-tok", None)


def test_placeholder_html_escapes_app_version(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.core.config import reset_settings_cache
    from app.main import create_app

    monkeypatch.setenv("APP_VERSION", '<script>alert("xss")</script>')
    monkeypatch.setenv("TRISHUL_FRONTEND_DIST", str(tmp_path / "nonexistent-dist"))
    reset_settings_cache()
    try:
        client = TestClient(create_app())
        resp = client.get("/")
        assert resp.status_code == 200
        assert "<script>alert" not in resp.text
        assert "&lt;script&gt;" in resp.text
    finally:
        reset_settings_cache()


# ---------------------------------------------------------------------------
# #85: EventHistoryService.prune_old_events respects retention cap
# ---------------------------------------------------------------------------
def test_event_history_prune_old_events_caps_rows(isolated_db):
    settings = isolated_db["settings"]
    settings.history_max_rows = 3
    svc = EventHistoryService(settings)
    for i in range(5):
        svc.record_event(
            direction="received",
            pdu_type="trap",
            notification_name=f"trap-{i}",
            notification_oid=f"1.3.6.1.4.1.999.{i}",
            event={"varbinds": []},
        )
    deleted = svc.prune_old_events(3)
    assert deleted == 2
    remaining = svc.list_events(limit=10)["items"]
    assert len(remaining) == 3


# ---------------------------------------------------------------------------
# #87: Cached filtered OID index and TTL-cached stats rglob count
# ---------------------------------------------------------------------------
def test_browser_oid_index_cache_caches_filtered_queries():
    browser_service.invalidate_oid_index_cache()
    calls = {"iter_objects": 0}

    class FakeNode:
        def __init__(self, oid, module, name):
            self.oid = oid
            self.module = module
            self.name = name
            self.object_type = "OBJECT-TYPE"
            self.nodetype = "scalar"
            self.syntax = "DisplayString"
            self.constraints = None
            self.description = ""

    nodes = [
        FakeNode((1, 3, 6, 1, 2, 1, 1, 1), "SNMPv2-MIB", "sysDescr"),
        FakeNode((1, 3, 6, 1, 2, 1, 2, 1), "IF-MIB", "ifNumber"),
    ]

    class FakeBundle:
        def iter_objects(self, module=None):
            calls["iter_objects"] += 1
            return [n for n in nodes if module is None or n.module == module]

        def iter_notifications(self, module=None):
            return []

    bundle = FakeBundle()
    browser_service._get_bundle_oid_index(bundle, module="IF-MIB", type_filter=None)
    browser_service._get_bundle_oid_index(bundle, module="IF-MIB", type_filter=None)
    assert calls["iter_objects"] == 1

    browser_service.invalidate_oid_index_cache()
    browser_service._get_bundle_oid_index(bundle, module="IF-MIB", type_filter=None)
    assert calls["iter_objects"] == 2


def test_stats_upload_count_cache_avoids_repeated_rglob(tmp_path, monkeypatch):
    stats_service.invalidate_upload_count_cache()
    mib_dir = tmp_path / "mibs"
    mib_dir.mkdir()
    (mib_dir / "A-MIB.mib").write_text("A")
    scan_calls = {"count": 0}
    orig = stats_service._count_uploaded_sources

    def _counting_scan(root):
        scan_calls["count"] += 1
        return orig(root)

    monkeypatch.setattr(stats_service, "_count_uploaded_sources", _counting_scan)
    assert stats_service._count_uploaded_sources_cached(mib_dir) == 1
    assert stats_service._count_uploaded_sources_cached(mib_dir) == 1
    assert scan_calls["count"] == 1

    stats_service.invalidate_upload_count_cache()
    assert stats_service._count_uploaded_sources_cached(mib_dir) == 1
    assert scan_calls["count"] == 2


@pytest.mark.asyncio
async def test_ws_connect_echoes_negotiated_subprotocol():
    accepted: list[tuple[tuple, dict]] = []

    class FakeWS:
        async def accept(self, *args, **kwargs):
            accepted.append((args, kwargs))

    manager = WebSocketManager()
    ws_with_proto = FakeWS()
    await manager.connect(ws_with_proto, token="tok1", subprotocol="bearer.tok1")
    assert accepted[-1] == ((), {"subprotocol": "bearer.tok1"})

    ws_plain = FakeWS()
    await manager.connect(ws_plain, token="tok2")
    assert accepted[-1] == ((), {})


def test_bundle_state_set_bundle_invalidates_oid_index_cache():
    from app.services import bundle_state

    calls = {"iter_objects": 0}

    class FakeBundle:
        def iter_objects(self, module=None):
            calls["iter_objects"] += 1
            return []

        def iter_notifications(self, module=None):
            return []

    bundle = FakeBundle()
    browser_service._get_bundle_oid_index(bundle, module=None, type_filter=None)
    assert calls["iter_objects"] == 1

    bundle_state.set_bundle(bundle, bundle_set_id=1)
    browser_service._get_bundle_oid_index(bundle, module=None, type_filter=None)
    assert calls["iter_objects"] == 2
    bundle_state.set_bundle(None)


def test_history_write_counters_isolated_per_database_url():
    with EventHistoryService._write_counters_lock:
        EventHistoryService._write_counters.clear()

    svc_a = EventHistoryService.__new__(EventHistoryService)
    svc_a.settings = SimpleNamespace(database_url="sqlite:///a.db")
    svc_b = EventHistoryService.__new__(EventHistoryService)
    svc_b.settings = SimpleNamespace(database_url="sqlite:///b.db")

    svc_a._maybe_prune(100)
    svc_a._maybe_prune(100)
    svc_b._maybe_prune(100)

    with EventHistoryService._write_counters_lock:
        assert EventHistoryService._write_counters["sqlite:///a.db"] == 2
        assert EventHistoryService._write_counters["sqlite:///b.db"] == 1


@pytest.mark.asyncio
async def test_save_custom_data_serializes_concurrent_calls(tmp_path, monkeypatch):
    settings = SimpleNamespace(config_dir=tmp_path / "cfg")
    settings.config_dir.mkdir(parents=True)

    monkeypatch.setattr("app.services.bundle_state.get_bundle", lambda: None)
    monkeypatch.setattr(simulator_service, "_bundle_objects", lambda _s: [])
    monkeypatch.setattr(
        simulator_service,
        "_runtime_objects_from_custom_data",
        lambda payload, bundle=None, reject_invalid=True: ([], []),
    )

    async def _noop_broadcast(*args, **kwargs):
        return None

    monkeypatch.setattr(simulator_service, "broadcast_stats", _noop_broadcast)
    monkeypatch.setattr(simulator_service, "_log", lambda *args, **kwargs: None)

    active = 0
    max_active = 0

    class FakeRuntime:
        async def set_responder_objects(self, *, objects, replace=True):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.05)
            active -= 1

    rt = FakeRuntime()
    await asyncio.gather(
        simulator_service.save_custom_data({"1.3.6.1.2.1.1.1.0": "one"}, settings=settings, runtime_service=rt),
        simulator_service.save_custom_data({"1.3.6.1.2.1.1.1.0": "two"}, settings=settings, runtime_service=rt),
    )
    assert max_active == 1
