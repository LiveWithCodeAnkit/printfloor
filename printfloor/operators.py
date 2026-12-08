"""A shared queue for start and unload visits.

None operators, or zero handling minutes, books nothing. Starts may overlap.
A finite headcount with a positive handling time allows only that many visits
at once, and each visit must finish inside 08:00–20:00.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from printfloor.config import OPERATOR_WINDOW_END, OPERATOR_WINDOW_START, WORKING_WEEKDAYS
from printfloor.timing import snap_to_operator_window


class OperatorBoard:
    def __init__(self, operators: int | None, handling_minutes: int) -> None:
        if operators is not None and operators < 1:
            raise ValueError("operator headcount must be at least 1")
        if handling_minutes < 0:
            raise ValueError("handling minutes must be >= 0")
        self.operators = operators
        self.handling_minutes = handling_minutes
        self.bookings: list[tuple[datetime, datetime]] = []

    def clone(self) -> OperatorBoard:
        """A copy. Estimates reserve on the copy and leave this board unchanged."""

        other = OperatorBoard(self.operators, self.handling_minutes)
        other.bookings = list(self.bookings)
        return other

    @property
    def active(self) -> bool:
        return self.operators is not None and self.handling_minutes > 0

    def pin(self, moment: datetime) -> None:
        """Keep a visit that has already been promised. Do not move it."""

        if not self.active:
            return
        start = snap_to_operator_window(moment)
        self.bookings.append((start, start + timedelta(minutes=self.handling_minutes)))

    def reserve(self, moment: datetime) -> datetime:
        """Earliest visit at or after `moment` that a free operator can take."""

        start = snap_to_operator_window(moment)
        if not self.active:
            return start
        for _ in range(2000):
            end = start + timedelta(minutes=self.handling_minutes)
            if not _block_fits(start, end):
                start = snap_to_operator_window(
                    datetime.combine(start.date() + timedelta(days=1), OPERATOR_WINDOW_START)
                )
                continue
            if _overlap(self.bookings, start, end) < self.operators:
                self.bookings.append((start, end))
                return start
            release = min(
                finish
                for begin, finish in self.bookings
                if begin < end and finish > start
            )
            nxt = snap_to_operator_window(release)
            if nxt <= start:
                nxt = snap_to_operator_window(start + timedelta(minutes=1))
            start = nxt
        raise RuntimeError(f"no operator free at or after {moment}")


def _block_fits(start: datetime, end: datetime) -> bool:
    if start.weekday() not in WORKING_WEEKDAYS:
        return False
    if start.date() != end.date():
        return False
    if start.time() < OPERATOR_WINDOW_START or start.time() > OPERATOR_WINDOW_END:
        return False
    return end.time() <= OPERATOR_WINDOW_END


def _overlap(bookings: list[tuple[datetime, datetime]], start: datetime, end: datetime) -> int:
    return sum(1 for begin, finish in bookings if begin < end and finish > start)
