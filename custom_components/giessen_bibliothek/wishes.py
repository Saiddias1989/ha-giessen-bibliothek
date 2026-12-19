"""Shared household catalogue wishes: read-only searches, no reservations."""

import asyncio
from copy import deepcopy
from dataclasses import asdict
import re
from time import monotonic
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .catalog import search_catalog
from .koha import InvalidPage

KEY = "giessen_bibliothek_wishes"
EVENT = "giessen_bibliothek_wish_available"
LIMIT = 20


def stock(hit):
    """Recognize only explicit positive lending results for the Gießen branch."""
    label = hit.availability.strip()
    if re.match(r"^Ausleihbare Exemplare:\s*Stadtbibliothek Gießen\s*\([1-9]\d*\)", label, re.I):
        return "available"
    if label.startswith("Nicht verfügbar:"):
        return "unavailable"
    return "unknown"


def results(hits, previous):
    current = {hit.detail_url: stock(hit) for hit in hits}
    # Missing or ambiguous results do not reset notification history.
    seen = {url for url in previous if current.get(url, "unknown") == "unknown"}
    seen.update(url for url, state in current.items() if state == "available")
    new = [
        hit for hit in hits
        if current[hit.detail_url] == "available" and hit.detail_url not in previous
    ]
    rank = {"available": 0, "unavailable": 1, "unknown": 2}
    ranked = sorted(hits, key=lambda hit: rank[current[hit.detail_url]])
    return sorted(seen)[:200], new, [
        dict(asdict(hit), stock=current[hit.detail_url]) for hit in ranked[:5]
    ]


class Wishes:
    def __init__(self, hass):
        self.hass = hass
        self.store = Store(hass, 1, KEY, private=True)
        self.data_lock = asyncio.Lock()
        self.cycle_lock = asyncio.Lock()
        self.items = {}

    async def commit(self, items):
        await self.store.async_save(items)
        self.items = items

    def list(self):
        return [
            {key: value for key, value in item.items() if key != "seen"}
            for item in self.items.values()
        ]

    async def refresh(self, ident, notify):
        item = self.items.get(ident)
        if item is None:
            return
        try:
            lock, rate = self.hass.data.setdefault(
                "giessen_bibliothek_catalog", (asyncio.Lock(), {"last": float("-inf")})
            )
            async with lock:
                delay = 1 - (monotonic() - rate["last"])
                if delay > 0:
                    await asyncio.sleep(delay)
                rate["last"] = monotonic()
                url, hits = await self.hass.async_add_executor_job(
                    search_catalog, item["query"], item["field"]
                )
            seen, new, previews = results(hits, set(item.get("seen", [])))
            change = dict(
                url=url, hits=previews, seen=seen, checked=dt_util.now().isoformat(), error=False
            )
        except (OSError, InvalidPage, ValueError):
            new, change = [], {"error": True}
        async with self.data_lock:
            if ident not in self.items:
                return
            updated = deepcopy(self.items)
            updated[ident].update(change)
            await self.commit(updated)
            if notify and new and item.get("checked"):
                self.hass.bus.async_fire(
                    EVENT,
                    {
                        "wish_id": ident,
                        "query": item["query"],
                        "title": new[0].title,
                        "detail_url": new[0].detail_url,
                        "new_count": len(new),
                    },
                )

    async def scheduled(self, _now):
        async with self.cycle_lock:
            for ident in list(self.items):
                await self.refresh(ident, True)


@websocket_api.websocket_command({
    vol.Required("type"): "giessen_bibliothek/wishes",
    vol.Optional("action", default="list"): vol.In(("list", "add", "remove")),
    vol.Optional("query"): str,
    vol.Optional("field", default="title"): vol.In(("title", "author")),
    vol.Optional("wish_id"): str,
})
@websocket_api.async_response
async def websocket_wishes(hass, connection, msg):
    state = hass.data[KEY]
    action = msg["action"]
    ident = msg.get("wish_id", "")
    if action == "add":
        query = " ".join(msg.get("query", "").split())
        field = msg["field"]
        if not 2 <= len(query) <= 120 or not any(c.isalnum() for c in query):
            connection.send_result(msg["id"], {"error": "invalid"})
            return
        async with state.data_lock:
            if any(
                w["query"].casefold() == query.casefold() and w["field"] == field
                for w in state.items.values()
            ):
                connection.send_result(msg["id"], {"error": "duplicate"})
                return
            if len(state.items) >= LIMIT:
                connection.send_result(msg["id"], {"error": "limit"})
                return
            ident = uuid4().hex
            updated = deepcopy(state.items)
            updated[ident] = {"id": ident, "query": query, "field": field, "hits": []}
            await state.commit(updated)
        if not state.cycle_lock.locked():
            async with state.cycle_lock:
                await state.refresh(ident, False)
    elif action == "remove":
        async with state.data_lock:
            if ident in state.items:
                updated = deepcopy(state.items)
                updated.pop(ident)
                await state.commit(updated)
    connection.send_result(msg["id"], {"items": state.list()})


async def setup_wishes(hass):
    state = Wishes(hass)
    state.items = await state.store.async_load() or {}
    hass.data[KEY] = state
    websocket_api.async_register_command(hass, websocket_wishes)
    async_track_time_change(hass, state.scheduled, hour=[8, 18], minute=0, second=0)
