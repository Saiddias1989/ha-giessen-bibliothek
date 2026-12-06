"""Read-only return calendar, with one all-day event per due date."""
from collections import defaultdict
from datetime import timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ReturnCalendar(entry.runtime_data)])


class ReturnCalendar(CoordinatorEntity, CalendarEntity):
    def __init__(self, coordinator):
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_returns"
        self._attr_name = f"{entry.title} Rückgaben"

    def _events(self):
        dates = defaultdict(list)
        for loan in self.coordinator.data:
            dates[loan.due].append(loan.title)
        for day, titles in sorted(dates.items()):
            yield CalendarEvent(start=day, end=day + timedelta(days=1),
                                summary=f"Bibliothek · {len(titles)} zurückgeben",
                                description="\n".join(sorted(titles)))

    @property
    def event(self):
        today = dt_util.now().date()
        return next((event for event in self._events() if event.start >= today), None)

    async def async_get_events(self, hass, start_date, end_date):
        return [event for event in self._events()
                if dt_util.start_of_local_day(event.start) < end_date
                and dt_util.start_of_local_day(event.end) > start_date]
