"""Set up access to the user's Gießen library account."""

from __future__ import annotations

from urllib.error import HTTPError, URLError

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from . import DOMAIN
from .koha import InvalidAuthentication, InvalidPage, KohaClient

_FIELDS = vol.Schema({
    vol.Required(CONF_USERNAME): TextSelector(),
    vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
})


class LibraryConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _validate(self, user_input: dict) -> str | None:
        if not user_input[CONF_USERNAME].strip() or not user_input[CONF_PASSWORD]:
            return "invalid_auth"
        client = KohaClient(user_input[CONF_USERNAME].strip(), user_input[CONF_PASSWORD])
        try:
            await self.hass.async_add_executor_job(client.fetch_checkouts)
        except InvalidAuthentication:
            return "invalid_auth"
        except HTTPError as err:
            return "invalid_auth" if err.code in (401, 403) else "cannot_connect"
        except (URLError, TimeoutError, OSError, InvalidPage):
            return "cannot_connect"
        return None

    async def async_step_user(self, user_input: dict | None = None):

        errors = {}
        if user_input is not None:
            if error := await self._validate(user_input):
                errors["base"] = error
            else:
                username = user_input[CONF_USERNAME].strip()
                self._async_abort_entries_match({CONF_USERNAME: username})
                await self.async_set_unique_id(username)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Stadtbibliothek Gießen · {username[-4:]}",
                    data={**user_input, CONF_USERNAME: user_input[CONF_USERNAME].strip()},
                )
        return self.async_show_form(step_id="user", data_schema=_FIELDS, errors=errors)

    async def async_step_reauth(self, entry_data: dict):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict | None = None):
        errors = {}
        if user_input is not None:
            if error := await self._validate(user_input):
                errors["base"] = error
            else:
                if user_input[CONF_USERNAME].strip() != self._get_reauth_entry().data[CONF_USERNAME]:
                    return self.async_abort(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(),
                    data_updates={**user_input, CONF_USERNAME: user_input[CONF_USERNAME].strip()},
                )
        return self.async_show_form(step_id="reauth_confirm", data_schema=_FIELDS, errors=errors)
