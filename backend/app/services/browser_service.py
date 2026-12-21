from __future__ import annotations

from collections import OrderedDict
import heapq
import threading
from typing import Any

from trishul_snmp import MibBundle
from trishul_snmp.errors import (
    InvalidOidError,
    UnknownOidError,
    UnknownSymbolError,
)
from trishul_snmp.mib.models import MibNode
from trishul_snmp.mib.registry import oid_to_string, parse_oid

from app.services.mib_metadata import (
    effective_constraints,
    enum_map,
    enum_values,
    input_type_for_syntax,
)

_OID_INDEX_CACHE_MAX = 16
_OID_INDEX_LOCK = threading.Lock()
_OID_INDEX_CACHE: OrderedDict[
    tuple[int, str | None, str | None],
    tuple[MibBundle, dict[tuple[int, ...], list[MibNode]], dict[tuple[int, ...], int]],
] = OrderedDict()


def invalidate_oid_index_cache() -> None:
    """Clear cached OID tree indexes (call on MIB reload)."""
    with _OID_INDEX_LOCK:
        _OID_INDEX_CACHE.clear()


def _get_bundle_oid_index(
    bundle: MibBundle,
    *,
    module: str | None = None,
    type_filter: str | None = None,
) -> tuple[dict[tuple[int, ...], list[MibNode]], dict[tuple[int, ...], int]]:
    """Return cached (children_by_parent, descendant_count) for a bundle and filter."""
    cache_key = (id(bundle), module, type_filter)
    with _OID_INDEX_LOCK:
        cached = _OID_INDEX_CACHE.get(cache_key)
        if cached is not None and cached[0] is bundle:
            _OID_INDEX_CACHE.move_to_end(cache_key)
            return cached[1], cached[2]

    all_nodes: list[MibNode] = list(bundle.iter_objects(module=module))
    all_nodes.extend(bundle.iter_notifications(module=module))
    if type_filter:
        all_nodes = [n for n in all_nodes if _ui_type(n) == type_filter]
    children_by_parent, descendant_count = _build_oid_index_for_nodes(all_nodes)

    with _OID_INDEX_LOCK:
        _OID_INDEX_CACHE[cache_key] = (bundle, children_by_parent, descendant_count)
        _OID_INDEX_CACHE.move_to_end(cache_key)
        while len(_OID_INDEX_CACHE) > _OID_INDEX_CACHE_MAX:
            _OID_INDEX_CACHE.popitem(last=False)

    return children_by_parent, descendant_count


def _build_oid_index_for_nodes(
    nodes: list[MibNode],
) -> tuple[dict[tuple[int, ...], list[MibNode]], dict[tuple[int, ...], int]]:
    children_by_parent: dict[tuple[int, ...], list[MibNode]] = {}
    descendant_count: dict[tuple[int, ...], int] = {}
    for node in nodes:
        oid = node.oid
        if not oid:
            continue
        parent = oid[:-1]
        children_by_parent.setdefault(parent, []).append(node)
        for prefix_len in range(1, len(oid)):
            prefix = oid[:prefix_len]
            descendant_count[prefix] = descendant_count.get(prefix, 0) + 1
    for siblings in children_by_parent.values():
        siblings.sort(key=lambda n: n.oid)
    return children_by_parent, descendant_count


def _normalize_optional_filter(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _ui_type(node: MibNode) -> str:
    """Map MIB object_type/nodetype to the UI type label the frontend expects."""
    ot = (node.object_type or "").strip().upper()
    nt = (node.nodetype or "").strip().lower()
    if ot in ("NOTIFICATION-TYPE", "TRAP-TYPE"):
        return "NotificationType"
    if ot == "OBJECT-GROUP":
        return "ObjectGroup"
    if ot == "MODULE-COMPLIANCE":
        return "ModuleCompliance"
    if ot == "MODULE-IDENTITY":
        # BRW-05: module identities are not compliances — give them their own
        # label so the badge/icon don't mislead.
        return "ModuleIdentity"
    if nt == "table":
        return "MibTable"
    if nt == "row":
        return "MibTableRow"
    if nt == "column":
        return "MibTableColumn"
    if nt == "scalar":
        return "MibScalar"
    # OBJECT-TYPE with no nodetype, OBJECT IDENTIFIER, etc.
    return ot or nt or "Node"


def _node_to_record(node: MibNode, *, bundle: MibBundle | None = None) -> dict[str, Any]:
    oid_str = oid_to_string(node.oid) if node.oid else ""
    # R-3: type-level TEXTUAL-CONVENTION constraints (InterfaceIndex range,
    # PhysAddress size, ...) resolve through the bundle; without it the record
    # only carried the node's own constraints and showed `constraints: null`
    # for TC-typed objects.
    constraints = effective_constraints(node, bundle=bundle)
    return {
        "entry_type": "notification" if node.object_type in ("NOTIFICATION-TYPE", "TRAP-TYPE") else "object",
        "name": node.name,
        "full_name": f"{node.module}::{node.name}",
        "module": node.module,
        "oid": oid_str,
        "oid_tuple": node.oid,
        "type": _ui_type(node),
        "syntax": node.syntax,
        "access": node.max_access,
        "status": node.status,
        "description": node.description or "",
        "indexes": list(node.index or []),
        "members": [
            {"module": m.module, "name": m.object}
            for m in (node.members or [])
        ],
        "constraints": constraints,
        "enums": enum_map(node),
        "units": node.units,
    }


def resolve(value: str, *, mode: str = "numeric", bundle: MibBundle | None) -> dict[str, Any]:
    if bundle is None:
        return {"input": value, "output": value, "resolved": False}
    normalized = value.strip()
    if not normalized:
        return {"input": value, "output": value, "resolved": False}

    # Try symbolic MODULE::symbol resolution
    if "::" in normalized:
        try:
            oid_tuple = bundle.resolve(normalized)
            if mode == "symbolic":
                output = normalized
            else:
                output = oid_to_string(oid_tuple)
            return {"input": value, "output": output, "resolved": True}
        except (UnknownSymbolError, UnknownOidError):
            pass

    # Try numeric OID lookup
    try:
        match = bundle.lookup(normalized)
        if mode == "symbolic":
            output = bundle.display_symbolic_from_match(match)
        else:
            output = oid_to_string(match.oid)
        return {"input": value, "output": output, "resolved": True}
    # BRW-04: only the expected lookup misses are graceful; real errors
    # (storage, codec, ...) must surface instead of being swallowed.
    except (UnknownOidError, InvalidOidError):
        pass

    # Try name-only search fallback
    results = bundle.search(normalized, limit=1)
    if results:
        node = results[0]
        oid_str = oid_to_string(node.oid)
        if mode == "symbolic":
            output = f"{node.module}::{node.name}"
        else:
            output = oid_str
        return {"input": value, "output": output, "resolved": True}

    return {"input": value, "output": value, "resolved": False}


def get_modules(*, bundle: MibBundle | None) -> dict[str, Any]:
    if bundle is None:
        return {"modules": []}
    modules = []
    for mod_name, mod_record in bundle.modules.items():
        notif_count = len(mod_record.notifications)
        obj_count = len(mod_record.objects)
        modules.append({
            "name": mod_name,
            "objects": obj_count,
            "notifications": notif_count,
        })
    modules.sort(key=lambda m: m["name"])
    return {"modules": modules}


def _build_children_by_parent(
    nodes: list,
) -> dict[tuple, list]:
    """Map each OID tuple to its direct children (one arc deeper)."""
    oid_set = {n.oid for n in nodes}
    children: dict[tuple, list] = {}
    for node in nodes:
        parent = node.oid[:-1]
        # Walk up to find the nearest parent that is also in the node set
        while parent and parent not in oid_set:
            parent = parent[:-1]
        children.setdefault(parent, []).append(node)
    return children


def get_module_tree(
    *,
    module: str | None,
    type_filter: str | None,
    bundle: MibBundle | None,
) -> dict[str, Any]:
    module = _normalize_optional_filter(module)
    type_filter = _normalize_optional_filter(type_filter)
    if bundle is None:
        return {"modules": [], "count": 0}

    mod_names = [module] if module else sorted(bundle.modules.keys())
    result_modules = []
    total_nodes = 0
    for mod_name in mod_names:
        nodes = list(bundle.iter_objects(module=mod_name))
        nodes += list(bundle.iter_notifications(module=mod_name))
        if type_filter:
            nodes = [n for n in nodes if _ui_type(n) == type_filter]
        if not nodes:
            continue
        total_nodes += len(nodes)
        nodes.sort(key=lambda n: n.oid)

        oid_set = {n.oid for n in nodes}
        children_by_parent = _build_children_by_parent(nodes)

        # Top-level nodes: those whose parent OID is not in this module's node set
        top_level = [n for n in nodes if n.oid[:-1] not in oid_set]

        def make_node(n) -> dict[str, Any]:
            record = _node_to_record(n, bundle=bundle)
            record["has_children"] = bool(children_by_parent.get(n.oid))
            return record

        result_modules.append({
            "name": mod_name,
            "module": mod_name,
            "oid": oid_to_string(nodes[0].oid) if nodes else "",
            "type": "Module",
            # BRW-14: per-module object count (post-filter) so the module
            # row badge can report objects, not just top-level roots.
            "object_count": len(nodes),
            "children": [make_node(n) for n in top_level],
        })

    return {
        "modules": result_modules,
        # BRW-14: the count badge reports every object/notification in view,
        # not just the top-level roots shown collapsed.
        "count": total_nodes,
    }


def get_oid_tree(
    *,
    root_oid: str,
    depth: int = 1,
    module: str | None,
    type_filter: str | None,
    bundle: MibBundle | None,
) -> dict[str, Any]:
    module = _normalize_optional_filter(module)
    type_filter = _normalize_optional_filter(type_filter)
    if bundle is None:
        return {"root": None, "children": [], "total_descendants": 0}

    try:
        root_tuple = parse_oid(root_oid)
    except Exception:
        return {"root": None, "children": [], "total_descendants": 0}

    # Find root node
    root_node = None
    try:
        match = bundle.lookup(root_tuple)
        root_node = bundle.resolve_node(match.module, match.symbol)
    except (UnknownOidError, InvalidOidError):
        pass

    root_record = _node_to_record(root_node, bundle=bundle) if root_node else {
        "oid": root_oid, "oid_tuple": root_tuple, "name": root_oid, "full_name": root_oid,
        "module": "", "type": "", "entry_type": "object",
    }

    children_by_parent, descendant_count = _get_bundle_oid_index(
        bundle,
        module=module,
        type_filter=type_filter,
    )

    effective_depth = max(1, min(int(depth or 1), 16))

    def _build_level(parent_tuple: tuple[int, ...], remaining_depth: int) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for n in children_by_parent.get(parent_tuple, ()):
            record = _node_to_record(n, bundle=bundle)
            has_kids = descendant_count.get(n.oid, 0) > 0
            record["has_children"] = has_kids
            if remaining_depth > 1 and has_kids:
                record["children"] = _build_level(n.oid, remaining_depth - 1)
            records.append(record)
        return records

    child_records = _build_level(root_tuple, effective_depth)
    descendants = descendant_count.get(root_tuple, 0)

    return {
        "root": root_record,
        "children": child_records,
        "total_descendants": descendants,
    }


# UI type labels map to the raw object_type values they accept. The picker's
# "NotificationType" label covers both NOTIFICATION-TYPE and TRAP-TYPE nodes
# (B-2), so the mapping is tuple-valued.
_UI_TYPE_TO_OBJECT_TYPES: dict[str, tuple[str, ...]] = {
    "NotificationType": ("NOTIFICATION-TYPE", "TRAP-TYPE"),
    "MibScalar": ("OBJECT-TYPE",),
    "MibTable": ("OBJECT-TYPE",),
    "MibTableRow": ("OBJECT-TYPE",),
    "MibTableColumn": ("OBJECT-TYPE",),
    "ObjectGroup": ("OBJECT-GROUP",),
    "ModuleCompliance": ("MODULE-COMPLIANCE",),
    "ModuleIdentity": ("MODULE-IDENTITY",),
}


def _node_matches_query(node: MibNode, needle: str, *, oid_needle: str | None = None) -> bool:
    """Case-insensitive match over name, full_name, module, OID, and description.

    ``full_name`` matching makes symbolic queries like ``IF-MIB::linkDown``
    resolve directly to the notification instead of only hitting descriptions
    that happen to mention the string (B-2).
    """
    name = (node.name or "").lower()
    if needle in name:
        return True
    if needle in f"{node.module}::{node.name}".lower():
        return True
    if needle in (node.module or "").lower():
        return True
    if oid_needle and node.oid and oid_needle in oid_to_string(node.oid):
        return True
    description = node.description
    return bool(description) and needle in description.lower()


def search_rank(node: MibNode, needle: str) -> tuple[int, str, str]:
    """Order search matches: exact full_name/OID > exact name > name prefix > substring.

    Shared by the browser search (objects + notifications) and the
    ``/api/mibs/objects`` picker catalog (B-1/B-2). Ties break on
    (module, name) for stable, alphabetical ordering.
    """
    name = (node.name or "").lower()
    full_name = f"{node.module}::{node.name}".lower()
    oid_needle = needle.lstrip(".")
    if full_name == needle:
        rank = 0
    elif name == needle or (oid_needle and node.oid and oid_to_string(node.oid) == oid_needle):
        rank = 1
    elif name.startswith(needle):
        rank = 2
    else:
        rank = 3
    return (rank, (node.module or "").lower(), name)


def search_bundle(
    *,
    query: str,
    module: str | None,
    type_filter: str | None,
    limit: int = 100,
    bundle: MibBundle | None,
) -> dict[str, Any]:
    module = _normalize_optional_filter(module)
    type_filter = _normalize_optional_filter(type_filter)
    if bundle is None:
        return {"results": [], "count": 0}
    # Translate UI type label to the raw object_type values it accepts.
    accepted_types = (
        _UI_TYPE_TO_OBJECT_TYPES.get(type_filter, (type_filter,))
        if type_filter
        else None
    )
    # UI labels that map many-to-one onto OBJECT-TYPE need a post-filter pass
    # so only the requested node flavor (scalar/table/row/column) is returned.
    post_filter_type = (
        type_filter
        if type_filter in {"MibScalar", "MibTable", "MibTableRow", "MibTableColumn"}
        else None
    )

    needle = query.strip().lower()
    if not needle:
        return {"results": [], "count": 0}
    oid_candidate = needle.lstrip(".")
    oid_needle = (
        oid_candidate
        if oid_candidate and all(ch.isdigit() or ch == "." for ch in oid_candidate)
        else None
    )

    # B-2: search objects AND notifications in one pass — the browser's
    # search placeholder promises "Matching objects, notifications, and
    # descriptions." Both are ranked together and capped at *limit* via heapq.
    def _matching_nodes():
        for mod_name, mod_record in bundle.modules.items():
            if module is not None and mod_name != module:
                continue
            for node in mod_record.objects.values():
                if accepted_types is not None and node.object_type not in accepted_types:
                    continue
                if post_filter_type is not None and _ui_type(node) != post_filter_type:
                    continue
                if _node_matches_query(node, needle, oid_needle=oid_needle):
                    yield node
            for node in mod_record.notifications.values():
                if accepted_types is not None and node.object_type not in accepted_types:
                    continue
                if post_filter_type is not None and _ui_type(node) != post_filter_type:
                    continue
                if _node_matches_query(node, needle, oid_needle=oid_needle):
                    yield node

    top_matches = heapq.nsmallest(limit, _matching_nodes(), key=lambda n: search_rank(n, needle))
    results = [_node_to_record(n, bundle=bundle) for n in top_matches]
    return {"results": results, "count": len(results)}


def _input_type_for_syntax(syntax: str | None) -> str:
    """Delegate to the canonical mapping in ``mib_metadata``."""
    return input_type_for_syntax(syntax)


def _member_entry(member, bundle: MibBundle) -> dict[str, Any]:
    """Build a rich varbind descriptor for a notification member."""
    mod = str(getattr(member, "module", "") or "").strip()
    obj = str(getattr(member, "object", "") or "").strip()
    entry: dict[str, Any] = {
        "name": obj,
        "full_name": f"{mod}::{obj}" if mod and obj else obj,
        "module": mod,
        "oid": "",
        "syntax": "",
        "input_type": "String",
    }
    try:
        node = bundle.resolve_node(mod, obj)
        if node is not None:
            entry["oid"] = oid_to_string(node.oid) if node.oid else ""
            entry["syntax"] = node.syntax or ""
            entry["input_type"] = _input_type_for_syntax(node.syntax)
            entry["constraint"] = node.constraints
            enum_vals = enum_values(node)
            if enum_vals:
                entry["enum_values"] = enum_vals
    except Exception:
        pass
    return entry


def get_trap_catalog(*, bundle: MibBundle | None) -> dict[str, Any]:
    if bundle is None:
        return {"traps": []}
    traps = []
    for node in bundle.iter_notifications():
        oid_str = oid_to_string(node.oid) if node.oid else ""
        objects = [_member_entry(m, bundle) for m in (node.members or [])]
        traps.append({
            "name": node.name,
            "full_name": f"{node.module}::{node.name}",
            "oid": oid_str,
            "module": node.module,
            "description": node.description or "",
            "objects": objects,
        })
    return {"traps": sorted(traps, key=lambda t: (t["module"], t["name"]))}


def get_node(oid: str, *, module: str | None, bundle: MibBundle | None) -> dict[str, Any]:
    if bundle is None:
        return {"node": None, "breadcrumb": [], "trap_objects": []}

    node = None
    # Try MODULE::symbol format
    if "::" in oid:
        parts = oid.split("::", 1)
        node = bundle.resolve_node(parts[0], parts[1].split(".")[0])
    if node is None:
        try:
            match = bundle.lookup(oid)
            node = bundle.resolve_node(match.module, match.symbol)
        except (UnknownOidError, InvalidOidError):
            pass

    node_record = _node_to_record(node, bundle=bundle) if node else None

    # Build breadcrumb from OID parents
    breadcrumb: list[dict[str, Any]] = []
    if node:
        for i in range(1, len(node.oid)):
            prefix = node.oid[:i]
            try:
                m = bundle.lookup(prefix)
                parent = bundle.resolve_node(m.module, m.symbol)
                if parent:
                    breadcrumb.append({
                        "oid": oid_to_string(prefix),
                        "name": parent.name,
                        "full_name": f"{parent.module}::{parent.name}",
                        "module": parent.module,
                    })
            except (UnknownOidError, InvalidOidError):
                pass

    # Trap objects (notification members)
    trap_objects: list[dict[str, Any]] = []
    if node and node.object_type in ("NOTIFICATION-TYPE", "TRAP-TYPE") and node.members:
        for member in node.members:
            trap_objects.append(_member_entry(member, bundle))

    return {
        "node": node_record,
        "breadcrumb": breadcrumb,
        "trap_objects": trap_objects,
    }
