from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.deps import UserPrincipal, get_current_user
from app.services import browser_service, mibs_service
from app.services.bundle_state import get_bundle
from app.services.mib_metadata import enum_values, input_type_for_syntax
from app.services.mibs_service import MibsError
from app.services.realtime import broadcast_mibs, broadcast_stats
from app.services.state_store import get_state_store

router = APIRouter()

# Default per-file and batch caps for uploaded MIB sources. Operators can adjust
# these limits at runtime in Settings (backed by AppSettingsService) within safe
# server-enforced upper bounds.
MAX_UPLOAD_FILE_BYTES = 16 * 1024 * 1024
MAX_UPLOAD_FILE_COUNT = 500
MAX_UPLOAD_TOTAL_BYTES = 128 * 1024 * 1024


def _upload_limits() -> tuple[int, int, int]:
    """Return active (max_files, max_file_bytes, max_total_bytes) limits."""
    from app.services.app_settings import AppSettingsService

    try:
        values = AppSettingsService().get_values()
        max_files = int(values.get("mib_upload_max_files", MAX_UPLOAD_FILE_COUNT))
        max_file_bytes = int(values.get("mib_upload_max_file_mb", MAX_UPLOAD_FILE_BYTES // (1024 * 1024))) * 1024 * 1024
        max_total_bytes = int(values.get("mib_upload_max_total_mb", MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024))) * 1024 * 1024
        return max_files, max_file_bytes, max_total_bytes
    except Exception:
        return MAX_UPLOAD_FILE_COUNT, MAX_UPLOAD_FILE_BYTES, MAX_UPLOAD_TOTAL_BYTES


async def _read_upload_files(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    max_files, max_file_bytes, max_total_bytes = _upload_limits()
    if len(files) > max_files:
        raise HTTPException(
            status_code=413,
            detail=f"Upload batch exceeds the {max_files} file limit (adjustable in Settings).",
        )
    uploaded: list[tuple[str, bytes]] = []
    total_bytes = 0
    for upload in files:
        data = await upload.read(max_file_bytes + 1)
        if len(data) > max_file_bytes:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"Uploaded file '{upload.filename or 'unnamed'}' exceeds the "
                    f"{max_file_bytes // (1024 * 1024)} MiB per-file size limit (adjustable in Settings)."
                ),
            )
        total_bytes += len(data)
        if total_bytes > max_total_bytes:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"Upload batch exceeds the "
                    f"{max_total_bytes // (1024 * 1024)} MiB total size limit (adjustable in Settings)."
                ),
            )
        uploaded.append((upload.filename or "", data))
    return uploaded


class DependencyFetchBody(BaseModel):
    dependencies: list[str] = Field(default_factory=list)
    reload_after_fetch: bool = True


class MibDeleteBatchBody(BaseModel):
    paths: list[str] = Field(default_factory=list)


class MibDownloadBody(BaseModel):
    paths: list[str] = Field(default_factory=list)


class CatalogExportBody(BaseModel):
    format: str = Field("json", min_length=1)
    modules: list[str] = Field(default_factory=list)
    notifications: list[str] = Field(default_factory=list)
    source_groups: list[str] = Field(default_factory=list)
    export_type: str = Field("catalog", min_length=1)


def _mibs_http(exc: MibsError):
    raise HTTPException(status_code=400, detail=str(exc)) from exc


def _ctx():
    from app.core.config import get_settings
    from app.services.bundles import BundleService
    settings = get_settings()
    return settings, get_state_store(), BundleService(settings)


@router.get("/mibs/status")
def get_mib_status(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, bundle_service = _ctx()
    return mibs_service.get_status(settings=settings, state=state, bundle_service=bundle_service)


@router.get("/mibs/traps")
def get_mib_traps(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    return browser_service.get_trap_catalog(bundle=get_bundle())


@router.get("/mibs/objects")
def get_mib_objects(
    search: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Searchable MIB object catalog for the trap varbind picker.

    B-1: the picker must search on keystroke instead of downloading all
    100k+ object payloads. An empty search is answered with an empty list
    (no server-side scan), and non-empty searches match ``name``,
    ``full_name`` (``module::name``) and ``module`` case-insensitively,
    ranked exact full_name > exact name > name prefix > substring and
    capped at ``limit``.
    """
    del user
    bundle = get_bundle()
    if bundle is None:
        return {"objects": []}
    needle = search.strip().lower()
    if not needle:
        return {"objects": []}
    from trishul_snmp.mib.registry import oid_to_string

    def _object_payload(node) -> dict[str, Any]:
        payload = {
            "name": node.name,
            "full_name": f"{node.module}::{node.name}",
            "module": node.module,
            "oid": oid_to_string(node.oid),
            "syntax": node.syntax or "",
            "type": node.nodetype or node.object_type or "",
            "input_type": input_type_for_syntax(node.syntax),
            "constraint": node.constraints,
        }
        node_enum_values = enum_values(node)
        if node_enum_values:
            payload["enum_values"] = node_enum_values
        return payload

    matches = []
    for node in bundle.iter_objects():
        if node.object_type in ("NOTIFICATION-TYPE", "TRAP-TYPE"):
            continue
        name = (node.name or "").lower()
        if needle not in name and needle not in f"{node.module}::{node.name}".lower() and needle not in (node.module or "").lower():
            continue
        matches.append(node)

    import heapq

    top_matches = heapq.nsmallest(
        limit,
        matches,
        key=lambda n: browser_service.search_rank(n, needle),
    )
    return {"objects": [_object_payload(n) for n in top_matches]}


@router.get("/mibs/resolve")
def resolve_mib(
    oid: str = Query(..., min_length=1),
    mode: str = Query("numeric"),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    return browser_service.resolve(oid, mode=mode, bundle=get_bundle())


@router.post("/mibs/validate-batch")
async def validate_batch(
    files: list[UploadFile] = File(default_factory=list),
    source_group: str | None = Form(default=None),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    uploaded = await _read_upload_files(files)
    settings, state, bundle_service = _ctx()
    try:
        return await asyncio.to_thread(
            mibs_service.validate_upload_batch,
            uploaded,
            source_group=source_group,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)


@router.post("/mibs/upload")
async def upload_mibs(
    files: list[UploadFile] = File(default_factory=list),
    compile_mode: str = Form("full"),
    compile_targets: str | None = Form(default=None),
    source_group: str | None = Form(default=None),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    uploaded = await _read_upload_files(files)
    parsed_targets = None
    if compile_targets:
        try:
            raw = json.loads(compile_targets)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="compile_targets must be valid JSON.") from exc
        if not isinstance(raw, list):
            raise HTTPException(status_code=400, detail="compile_targets must be a JSON array.")
        parsed_targets = [str(i).strip() for i in raw if str(i).strip()]
    settings, state, bundle_service = _ctx()
    try:
        result = await asyncio.to_thread(
            mibs_service.upload,
            uploaded,
            compile_mode=compile_mode,
            compile_targets=parsed_targets,
            source_group=source_group,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    await broadcast_mibs(settings=settings)
    await broadcast_stats(settings=settings)
    return result


@router.post("/mibs/export")
def export_mib_catalog(
    body: CatalogExportBody,
    user: UserPrincipal = Depends(get_current_user),
) -> Response:
    del user
    settings, state, bundle_service = _ctx()
    try:
        export_file = mibs_service.export_catalog_file(
            format=body.format,
            modules=body.modules,
            notifications=body.notifications,
            source_groups=body.source_groups,
            export_type=body.export_type,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    return Response(
        content=export_file["content"],
        media_type=str(export_file["media_type"]),
        headers={"Content-Disposition": f'attachment; filename="{export_file["filename"]}"'},
    )


@router.post("/mibs/download")
def download_mib_sources(
    body: MibDownloadBody,
    user: UserPrincipal = Depends(get_current_user),
) -> Response:
    del user
    settings, state, bundle_service = _ctx()
    try:
        download_file = mibs_service.download_mib_sources(
            paths=body.paths,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    return Response(
        content=download_file["content"],
        media_type=str(download_file["media_type"]),
        headers={"Content-Disposition": f'attachment; filename="{download_file["filename"]}"'},
    )


@router.post("/mibs/reload")
async def reload_mibs(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, bundle_service = _ctx()
    try:
        result = await asyncio.to_thread(
            mibs_service.reload,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    await broadcast_mibs(settings=settings)
    await broadcast_stats(settings=settings)
    return result


@router.post("/mibs/fetch-dependencies")
async def fetch_dependencies(
    body: DependencyFetchBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, bundle_service = _ctx()
    try:
        result = await asyncio.to_thread(
            mibs_service.fetch_dependencies,
            body.dependencies,
            reload_after_fetch=body.reload_after_fetch,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    await broadcast_mibs(settings=settings)
    await broadcast_stats(settings=settings)
    return result


@router.delete("/mibs/file")
async def delete_mib_file(
    path: str = Query(..., min_length=1),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, bundle_service = _ctx()
    try:
        result = await asyncio.to_thread(
            mibs_service.delete_mib,
            path,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    await broadcast_mibs(settings=settings)
    await broadcast_stats(settings=settings)
    return result


@router.post("/mibs/delete-batch")
async def delete_mib_batch(
    body: MibDeleteBatchBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, bundle_service = _ctx()
    try:
        result = await asyncio.to_thread(
            mibs_service.delete_mibs,
            body.paths,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    await broadcast_mibs(settings=settings)
    await broadcast_stats(settings=settings)
    return result


@router.delete("/mibs/{filename:path}")
async def delete_mib(
    filename: str,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, bundle_service = _ctx()
    try:
        result = await asyncio.to_thread(
            mibs_service.delete_mib,
            filename,
            settings=settings,
            state=state,
            bundle_service=bundle_service,
        )
    except MibsError as exc:
        _mibs_http(exc)
    await broadcast_mibs(settings=settings)
    await broadcast_stats(settings=settings)
    return result
