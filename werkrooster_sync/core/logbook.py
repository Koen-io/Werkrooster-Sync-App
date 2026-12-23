"""The app's log file ("logboek").

One small rotating text file in the user's settings directory. It records
what the app did and what went wrong, so a problem can be looked into
afterwards. Rule for everything that is logged: counts, dates and error
texts only — never roster contents, titles or calendar names.
"""
from __future__ import annotations

import logging
import re
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import settings

log = logging.getLogger("werkrooster_sync")


def log_path() -> Path:
    return settings._user_config_dir() / "logboek.txt"


def setup(on_crash=None) -> None:
    """Start logging to the file and record every uncaught error.
    ``on_crash(message)`` is called (if given) to tell the user."""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=300_000, backupCount=1, encoding="utf-8"
        )
    except OSError:
        return  # no log file is no reason not to start
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    def crashed(exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        log.critical("Onverwachte fout", exc_info=(exc_type, exc, tb))
        if on_crash:
            try:
                on_crash(f"{exc_type.__name__}: {exc}")
            except Exception:  # the messenger must never crash the crash handler
                pass

    sys.excepthook = crashed
    threading.excepthook = lambda args: crashed(
        args.exc_type, args.exc_value, args.exc_traceback
    )


def zonder_inhoud(exc: BaseException | None) -> str:
    """Soort fout en plek in de code, zonder de foutmelding zelf: die van de
    pdf-lezer kan stukken van het rooster bevatten."""
    delen = []
    while exc is not None:
        plek = " < ".join(f"{Path(f.filename).name}:{f.lineno}"
                          for f in reversed(traceback.extract_tb(exc.__traceback__)))
        delen.append(f"{type(exc).__name__} ({plek})")
        exc = exc.__cause__ or exc.__context__
    return "; door ".join(delen)


def tail(lines: int = 120) -> str:
    """The last *lines* lines of the log, for sending along with feedback.
    The user's home directory is replaced by "~" so the account name on the
    computer does not travel along."""
    try:
        text = log_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(schoon(r) for r in text.splitlines()[-lines:])


def schoon(regel: str) -> str:
    """Haal uit een logregel wat iets over de persoon kan zeggen: de thuismap
    (ook als C:\\Users\\NAAM~1 of met schuine strepen) en tekst tussen
    aanhalingstekens (agendanamen en titels in foutmeldingen van de agenda)."""
    # Van een programmaregel ("File ...bijwerken.py, line 12") blijft de naam staan.
    regel = re.sub(r'File "(?:[^"]*[\\/])?([^"\\/]+\.py)"', r"File \1", regel)
    regel = regel.replace(str(Path.home()), "~")
    # Een accountnaam kan spaties hebben: weg tot de volgende schuine streep.
    naam = r"[^\\/\"\n]+"
    regel = re.sub(rf"(?i)[a-z]:[\\/]+(users|documents and settings)[\\/]+{naam}", "~", regel)
    regel = re.sub(rf"[\\/]+(Users|home)[\\/]+{naam}", "~", regel)
    regel = re.sub(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’', '"…"', regel)
    regel = re.sub(r"(?<!\w)'[^'\n]*'(?!\w)", '"…"', regel)
    return regel[:500]
