from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from trishul_snmp import MibBundle

_bundle: MibBundle | None = None
_bundle_set_id: int | None = None


def get_bundle() -> MibBundle | None:
    return _bundle


def get_bundle_with_id() -> tuple[MibBundle | None, int | None]:
    return _bundle, _bundle_set_id


def set_bundle(
    bundle: MibBundle | None,
    bundle_set_id: int | None = None,
) -> None:
    global _bundle, _bundle_set_id
    _bundle = bundle
    _bundle_set_id = bundle_set_id if bundle is not None else None
    from app.services.browser_service import invalidate_oid_index_cache

    invalidate_oid_index_cache()
