"""Classify roster items into vrij / ochtend / laat / nacht / dienst /
afspraak, or mark them as roster noise to ignore.

The pipeline per item:

0. **Time extraction** — roster exports (BVCM/Outlook) deliver shifts as
   all-day events with the real times only in the title, e.g.
   ``[C1] 12785201 DIENST 07:00 - 16:00``. Those times are pulled out of the
   title and the item becomes a real timed shift ("00:00 - 24:00" keeps
   meaning the whole day). An end time before the start time wraps to the
   next day (night shifts).
1. **Keywords** — a configured keyword in the title decides the category;
   the longest matching keyword wins across all categories (so the specific
   dienst-code "bver_quara" beats the shorter verlof-keyword "bver").
   Negeren keywords ([Rust], pauze, verjaardag) drop roster noise; vrij
   keywords cover all BVCM verlof registrations (vakantie, verlof, lfu,
   zorg, rver, geb_verl, …); afspraak keywords (ziek, consig, cursus, …)
   keep their own title.
2. **All-day** items without any keyword are treated as regular all-day
   appointments (afspraak) that keep their own title.
3. **Duration** — a timed item without a keyword shorter than
   ``min_shift_hours`` (default 5) is not a whole shift: it becomes an
   *afspraak* at its exact times.
4. **Start-hour windows** — otherwise the start hour decides: nacht
   (20:00–04:59), ochtend (05:00–11:59), laat (12:00–19:59) by default.
   Dienst-codes (A5.x, A6.x, …) deliberately have no keywords: their name
   should come from the start time.
5. Anything left becomes *dienst*.

Shifts from a concept roster (``[C1]``/``[C2]`` title prefix) optionally get
a " (concept)" suffix on their calendar name.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta

from .models import Shift, ShiftType, make_sync_id
from .settings import Settings

#: Everything that can end up in the calendar (i.e. not roster noise).
_SYNCABLE = {
    ShiftType.VRIJ,
    ShiftType.OCHTEND,
    ShiftType.LAAT,
    ShiftType.NACHT,
    ShiftType.DIENST,
    ShiftType.AFSPRAAK,
}

#: "07:00 - 16:00", "7.30-16.00", "23:00 – 07:30" …
_TIME_RANGE_RE = re.compile(
    r"(\d{1,2})[:.](\d{2})\s*[-–—]\s*(\d{1,2})[:.](\d{2})"
)
_CONCEPT_RE = re.compile(r"^\s*\[c\d+\]", re.IGNORECASE)
#: Work shifts get this location, so phones see it as the user's work place.
WERKLOCATIE = "Werk"
_WERK = {ShiftType.OCHTEND, ShiftType.LAAT, ShiftType.NACHT, ShiftType.DIENST}
SLAAPDAG = "Slaapdag"
#: Een herinnering bij een hele-dag-item telt vanaf middernacht. Korter dan dit
#: (minuten) zou hij laat op de avond ervoor afgaan; dan komt er geen.
HELE_DAG_VANAF = 240


def extract_summary_times(shift: Shift, settings: Settings) -> None:
    """Turn an all-day roster item into a timed one using the times in its
    title. Mutates the shift in place."""
    if not settings.rules.get("parse_times_from_title", True):
        return
    if not shift.all_day:
        return
    m = _TIME_RANGE_RE.search(shift.original_summary)
    if not m:
        return
    h1, m1, h2, m2 = (int(g) for g in m.groups())
    if h1 > 23 or m1 > 59 or h2 > 24 or m2 > 59:
        return
    if (h1, m1) == (0, 0) and (h2 in (0, 24)) and m2 == 0:
        return  # "00:00 - 24:00" really is the whole day
    day = shift.start.date()
    start = datetime.combine(day, time(h1, m1))
    end = datetime.combine(day, time(0 if h2 == 24 else h2, m2))
    if end <= start:
        end += timedelta(days=1)
    shift.start, shift.end, shift.all_day = start, end, False


#: Category order used to break ties between equally long keywords.
_KEYWORD_PRIORITY = (
    ShiftType.NEGEREN,
    ShiftType.VRIJ,
    ShiftType.OCHTEND,
    ShiftType.LAAT,
    ShiftType.NACHT,
    ShiftType.DIENST,
    ShiftType.AFSPRAAK,  # e.g. "ziek": keeps its own title
)


def _keyword_category(summary: str, keywords: dict, eigen: list[str] = ()) -> str | None:
    """The category whose keyword matches the summary.

    The *longest* matching keyword wins across all categories, so a specific
    code like "bver_quara" (dienst) beats the shorter verlof-keyword "bver".
    Ties fall back to the category order above.
    """
    s = summary.casefold()
    best_len, best = 0, None
    for sleutel in [t.value for t in _KEYWORD_PRIORITY] + list(eigen):
        for k in keywords.get(sleutel, []):
            k = k.strip().casefold()
            if k and len(k) > best_len and _begint_woord(s, k):
                best_len, best = len(k), sleutel
    return best


def _begint_woord(s: str, k: str) -> bool:
    """Past trefwoord *k* op *s*? Een kort trefwoord (minder dan 5 letters)
    alleen aan het begin van een woord: "rver" (rouwverlof) niet op "SERVER"
    en "laat" niet op "Plaatsing". Een langer woord mag overal staan, zodat
    "verlof" ook "Ouderschapsverlof" vangt."""
    if len(k) >= 5:
        return k in s
    i = s.find(k)
    while i >= 0:
        if i == 0 or not s[i - 1].isalpha():
            return True
        i = s.find(k, i + 1)
    return False


def _als_soort(sleutel: str) -> tuple[ShiftType, str]:
    """Sleutel -> (ShiftType, id van een eigen dienstsoort of "")."""
    try:
        return ShiftType(sleutel), ""
    except ValueError:
        return ShiftType.DIENST, sleutel


def _indeel(shift: Shift, settings: Settings) -> tuple[ShiftType, str, bool]:
    """(soort, eigen dienstsoort, onbekende code) voor één roosteritem."""
    keywords = settings.rules.get("keywords", {})
    eigen = [d["id"] for d in settings.dienstsoorten if d.get("id")]

    matched = _keyword_category(shift.original_summary, keywords, eigen)
    if matched is not None:
        return (*_als_soort(matched), False)

    if shift.all_day:
        # No keyword and genuinely a whole day: an ordinary all-day
        # appointment (keeps its own title), not a work shift. The app asks
        # the user once what such a code is.
        return ShiftType.AFSPRAAK, "", True

    # "DIENST" is het gewone woord voor een dienst. Elke andere code zonder
    # trefwoord is onbekend: indelen op tijd, maar wel één keer navragen.
    is_dienst = code_van(shift).casefold().startswith("dienst")
    duration_hours = (shift.end - shift.start).total_seconds() / 3600
    min_hours = float(settings.rules.get("min_shift_hours", 5))
    sleutel = settings.dienstsoort_voor(shift.start.hour * 60 + shift.start.minute)
    # The first half of a night shift that the roster cuts at midnight (the
    # rest is in the next roster) is short, but still a night shift.
    tot_middernacht = (shift.end.time() == time(0, 0)
                       and sleutel == ShiftType.NACHT.value)
    if duration_hours < min_hours and not tot_middernacht and not is_dienst:
        return ShiftType.AFSPRAAK, "", not is_dienst

    # The start time decides the dienstsoort; one that falls in no time
    # window becomes "Dienst".
    if sleutel:
        return (*_als_soort(sleutel), not is_dienst)
    return ShiftType.DIENST, "", not is_dienst


def classify(shift: Shift, settings: Settings) -> ShiftType:
    """Determine the shift type for a single roster item."""
    return _indeel(shift, settings)[0]


def code_van(shift: Shift) -> str:
    """De code van een roosteritem zonder tijden en conceptlabel ("TVT")."""
    code = _CONCEPT_RE.sub("", shift.original_summary)
    return re.sub(r"\s+", " ", _TIME_RANGE_RE.sub("", code)).strip(" -–—")


def onbekende_codes(shifts: list[Shift]) -> list[str]:
    """Codes in het rooster die de app niet kent: één keer vragen wat ze zijn."""
    return sorted({code_van(x) for x in shifts if x.onbekend and code_van(x)})


def apply_classification(shifts: list[Shift], settings: Settings) -> list[Shift]:
    """Classify every item and apply name, reminder, display mode and sync-ID."""
    for shift in shifts:
        extract_summary_times(shift, settings)
        shift.shift_type, shift.soort, shift.onbekend = _indeel(shift, settings)
    werkdagen = {x.start.date() for x in shifts if x.shift_type in _WERK}
    for shift in shifts:
        # Keep a concept flag set by the parser (PDF rosters carry it in the
        # document title instead of per-item [C1]/[C2] prefixes).
        shift.is_concept = shift.is_concept or bool(
            _CONCEPT_RE.match(shift.original_summary)
        )

        if shift.shift_type in (ShiftType.AFSPRAAK, ShiftType.NEGEREN):
            # These keep their own title from the roster; for appointments the
            # time range is stripped ("ZIEK 10:00-17:36" -> "ZIEK") since the
            # calendar item itself carries the times.
            title = shift.original_summary
            if shift.shift_type == ShiftType.AFSPRAAK:
                title = _TIME_RANGE_RE.sub("", title)
                title = re.sub(r"\s+", " ", title).strip(" -–—")
            shift.display_name = title or settings.name_for(shift.sleutel)
            if (shift.shift_type == ShiftType.AFSPRAAK and shift.is_concept
                    and settings.rules.get("mark_concept", True)):
                shift.display_name += " (concept)"
        else:
            shift.display_name = settings.name_for(shift.sleutel)
            if settings.rules.get("mark_concept", True) and shift.is_concept:
                shift.display_name += " (concept)"

        # "Ochtend - QRA": the roster's Informatie/Notitie right in the title.
        if (
            settings.info_in_title
            and shift.info
            and shift.shift_type != ShiftType.NEGEREN
            and shift.info.casefold() not in shift.display_name.casefold()
        ):
            shift.display_name += f" - {shift.info}"

        if shift.shift_type in _WERK and not shift.location:
            shift.location = WERKLOCATIE

        if shift.shift_type == ShiftType.NEGEREN:
            shift.reminder_minutes = None
        else:
            shift.reminder_minutes = settings.reminder_for(shift.sleutel)
            # Verlof met uren op een dag waarop je ook werkt is een halve
            # dag vrij: dat blijft een blok, anders lijkt de hele dag vrij.
            deel_vrij = (shift.shift_type == ShiftType.VRIJ and not shift.all_day
                         and shift.start.date() in werkdagen)
            if settings.display_for(shift.sleutel) == "all_day" and not deel_vrij:
                if not shift.all_day:
                    # Keep the real shift times visible in the item's notes.
                    times = f"Diensttijden: {shift.start:%H:%M}–{shift.end:%H:%M}"
                    if times not in shift.description:
                        shift.description = f"{times}\n{shift.description}".strip()
                shift.all_day = True
            # Een hele-dag-item begint om middernacht: "1 uur ervoor" zou de
            # avond ervoor om 23:00 afgaan. Alleen een ruime herinnering blijft.
            if shift.all_day and (shift.reminder_minutes or 0) < HELE_DAG_VANAF:
                shift.reminder_minutes = None

        # The sync-ID is derived from the roster event itself (not from the
        # display name), so a re-import recognises the item even after the
        # user renamed it in their calendar.
        shift.sync_id = make_sync_id(
            shift.uid, shift.original_summary, shift.start, shift.end
        )

    _dedupe_vrij_per_day(shifts)
    if settings.rules.get("empty_day_is_vrij", True):
        _synthesize_vrij_for_rust_days(shifts, settings)
    _dag_na_nacht(shifts, settings)
    shifts.sort(key=lambda s: s.start)
    return shifts


def _dag_na_nacht(shifts: list[Shift], settings: Settings) -> None:
    """The free day the app made after a night shift (work until 04:00 or
    later): keep it as Vrij, call it Slaapdag, or leave the day empty."""
    keuze = settings.rules.get("na_nachtdienst", "slaapdag")
    if keuze not in ("slaapdag", "leeg"):
        return
    ochtenden = {x.end.date() for x in shifts if x.shift_type in _WERK
                 and x.end.date() > x.start.date() and x.end.time() >= time(4)}
    keep = []
    for x in shifts:
        # Only the Vrij the app made itself, never leave from the roster.
        if (x.shift_type == ShiftType.VRIJ and x.original_summary == "Vrij"
                and x.start.date() in ochtenden):
            if keuze == "leeg":
                continue
            x.display_name = SLAAPDAG
            if settings.rules.get("mark_concept", True) and x.is_concept:
                x.display_name += " (concept)"
        keep.append(x)
    shifts[:] = keep


def _dedupe_vrij_per_day(shifts: list[Shift]) -> None:
    """One Vrij per day, always. Rosters can register a free day twice (e.g.
    VERLOF and [Vakantie] on the same date): keep a single Vrij item,
    preferring the whole-day one."""
    seen: set = set()
    keep: list[Shift] = []
    for s in sorted(shifts, key=lambda x: (x.start.date(), not x.all_day, x.start)):
        if s.shift_type == ShiftType.VRIJ:
            day = s.start.date()
            if day in seen:
                continue
            seen.add(day)
        keep.append(s)
    shifts[:] = keep


def _synthesize_vrij_for_rust_days(shifts: list[Shift], settings: Settings) -> None:
    """A day that only holds [Rust] blocks — whether 00:00-24:00 or partial
    like 07:00-00:00 — and no shift, leave or appointment is a free day: add
    one Vrij item for it. Days that already carry a Vrij (or any other
    syncable item) are left alone, so no doubles can occur."""
    by_date: dict = {}
    for s in shifts:
        by_date.setdefault(s.start.date(), []).append(s)

    for day, items in sorted(by_date.items()):
        if any(x.shift_type in _SYNCABLE for x in items):
            continue
        rust = [
            x
            for x in items
            if x.shift_type == ShiftType.NEGEREN
            and "[rust]" in x.original_summary.casefold()
        ]
        if not rust:
            continue
        start = datetime.combine(day, time.min)
        end = start + timedelta(days=1)
        vrij = Shift(
            start=start,
            end=end,
            original_summary="Vrij",
            all_day=True,
        )
        vrij.shift_type = ShiftType.VRIJ
        vrij.is_concept = any(x.is_concept for x in rust)
        vrij.display_name = settings.name_for(ShiftType.VRIJ)
        if settings.rules.get("mark_concept", True) and vrij.is_concept:
            vrij.display_name += " (concept)"
        vrij.reminder_minutes = settings.reminder_for(ShiftType.VRIJ)
        if (vrij.reminder_minutes or 0) < HELE_DAG_VANAF:
            vrij.reminder_minutes = None
        # Same deterministic ID basis as an explicit Vrij day ("vrij" + date),
        # so re-imports and PDF/ICS cross-imports dedupe cleanly.
        vrij.sync_id = make_sync_id("", "vrij", start, end)
        shifts.append(vrij)
