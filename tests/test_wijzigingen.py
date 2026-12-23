"""Het venster "Wat is er nieuw" en het uitlezen van de ingebakken CHANGELOG.md."""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from werkrooster_sync.core.wijzigingen import changelog_path, lees_wijzigingen

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_leest_nieuwste_versies_met_vervolgregels_en_zonder_markdown():
    tekst = """# Wijzigingen

## v3.0.0
- Eerste punt met `code` en **vet**.
- Tweede punt dat
  doorloopt op de volgende regel.

## v2.9.0
- Ouder punt.

## v2.8.0
- Nog ouder.
"""
    assert lees_wijzigingen(tekst, aantal=2) == [
        ("3.0.0", ["Eerste punt met code en vet.",
                   "Tweede punt dat doorloopt op de volgende regel."]),
        ("2.9.0", ["Ouder punt."]),
    ]


def test_ingebakken_changelog_staat_er():
    tekst = changelog_path().read_text(encoding="utf-8")
    assert len(lees_wijzigingen(tekst, aantal=5)) == 5


def test_bouwspec_bakt_de_changelog_in():
    spec = (Path(__file__).parents[1] / "WerkroosterSync.spec").read_text(encoding="utf-8")
    assert re.search(r'\("CHANGELOG\.md",\s*"\."\)', spec)


def test_venster_nieuwste_open_eerdere_dicht_en_uitklapbaar():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from werkrooster_sync.ui.wijzigingen_dialog import WijzigingenDialog

    app = QApplication.instance() or QApplication([])
    d = WijzigingenDialog()
    d.show()
    app.processEvents()
    assert len(d.versies) == 5
    assert d.versies[0].inhoud.isVisible()
    assert not any(v.inhoud.isVisible() for v in d.versies[1:])
    d.versies[3].kop.click()
    app.processEvents()
    assert d.versies[3].inhoud.isVisible()
    d.versies[3].kop.click()
    app.processEvents()
    assert not d.versies[3].inhoud.isVisible()
    d.close()
