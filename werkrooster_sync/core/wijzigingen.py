"""De wijzigingen per versie, uit de CHANGELOG.md die in de app is ingebakken.

Geen internet nodig: het bestand gaat bij het bouwen mee (WerkroosterSync.spec).
"""
from __future__ import annotations

import re
from pathlib import Path

from ..resources import assets_dir


def changelog_path() -> Path:
    # Ingebakken naast de map assets; tijdens ontwikkelen is dat de repo zelf.
    return assets_dir().parent / "CHANGELOG.md"


def lees_wijzigingen(tekst: str, aantal: int = 5) -> list[tuple[str, list[str]]]:
    """[(versie, [punt, ...]), ...] voor de nieuwste ``aantal`` versies.

    Alleen kopjes ``## vX.Y.Z`` tellen; een punt is een regel die met ``- ``
    begint, met ingesprongen vervolgregels erachter geplakt.
    """
    versies: list[tuple[str, list[str]]] = []
    for regel in tekst.splitlines():
        kop = re.match(r"##\s+v(\d+(?:\.\d+)*)\s*$", regel.strip())
        if kop:
            if len(versies) == aantal:
                break
            versies.append((kop.group(1), []))
        elif versies and regel.strip().startswith("## "):
            break  # een ander soort kopje: daar houdt de lijst op
        elif versies and regel.lstrip().startswith("- "):
            versies[-1][1].append(_kaal(regel.lstrip()[2:]))
        elif versies and versies[-1][1] and regel[:1].isspace() and regel.strip():
            versies[-1][1][-1] += " " + _kaal(regel)  # ingesprongen vervolgregel
    return [v for v in versies if v[1]]


def _kaal(tekst: str) -> str:
    """Markdown-tekens eruit; het venster toont platte tekst."""
    return re.sub(r"\*\*|`", "", tekst).strip()


def ingebakken_wijzigingen(aantal: int = 5) -> list[tuple[str, list[str]]]:
    try:
        tekst = changelog_path().read_text(encoding="utf-8")
    except OSError:
        return []
    return lees_wijzigingen(tekst, aantal)
