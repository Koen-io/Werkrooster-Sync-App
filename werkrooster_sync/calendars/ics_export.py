"""Universal fallback backend: writes a cleaned-up .ics file.

The generated file contains the renamed shifts including reminders (VALARM),
and is opened with the system's default calendar application afterwards. This
makes the app work with *any* calendar program on macOS, Windows or Linux
(Google Agenda via import, Thunderbird, Windows Agenda, enz.).

Duplicate detection is not possible in this mode, because the app never sees
the target calendar — the calendar app's own import dialog handles that.
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..core.models import Shift
from .base import CalendarBackend, CalendarError

CALENDAR_LABEL = "Standaard agenda-app (.ics import)"


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y%m%dT%H%M%S")


def _fmt_date(dt: datetime) -> str:
    return dt.strftime("%Y%m%d")


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\r", "\n")  # a bare CR breaks strict readers such as iOS
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """Split a line into pieces of at most 75 bytes (RFC 5545 3.1); iOS
    refuses files with longer lines. Never cuts a character in half."""
    out, part = [], ""
    for ch in line:
        limit = 75 if not out else 74  # continuation lines start with a space
        if len((part + ch).encode("utf-8")) > limit:
            out.append(part)
            part = ""
        part += ch
    out.append(part)
    return "\r\n ".join(out)


#: The roster times are Dutch local time. Without a time zone ("floating")
#: some apps, iOS among them, refuse or shift the items.
_TZID = "Europe/Amsterdam"
_VTIMEZONE = [
    "BEGIN:VTIMEZONE", f"TZID:{_TZID}",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200", "TZNAME:CEST",
    "DTSTART:19700329T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
    "BEGIN:STANDARD", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "TZNAME:CET",
    "DTSTART:19701025T030000", "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
    "END:VTIMEZONE",
]


class IcsExportBackend(CalendarBackend):
    id = "ics_export"
    label = "Andere agenda-app (.ics export)"
    can_inspect_calendar = False

    def __init__(self, output_dir: Path | None = None, open_after: bool = True):
        self.output_dir = output_dir
        self.open_after = open_after
        self._buffer: list[Shift] = []
        self.last_output: Path | None = None

    def is_available(self) -> bool:
        return True

    def list_calendars(self) -> list[str]:
        return [CALENDAR_LABEL]

    def begin(self, calendar_name: str) -> None:
        self._buffer = []

    def add_shift(self, calendar_name: str, shift: Shift) -> None:
        self._buffer.append(shift)

    def finalize(self) -> None:
        if not self._buffer:
            return
        out_dir = self.output_dir or Path.home() / "Downloads"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            out_dir = Path.home()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = out_dir / f"Werkrooster_{stamp}.ics"

        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//WerkroosterSync//NL",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            *_VTIMEZONE,
        ]
        now = datetime.now(timezone.utc)
        for shift in self._buffer:
            lines.append("BEGIN:VEVENT")
            # Vaste UID (zie bijwerken.vaste_uids): opnieuw inlezen werkt dan
            # in agenda-apps die dat ondersteunen het item bij, in plaats van
            # er een tweede naast te zetten.
            lines.append(f"UID:{shift.uid or uuid.uuid4()}@werkroostersync")
            lines.append(f"DTSTAMP:{_fmt(now)}Z")
            if shift.all_day:
                lines.append(f"DTSTART;VALUE=DATE:{_fmt_date(shift.start)}")
                # An all-day DTEND is exclusive and must be at least one day
                # after DTSTART, also for timed shifts shown as all-day items.
                end_day = max(shift.end.date(), shift.start.date() + timedelta(days=1))
                lines.append(f"DTEND;VALUE=DATE:{end_day.strftime('%Y%m%d')}")
            else:
                lines.append(f"DTSTART;TZID={_TZID}:{_fmt(shift.start)}")
                end = shift.end if shift.end > shift.start else shift.start
                lines.append(f"DTEND;TZID={_TZID}:{_fmt(end)}")
            lines.append(f"SUMMARY:{_escape(shift.display_name)}")
            if shift.location:
                lines.append(f"LOCATION:{_escape(shift.location)}")
            if shift.description:
                lines.append(f"DESCRIPTION:{_escape(shift.description)}")
            if shift.reminder_minutes is not None:
                lines.append("BEGIN:VALARM")
                lines.append("ACTION:DISPLAY")
                lines.append(f"DESCRIPTION:{_escape(shift.display_name)}")
                lines.append(f"TRIGGER:-PT{abs(int(shift.reminder_minutes))}M")
                lines.append("END:VALARM")
            lines.append("END:VEVENT")
        lines.append("END:VCALENDAR")

        try:
            path.write_text("\r\n".join(_fold(x) for x in lines) + "\r\n",
                            encoding="utf-8", newline="")
        except OSError as exc:
            raise CalendarError(f"Kan exportbestand niet schrijven: {exc}") from exc
        self.last_output = path
        self._buffer = []

        if self.open_after:
            self._open(path)

    @staticmethod
    def _open(path: Path) -> None:
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            elif os.name == "nt":
                os.startfile(str(path))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError:
            pass  # file is saved; opening it is best-effort
