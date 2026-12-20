from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select

from app.core.config import Settings, get_settings
from app.db.search import get_search_adapter
from app.db.session import create_session_factory
from app.models import NotificationEvent

_ALLOWED_DIRECTIONS = {"received", "sent", "decoded"}


class EventHistoryServiceError(RuntimeError):
    """Raised when notification history operations fail."""


class EventHistoryService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.session_factory = create_session_factory(self.settings.database_url)

    def record_event(
        self,
        *,
        direction: str,
        pdu_type: str,
        event: dict[str, Any],
        bundle_set_id: int | None = None,
        request_id: int | None = None,
        community: str | None = None,
        source_host: str | None = None,
        source_port: int | None = None,
        target_host: str | None = None,
        target_port: int | None = None,
        notification_oid: str | None = None,
        notification_name: str | None = None,
        notification_description: str | None = None,
        uptime: int | None = None,
        payload_hex: str | None = None,
        recorded_at: datetime | None = None,
    ) -> dict[str, Any]:
        normalized_direction = direction.strip().lower()
        if normalized_direction not in _ALLOWED_DIRECTIONS:
            raise EventHistoryServiceError(
                "direction must be one of: received, sent, decoded."
            )
        normalized_pdu_type = pdu_type.strip()
        if not normalized_pdu_type:
            raise EventHistoryServiceError("pdu_type cannot be empty.")
        if not isinstance(event, dict):
            raise EventHistoryServiceError("event must be a JSON object payload.")
        if payload_hex is not None and not isinstance(payload_hex, str):
            raise EventHistoryServiceError("payload_hex must be a string when provided.")

        row_recorded_at = recorded_at or datetime.now(timezone.utc)
        normalized_event = dict(event)

        with self.session_factory() as session:
            row = NotificationEvent(
                bundle_set_id=bundle_set_id,
                direction=normalized_direction,
                pdu_type=normalized_pdu_type,
                request_id=request_id,
                community=community,
                source_host=source_host,
                source_port=source_port,
                target_host=target_host,
                target_port=target_port,
                notification_oid=notification_oid,
                notification_name=notification_name,
                notification_description=notification_description,
                uptime=uptime,
                payload_hex=payload_hex,
                event_json=normalized_event,
                recorded_at=row_recorded_at,
            )
            session.add(row)
            session.flush()
            get_search_adapter(session).index_event(
                session,
                event_id=row.id,
                direction=row.direction,
                notification_name=row.notification_name or "",
                notification_oid=row.notification_oid or "",
                source_host=row.source_host or "",
                target_host=row.target_host or "",
                community=row.community or "",
                event_text=json.dumps(normalized_event, ensure_ascii=True, sort_keys=True),
                bundle_set_id=row.bundle_set_id,
                pdu_type=row.pdu_type,
                notification_description=row.notification_description or "",
            )
            session.commit()
            session.refresh(row)
            decorated = self._decorate_event(row)
        max_rows = int(getattr(self.settings, "history_max_rows", 0) or 0)
        if max_rows > 0:
            self._maybe_prune(max_rows)
        return decorated

    _PRUNE_CHECK_INTERVAL = 100
    _write_counters_lock = threading.Lock()
    _write_counters: dict[str, int] = {}

    def _maybe_prune(self, max_rows: int) -> int:
        key = str(self.settings.database_url)
        with type(self)._write_counters_lock:
            count = type(self)._write_counters.get(key, 0) + 1
            type(self)._write_counters[key] = count
        if count % self._PRUNE_CHECK_INTERVAL != 0:
            return 0
        return self.prune_old_events(max_rows)

    def count_by_direction(self) -> dict[str, int]:
        counts = {direction: 0 for direction in _ALLOWED_DIRECTIONS}
        with self.session_factory() as session:
            rows = session.execute(
                select(NotificationEvent.direction, func.count(NotificationEvent.id))
                .group_by(NotificationEvent.direction)
            ).all()
            for direction, count in rows:
                if direction is not None:
                    counts[str(direction)] = int(count or 0)
        return counts

    def prune_old_events(self, max_rows: int) -> int:
        if max_rows < 0:
            raise EventHistoryServiceError("max_rows cannot be negative.")
        if max_rows == 0:
            return int(self.clear_events()["deleted"])

        with self.session_factory() as session:
            keep_subquery = (
                select(NotificationEvent.id)
                .order_by(NotificationEvent.recorded_at.desc(), NotificationEvent.id.desc())
                .limit(max_rows)
            )
            stale_ids = list(
                session.scalars(
                    select(NotificationEvent.id).where(
                        NotificationEvent.id.not_in(keep_subquery)
                    )
                ).all()
            )
            if not stale_ids:
                return 0
            get_search_adapter(session).delete_by_event_ids(session, stale_ids)
            result = session.execute(
                delete(NotificationEvent).where(NotificationEvent.id.in_(stale_ids))
            )
            session.commit()
            return int(result.rowcount or 0)

    def list_events(
        self,
        *,
        q: str | None = None,
        direction: str | None = None,
        pdu_type: str | None = None,
        community: str | None = None,
        notification: str | None = None,
        source_host: str | None = None,
        target_host: str | None = None,
        bundle_set_id: int | None = None,
        recorded_from: datetime | None = None,
        recorded_to: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._validate_paging(limit=limit, offset=offset)

        normalized_query = (q or "").strip().lower()
        normalized_direction = (direction or "").strip().lower() or None
        normalized_pdu_type = (pdu_type or "").strip() or None
        normalized_community = (community or "").strip()
        normalized_notification = (notification or "").strip().lower()
        normalized_source_host = (source_host or "").strip().lower()
        normalized_target_host = (target_host or "").strip().lower()

        if normalized_direction is not None and normalized_direction not in _ALLOWED_DIRECTIONS:
            raise EventHistoryServiceError(
                "direction must be one of: received, sent, decoded."
            )

        with self.session_factory() as session:
            stmt = select(NotificationEvent).order_by(
                NotificationEvent.recorded_at.desc(),
                NotificationEvent.id.desc(),
            )
            if bundle_set_id is not None:
                stmt = stmt.where(NotificationEvent.bundle_set_id == bundle_set_id)
            if normalized_direction is not None:
                stmt = stmt.where(NotificationEvent.direction == normalized_direction)
            if normalized_pdu_type is not None:
                stmt = stmt.where(NotificationEvent.pdu_type == normalized_pdu_type)
            if normalized_community:
                stmt = stmt.where(NotificationEvent.community.ilike(f"%{normalized_community}%"))
            if normalized_notification:
                pattern = f"%{normalized_notification}%"
                stmt = stmt.where(
                    or_(
                        NotificationEvent.notification_name.ilike(pattern),
                        NotificationEvent.notification_oid.ilike(pattern),
                    )
                )
            if normalized_source_host:
                stmt = stmt.where(NotificationEvent.source_host.ilike(f"%{normalized_source_host}%"))
            if normalized_target_host:
                stmt = stmt.where(NotificationEvent.target_host.ilike(f"%{normalized_target_host}%"))
            if recorded_from is not None:
                stmt = stmt.where(NotificationEvent.recorded_at >= recorded_from)
            if recorded_to is not None:
                stmt = stmt.where(NotificationEvent.recorded_at <= recorded_to)
            if normalized_query:
                pattern = f"%{normalized_query}%"
                match_clauses = [
                    NotificationEvent.notification_name.ilike(pattern),
                    NotificationEvent.notification_oid.ilike(pattern),
                    NotificationEvent.community.ilike(pattern),
                    NotificationEvent.source_host.ilike(pattern),
                    NotificationEvent.target_host.ilike(pattern),
                ]
                search_filter = get_search_adapter(session).build_search_filter(normalized_query)
                if search_filter is not None:
                    match_clauses.append(search_filter)
                stmt = stmt.where(or_(*match_clauses))

            total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
            rows = session.scalars(stmt.limit(limit).offset(offset)).all()
            return {
                "items": [self._event_summary(row) for row in rows],
                "total": int(total),
                "limit": limit,
                "offset": offset,
            }

    def clear_events(self) -> dict[str, Any]:
        with self.session_factory() as session:
            deleted_total = (
                session.scalar(select(func.count()).select_from(NotificationEvent)) or 0
            )
            session.execute(delete(NotificationEvent))
            get_search_adapter(session).delete_all(session)
            session.commit()
        return {"status": "cleared", "deleted": int(deleted_total)}

    def get_event(self, event_id: int) -> dict[str, Any]:
        with self.session_factory() as session:
            row = session.get(NotificationEvent, event_id)
            if row is None:
                raise EventHistoryServiceError(f"Notification event {event_id} does not exist.")
            payload = self._event_summary(row)
            payload["event"] = self._decorate_event(row)
            payload["payload_hex"] = row.payload_hex
            return payload

    def _event_summary(self, row: NotificationEvent) -> dict[str, Any]:
        event = row.event_json or {}
        varbinds = event.get("varbinds")
        resolve_mibs = event.get("resolve_mibs")
        return {
            "id": row.id,
            "bundle_set_id": row.bundle_set_id,
            "direction": row.direction,
            "pdu_type": row.pdu_type,
            "request_id": row.request_id,
            "community": row.community,
            "source_address": self._serialize_socket_address(row.source_host, row.source_port),
            "target_address": self._serialize_socket_address(row.target_host, row.target_port),
            "notification_oid": row.notification_oid,
            "notification_name": row.notification_name,
            "notification_description": row.notification_description,
            "uptime": row.uptime,
            "payload_available": row.payload_hex is not None,
            "varbind_count": len(varbinds) if isinstance(varbinds, list) else 0,
            "varbinds": varbinds if isinstance(varbinds, list) else [],
            "resolve_mibs": resolve_mibs if isinstance(resolve_mibs, bool) else None,
            "recorded_at": row.recorded_at.isoformat() if row.recorded_at is not None else None,
        }

    def _decorate_event(self, row: NotificationEvent) -> dict[str, Any]:
        event = dict(row.event_json or {})
        event["event_id"] = row.id
        event["recorded_at"] = row.recorded_at.isoformat() if row.recorded_at is not None else None
        event["direction"] = row.direction
        event.setdefault("source_address", self._serialize_socket_address(row.source_host, row.source_port))
        event.setdefault("target_address", self._serialize_socket_address(row.target_host, row.target_port))
        return event

    def _serialize_socket_address(self, host: str | None, port: int | None) -> dict[str, Any] | None:
        if host is None or port is None:
            return None
        return {
            "host": host,
            "port": port,
        }

    def _validate_paging(self, *, limit: int, offset: int) -> None:
        if limit < 1 or limit > 500:
            raise EventHistoryServiceError("limit must be between 1 and 500.")
        if offset < 0:
            raise EventHistoryServiceError("offset cannot be negative.")
