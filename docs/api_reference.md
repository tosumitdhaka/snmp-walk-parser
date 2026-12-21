# API Reference

This is the practical API reference for the current `2.5.1` runtime.

For complete request and response schemas, use the OpenAPI document served by
the running app at `/docs`.

## API Surface

All operator-facing routes are under `/api/...`. There is one unified API —
no separate `v2` surface for simulator, catalog, runtime, or history.

## Public Endpoints

- `GET /api/meta` — product metadata (`name`, `version`, `author`, `description`)
- `GET /api/health` — basic health check (`status`, `service`, `version`, `time`)
- `GET /api/healthz/ui` — operator shell probe (`{"status": "ok"}`)

## WebSocket

`GET /api/ws?token=<session-token>` — WebSocket handshake

The browser sends `ping` keepalives; the server replies with `pong`.

Server push message types:

- `full_state` — sent on connect; snapshot of simulator, traps, stats, and mibs
- `status` — simulator and trap receiver running state
- `stats` — current counters
- `mibs` — loaded MIB summary
- `trap` — new trap received
- `simulator_log` — new simulator activity entry
- `reauth_required` — sent with `{"type": "reauth_required", "reason": "credentials_updated"}` before closing the socket (`4001`) when operator credentials are rotated and active sessions are invalidated

## Session And Settings

- `POST /api/settings/login` — authenticate; returns `{token, username}`
- `POST /api/settings/logout`
- `GET /api/settings/check` — validate active token
- `POST /api/settings/auth` — rotate credentials (body: `{"current_password": "...", "username": "...", "password": "..."}`); invalidates all sessions and broadcasts `reauth_required`
- `GET /api/settings/app` — read operator app settings (including `restart_required`)
- `POST /api/settings/app` — update operator app settings

Login request:
```json
{"username": "admin", "password": "admin123"}
```

All authenticated endpoints require `X-Auth-Token: <token>` header.

## Stats

- `GET /api/stats` / `GET /api/stats/` — aggregated stats (simulator, traps, walker, mibs)
- `DELETE /api/stats` / `DELETE /api/stats/` — reset counters

## Simulator

- `GET /api/simulator/status`
- `POST /api/simulator/start` — `{"port": 1061, "community": "public"}`
- `POST /api/simulator/stop`
- `POST /api/simulator/restart`
- `GET /api/simulator/data` — read custom OID overrides
- `POST /api/simulator/data` — save custom OID overrides
- `GET /api/simulator/logs?limit=200` — recent activity log
- `DELETE /api/simulator/logs` — clear activity log

## Walk

- `POST /api/walk/execute`

```json
{
  "target": "127.0.0.1",
  "port": 161,
  "community": "public",
  "oid": "1.3.6.1.2.1.1",
  "parse": true,
  "use_mibs": true,
  "json_format": "flat",
  "timeout_ms": 2000,
  "retries": 1
}
```

Optional fields:
- `port`: `161` (default, `1`–`65535`; use `1061` for the local simulator)
- `json_format`: `"flat"` (default) or `"grouped"`
- `timeout_ms`: `2000` (default, `500`–`10000`)
- `retries`: `1` (default, `0`–`5`)

## Traps

- `GET /api/traps/status`
- `POST /api/traps/start` — `{"port": 1162, "community": "public", "resolve_mibs": true}`
- `POST /api/traps/stop`
- `POST /api/traps/send` — send an SNMPv2c Trap
- `POST /api/traps/send-inform` — send an SNMPv2c Inform and wait for acknowledgement
- `POST /api/traps/replay/{event_id}` — replay a stored notification event with optional overrides (`host`, `port`, `community`, `timeout`, `retries`)
- `POST /api/traps/decode` — decode an offline `hex` or `base64` BER notification payload (`{"payload": "...", "encoding": "hex", "source_host": "...", "source_port": 1162}`)
- `POST /api/traps/resolve-mibs` — toggle live `resolve_mibs` preference without restarting the listener (`{"resolve_mibs": true}`)
- `GET /api/traps` / `GET /api/traps/?limit=100&offset=0` — list recent received trap events (`limit` `1`–`200`, `offset` `>= 0`)
- `DELETE /api/traps` / `DELETE /api/traps/` — clear all received events
- `DELETE /api/traps/{event_id}` — delete a single received trap event

Send Trap / Inform request (`POST /api/traps/send` and `POST /api/traps/send-inform`):
```json
{
  "target": "127.0.0.1",
  "port": 1162,
  "community": "public",
  "oid": "IF-MIB::linkDown",
  "varbinds": [
    {"oid": "1.3.6.1.2.1.2.2.1.1.1", "type": "Integer", "value": 1}
  ]
}
```

## Bundles

- `GET /api/bundles` — list compiled bundle sets with `active_bundle_id`, `previous_active_bundle_id`, and `active_pointer`
- `GET /api/bundles/{bundle_set_id}` — fetch a bundle set's detail (modules, manifest, compile runs)
- `GET /api/bundles/{bundle_set_id}/diff?against=<bundle_id>` — diff a bundle set against the active bundle (when `against` is omitted) or an explicit target bundle
- `POST /api/bundles/{bundle_set_id}/activate` — activate a bundle set (rollback path) and broadcast updated `mibs` and `stats` over WebSocket
- `GET /api/bundles/{bundle_set_id}/oid-index` — stream a bundle set's immutable `oid_index.json` sidecar with `ETag` / `304 Not Modified` support

## MIBs

- `GET /api/mibs/status` — loaded modules, failed compile runs, source groups
- `GET /api/mibs/bundle-summary` — lightweight active bundle manifest summary (`active_bundle_id`, `producer_version`, `missing_capabilities`, `recompile_recommended`) without scanning source files
- `GET /api/mibs/objects?search=<query>&limit=50` — searchable object catalog for the varbind picker (returns `{"objects": []}` when `search` is empty; `limit` `1`–`200`)
- `GET /api/mibs/traps` — notification list from active bundle
- `GET /api/mibs/resolve?oid=<oid>&mode=<numeric|symbolic>` — OID resolution
- `POST /api/mibs/validate-batch` — analyze upload before committing
- `POST /api/mibs/upload` — upload and compile MIB files
- `POST /api/mibs/reload` — recompile all uploaded MIBs
- `POST /api/mibs/fetch-dependencies` — fetch missing dependency MIBs (`{"dependencies": [...], "reload_after_fetch": true}`)
- `POST /api/mibs/export` — export catalog as JSON or CSV
- `POST /api/mibs/download` — download one stored MIB source or a zip of multiple source files
- `DELETE /api/mibs/file?path=<relative-path>` — delete one uploaded MIB file by query parameter `path`
- `POST /api/mibs/delete-batch` — delete multiple uploaded MIB files (`{"paths": [...]}`)
- `DELETE /api/mibs/{filename:path}` — delete by path (URL-encoded)

`GET /api/mibs/status` returns both the deduplicated effective runtime view and
the per-source inventory view:

- `mibs` and `active_modules` — the same deduplicated active module list
- `errors` and `failed_modules` — the same true-failure list
- `source_inventory` — per-source membership and status, including `shadowed` rows
- `source_groups` — source-group totals derived from the stored inventory

Source-group export requests keep source-group membership. Global or all-module
exports stay deduplicated to the active runtime bundle.

Catalog export request body:

```json
{
  "format": "json",
  "modules": ["IF-MIB"],
  "notifications": ["IF-MIB::linkDown"],
  "source_groups": ["juniper"],
  "export_type": "notifications"
}
```

Supported `export_type` values:

- `catalog`
- `summary`
- `modules`
- `objects`
- `notifications`
- `notification-members`

Export responses always include `summary`, `filters`, and `metadata`. JSON
exports may also include:

- `modules`
- `objects`
- `notifications`
- `notification_members`

For `notifications`, JSON stays notification-centric and nests the resolved
member details under each notification entry. CSV flattens those member details
into one row per member while retaining the parent notification identity.
`notification-members` exports the flat notification-member rows directly.

Raw source download request body:

```json
{
  "paths": ["juniper/JUNIPER-MAG-MIB.mib", "juniper/JUNIPER-IF-MIB.mib"]
}
```

`POST /api/mibs/download` returns the original source file for a single path, or
a zip archive when multiple managed source files are requested.

Upload request (multipart, `POST /api/mibs/upload` and `POST /api/mibs/validate-batch`):
- field: `files` — one or more `.mib`, `.txt`, or `.my` files (8 MiB per-file limit; larger files return `413`)
- optional field: `source_group` — target upload group (default: `common`)
- optional field (`upload` only): `compile_mode` — `full` (default) or `partial`
- optional field (`upload` only): `compile_targets` — JSON array string of target filenames/modules for partial compiles

## MIB Browser

- `GET /api/mibs/browse/modules` — list loaded modules (includes `active_bundle_id`)
- `GET /api/mibs/browse/tree/module?module=<name>&type_filter=<type>` — module node tree
- `GET /api/mibs/browse/tree/oid?root_oid=<oid>&depth=<n>&module=<name>&type_filter=<type>` — OID subtree (`depth` `1`–`6`, default `1`)
- `GET /api/mibs/browse/search?query=<query>&module=<name>&type_filter=<type>&limit=100` — search nodes (`limit` `1`–`500`)
- `GET /api/mibs/browse/node/{oid:path}?module=<name>` — single node detail with breadcrumb and trap objects
