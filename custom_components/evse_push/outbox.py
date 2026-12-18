"""Durable outbox — persist per intent, not per attempt (sectie 8.3).

Storage layout (.storage/evse_push.<entry_id>):
{
  "active_session": {...} | null,
  "pending": [{"payload": {...}, "attempts": n, "next_attempt_at": ts}]
}
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import RETRY_SCHEDULE, STORAGE_KEY, STORAGE_VERSION


class Outbox:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry_id}")
        self._data: dict[str, Any] = {"active_session": None, "pending": []}

    async def async_load(self) -> dict[str, Any]:
        """Load store; caller uses returned state for restart recovery."""
        stored = await self._store.async_load()
        if stored:
            self._data = stored
        return self._data

    @callback
    def _save(self) -> None:
        self._store.async_save(self._data)

    @callback
    def open_session(self, session: dict[str, Any]) -> None:
        """Persist session at start — the single mandatory persist moment."""
        self._data["active_session"] = session
        self._save()

    @callback
    def get_active_session(self) -> dict[str, Any] | None:
        return self._data["active_session"]

    @callback
    def clear_active_session(self) -> None:
        self._data["active_session"] = None
        self._save()

    @callback
    def enqueue(self, payload: dict[str, Any], attempts: int = 0) -> None:
        self._data["pending"].append(
            {"payload": payload, "attempts": attempts, "next_attempt_at": None}
        )
        self._save()

    @callback
    def pop_ready(self, now_ts: float) -> list[dict[str, Any]]:
        ready = [
            i for i in self._data["pending"]
            if i["next_attempt_at"] is None or i["next_attempt_at"] <= now_ts
        ]
        for item in ready:
            self._data["pending"].remove(item)
        self._save()
        return ready

    @callback
    def requeue(self, item: dict[str, Any]) -> None:
        """Failed attempt: same session_id always, exponential backoff."""
        item["attempts"] += 1
        if item["attempts"] < len(RETRY_SCHEDULE):
            item["next_attempt_at"] = RETRY_SCHEDULE[item["attempts"] - 1]
        self._data["pending"].append(item)
        self._save()

    @callback
    def clear_pending(self) -> None:
        """mark_delivered service: manually clear the queue."""
        self._data["pending"] = []
        self._save()

    @property
    def pending_count(self) -> int:
        return len(self._data["pending"])
