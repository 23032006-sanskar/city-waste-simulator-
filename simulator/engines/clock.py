from dataclasses import dataclass
from datetime import datetime, timedelta

from domain.enums import DayOfWeek, Season

_WEEKDAY_TO_ENUM = {
    0: DayOfWeek.MONDAY,
    1: DayOfWeek.TUESDAY,
    2: DayOfWeek.WEDNESDAY,
    3: DayOfWeek.THURSDAY,
    4: DayOfWeek.FRIDAY,
    5: DayOfWeek.SATURDAY,
    6: DayOfWeek.SUNDAY,
}


def _season_for_month(month: int) -> Season:
    if month in (6, 7, 8, 9):
        return Season.MONSOON
    if month in (11, 12, 1, 2):
        return Season.WINTER
    if month in (3, 4, 5):
        return Season.SUMMER
    return Season.SPRING


@dataclass
class SimClock:
    _current: datetime
    _tick_length_minutes: int
    _tick_number: int = 0

    def __init__(self, start_datetime: datetime, tick_length_minutes: int) -> None:
        self._current = start_datetime
        self._tick_length_minutes = tick_length_minutes
        self._tick_number = 0

    def advance(self, ticks: int = 1) -> None:
        self._current += timedelta(minutes=self._tick_length_minutes * ticks)
        self._tick_number += ticks

    @property
    def sim_datetime(self) -> datetime:
        return self._current

    @property
    def tick_number(self) -> int:
        return self._tick_number

    @property
    def day_of_week(self) -> DayOfWeek:
        return _WEEKDAY_TO_ENUM[self._current.weekday()]

    @property
    def month(self) -> str:
        return self._current.strftime("%B")

    @property
    def season(self) -> Season:
        return _season_for_month(self._current.month)
