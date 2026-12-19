"""Home Assistant integration for the Gießen library."""

from __future__ import annotations

from asyncio import Lock
from dataclasses import asdict
from time import monotonic
from datetime import timedelta
import logging
import re
from urllib.error import HTTPError, URLError

import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .catalog import search_catalog
from .wishes import setup_wishes
from .koha import InvalidAuthentication, InvalidPage, KohaClient, Loan

DOMAIN = "giessen_bibliothek"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.CALENDAR]
WARNING_DAYS = 5
_LOGGER = logging.getLogger(__name__)


class LibraryCoordinator(DataUpdateCoordinator[tuple[Loan, ...]]):
    """Poll the OPAC once per hour for all library sensors."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: KohaClient) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN,
            update_interval=timedelta(hours=1),
        )
        self.client = client
        self.fee_cents: int | None = None
        self._request_lock = Lock()
        self._last_renewal_attempt: dict[str, tuple[str, int | None, str]] = {}

    async def _async_update_data(self) -> tuple[Loan, ...]:
        try:
            async with self._request_lock:
                loans = await self.hass.async_add_executor_job(self.client.fetch_checkouts)
                try:
                    self.fee_cents = await self.hass.async_add_executor_job(self.client.fetch_fee_cents)
                except (OSError, InvalidPage):
                    self.fee_cents = None
                return loans
        except InvalidAuthentication as err:
            raise ConfigEntryAuthFailed("Library login was rejected") from err
        except HTTPError as err:
            if err.code in (401, 403):
                raise ConfigEntryAuthFailed("Library login was rejected") from err
            raise UpdateFailed(f"Library HTTP status {err.code}") from err
        except (URLError, TimeoutError, OSError, InvalidPage) as err:
            raise UpdateFailed("The library checkout list could not be updated") from err

    async def async_renew_checkout(self, issue_id: str, due: str, renewals_left: int | None) -> str:
        async with self._request_lock:
            attempt = self._last_renewal_attempt.get(issue_id)
            if attempt is not None and attempt[:2] == (due, renewals_left):
                return "unconfirmed" if attempt[2] == "unconfirmed" else "changed"
            try:
                result = await self.hass.async_add_executor_job(
                    self.client.renew_checkout, issue_id, due, renewals_left,
                )
            except InvalidAuthentication:
                return "auth"
            except HTTPError as err:
                return "auth" if err.code in (401, 403) else "unavailable"
            except (OSError, InvalidPage):
                return "unavailable"
            if result.status in ("renewed", "unconfirmed"):
                self._last_renewal_attempt[issue_id] = (due, renewals_left, result.status)
            if result.loans is not None:
                self.async_set_updated_data(result.loans)
            return result.status


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    websocket_api.async_register_command(hass, _websocket_renew)
    websocket_api.async_register_command(hass, _websocket_catalog)
    await setup_wishes(hass)
    return True


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/catalog_search",
    vol.Required("query"): str,
    vol.Optional("field", default="all"): vol.In(("all", "title", "author", "isbn")),
})
@websocket_api.async_response
async def _websocket_catalog(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    query = msg["query"].strip()
    if not 2 <= len(query) <= 120:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Invalid catalogue search")
        return
    lock, rate = hass.data.setdefault(f"{DOMAIN}_catalog", (Lock(), {"last": float("-inf")}))
    if lock.locked() or monotonic() - rate["last"] < 1:
        connection.send_result(msg["id"], {"status": "busy"})
        return
    async with lock:
        rate["last"] = monotonic()
        try:
            url, hits = await hass.async_add_executor_job(search_catalog, query, msg["field"])
        except (OSError, InvalidPage, ValueError):
            connection.send_result(msg["id"], {"status": "unavailable"})
            return
    connection.send_result(msg["id"], {
        "status": "ok", "url": url, "hits": [asdict(hit) for hit in hits],
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/renew_checkout",
    vol.Optional("entry_id"): str,
    vol.Required("issue_id"): str,
    vol.Required("expected_due"): str,
    vol.Required("expected_renewals_left"): vol.Any(int, None),
})
@websocket_api.async_response
async def _websocket_renew(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    issue_id = msg["issue_id"]
    due = msg["expected_due"]
    left = msg["expected_renewals_left"]
    if not re.fullmatch(r"[0-9]{1,15}", issue_id) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due):
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Invalid checkout")
        return
    entries = hass.config_entries.async_entries(DOMAIN)
    entry = next((item for item in entries if item.entry_id == msg.get("entry_id")), None)
    if "entry_id" not in msg and len(entries) == 1:
        entry = entries[0]
    if entry and entry.state is not ConfigEntryState.LOADED:
        entry = None
    status = "unavailable" if entry is None else await entry.runtime_data.async_renew_checkout(issue_id, due, left)
    connection.send_result(msg["id"], {"status": status})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = KohaClient(entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
    coordinator = LibraryCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
