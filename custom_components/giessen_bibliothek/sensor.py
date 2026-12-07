"""Current loans and return dates."""

from dataclasses import asdict

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .koha import ACCOUNT_URL


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([LibraryLoans(entry.runtime_data)])


class LibraryLoans(CoordinatorEntity, SensorEntity):
    _attr_name = "Stadtbibliothek Ausleihen"
    def __init__(self, coordinator):
        super().__init__(coordinator)
        entry = coordinator.config_entry
        if entry.unique_id is not None:
            self._attr_name += f" · {entry.title}"
        self._attr_unique_id = "giessen_bibliothek_ausleihen" if entry.unique_id is None else f"{entry.entry_id}_giessen_bibliothek_ausleihen"

    _attr_icon = "mdi:bookshelf"
    _unrecorded_attributes = frozenset({"ausleihen"})

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "konto": ACCOUNT_URL,
            "offene_gebuehren_cent": self.coordinator.fee_cents,
            "bibliothek_entry_id": self.coordinator.config_entry.entry_id,
            "ausleihen": [
                {
                    **asdict(loan),
                    "due": loan.due.isoformat(),
                    "renewable_from": loan.renewable_from.isoformat() if loan.renewable_from else None,
                }
                for loan in self.coordinator.data
            ],
        }
