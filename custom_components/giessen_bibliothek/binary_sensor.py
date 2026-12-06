"""Return warning for loans due within five calendar days."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import WARNING_DAYS
from .koha import days_until


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([LibraryDueWarning(entry.runtime_data)])


class LibraryDueWarning(CoordinatorEntity, BinarySensorEntity):
    _attr_name = "Stadtbibliothek Rückgabewarnung"
    _attr_unique_id = "giessen_bibliothek_rueckgabewarnung"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:book-clock-outline"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=0),
        )

    async def _midnight(self, _now) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        return any(days_until(loan.due, dt_util.now().date()) <= WARNING_DAYS for loan in self.coordinator.data)
