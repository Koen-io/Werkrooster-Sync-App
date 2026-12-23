"""Versie 2.5.0, de schermen: veilig sluiten, opnieuw proberen, standaard-
instellingen, het rooster opnieuw aanbieden en passen op een klein scherm."""
from __future__ import annotations

import threading
from dataclasses import replace
from datetime import date

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QLabel, QPushButton  # noqa: E402

from tests.test_ui_smoke import DEFINITIEF, TESTS, app, venster, wacht  # noqa: E402,F401
from werkrooster_sync.calendars.base import CalendarError  # noqa: E402
from werkrooster_sync.core import bijwerken as bw  # noqa: E402
from werkrooster_sync.core.settings import Settings  # noqa: E402


def opruimen(app):  # noqa: F811
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def knoppen(w):
    return {k.text(): k for k in w.findChildren(QPushButton) if k.text()}


def test_scherm_sluiten_terwijl_de_agenda_nog_zoekt(app, venster):  # noqa: F811
    w, agenda = venster
    door, echt = threading.Event(), agenda.calendars
    agenda.calendars = lambda: (door.wait(10), echt())[1]
    w.open_instelhulp()
    draad = w._extra._worker
    assert draad.isRunning()
    w._sluit_extra()
    opruimen(app)  # hier stopte 2.4.0 de hele app
    assert w._extra is None and draad.isRunning()
    door.set()
    draad.wait()
    opruimen(app)


def test_ongedaan_maken_vanuit_instellingen(app, venster):  # noqa: F811
    w, agenda = venster
    w.load_files([str(DEFINITIEF)])
    wacht(app, w)
    w.start_bijwerken()
    wacht(app, w)
    assert agenda.items
    w.open_settings()
    w._extra.ongedaan.emit()  # de knop zelf staat uit als dit systeem geen agenda-app kent
    assert w._extra is None and w._bezig and w._schrijft
    wacht(app, w)
    assert not agenda.items and "teruggezet" in w.klaar_titel.text()


def test_agenda_onbereikbaar_geeft_knop_opnieuw_proberen(app, venster):  # noqa: F811
    w, agenda = venster
    echt = agenda.read_items

    def stuk(*a):
        raise CalendarError("De Agenda-app reageert niet.")
    agenda.read_items = stuk
    w.load_files([str(DEFINITIEF)])
    wacht(app, w)
    assert not w.zet_btn.isEnabled()
    agenda.read_items = echt
    knoppen(w)["Opnieuw proberen"].click()
    app.processEvents()
    wacht(app, w)
    assert w.plannen and w.zet_btn.isEnabled()


def test_concept_en_definitief_schrijft_elke_dag_maar_een_keer(app, venster, monkeypatch):  # noqa: F811
    from tests.test_bijwerken import rooster
    from werkrooster_sync.ui import main_window as mw

    w, agenda = venster
    concept = rooster([["DIENST 07:00-16:00"], ["DIENST 07:00-16:00"]], concept=True, s=w.settings)
    definitief = rooster([["DIENST 15:00-23:00"]], gen=bw.datetime(2026, 11, 21), s=w.settings)
    stapel = [concept, definitief]
    monkeypatch.setattr(mw, "read_roster", lambda pad, s: stapel.pop(0))
    echt, toegevoegd = agenda.add_item, []
    agenda.add_item = lambda *a: (toegevoegd.append(a), echt(*a))[1]
    w.load_files([str(DEFINITIEF), str(DEFINITIEF)])
    wacht(app, w)
    w.start_bijwerken()
    wacht(app, w)
    assert len(toegevoegd) == 2 == len(agenda.items)
    titels = sorted(i.title for i in agenda.items.values())
    assert titels == ["Laat", "Ochtend (concept)"]


def test_standaardinstellingen_pas_na_opslaan_en_rooster_opnieuw(app, venster):  # noqa: F811
    w, agenda = venster
    for d, (van, tot) in zip(w.settings.dienstsoorten,
                             [("07:30", "15:00"), ("15:00", "23:00"), ("23:00", "07:30")]):
        d["van"], d["tot"] = van, tot
    w.settings.save()
    w.load_files([str(DEFINITIEF)])
    wacht(app, w)
    w.start_bijwerken()
    wacht(app, w)
    assert any(i.title.startswith("Nacht") for i in agenda.items.values())

    w.open_settings()
    paneel = w._extra
    paneel._bevestig_standaard = lambda: True
    paneel.standaard_btn.click()
    assert paneel.soorten_editor.tijd_edits["ochtend"].text() == "05:00"
    assert Settings.load().dienstsoorten[0]["van"] == "07:30", "nog niets opgeslagen"
    paneel._save()
    assert Settings.load().dienstsoorten[0]["van"] == "05:00"
    assert Settings.load().calendar_name == "Werk"
    # Er staat nog een rooster open: dat wordt meteen opnieuw doorgerekend,
    # of de app biedt het laatste rooster aan.
    app.processEvents()
    wacht(app, w)
    assert w.pagina.currentIndex() == 1
    assert "was “Nacht" in " ".join(x.text() for x in w.findChildren(QLabel))
    w.start_bijwerken()
    wacht(app, w)
    assert not any(i.title.startswith("Nacht") for i in agenda.items.values())


def test_na_herstart_biedt_opslaan_het_laatste_rooster_aan(app, venster):  # noqa: F811
    w, agenda = venster
    w.settings.laatste_roosters = [str(DEFINITIEF)]
    w.settings.save()
    w.open_settings()
    w._extra._save()  # niets veranderd: geen vraag
    assert not w.roosters
    w.open_settings()
    w._extra.name_edits["vrij"].setText("Lekker vrij")
    w._extra._save()
    wacht(app, w)
    assert w.roosters and w.pagina.currentIndex() == 1


def test_eigen_herinnering_en_hele_dag(app):  # noqa: F811
    from werkrooster_sync.ui.settings_dialog import SettingsPanel

    s = Settings(backend_id="ics_export")
    s.reminders["laat"] = {"enabled": True, "minutes": 45}
    p = SettingsPanel(s)
    combo = p.display_combos["nacht"]
    combo.setCurrentIndex(combo.findData("all_day"))
    p._save()
    s = Settings.load()
    assert s.reminders["laat"]["minutes"] == 45, "opslaan mag een eigen tijd niet wissen"
    assert not s.reminders["nacht"]["enabled"], "een uur vóór middernacht heeft geen zin"


def test_begintijden_sluiten_aan_en_waarschuwen(app):  # noqa: F811
    from werkrooster_sync.ui.wizard import DienstsoortenEditor

    s = Settings()
    e = DienstsoortenEditor(s, [390])
    assert not e.waarschuwingen()
    e.tijd_edits["ochtend"].setText("07:00")
    assert s.dienstsoort_voor(390) == "nacht"
    assert "06:00" in e.waarschuwingen()[0] and "Nacht" in e.voorbeeld_lbl.text()
    assert {d["id"]: d["tot"] for d in s.dienstsoorten}["nacht"] == "07:00"
    assert e.controleer()
    e.tijd_edits["laat"].setText("07:00")
    assert not e.controleer()


def test_gemaakte_keuze_is_terug_te_draaien(app, venster):  # noqa: F811
    from tests.test_ui_smoke import _oud_rooster

    w, agenda = venster
    _oud_rooster(agenda, w.settings)
    for i in list(agenda.items.values()):
        if i.start.day == 30:
            agenda.items[i.native_id] = replace(i, title="Ochtend - ruil")
    w.load_files([str(DEFINITIEF)])
    wacht(app, w)
    w._kies_dag("overschrijf_aangepast", date(2027, 4, 30))
    w._laten.add(date(2027, 4, 30))
    w._plan()
    wacht(app, w)
    knoppen(w)["Opnieuw kiezen"].click()
    app.processEvents()
    wacht(app, w)
    assert not w._laten and w.keuzes == bw.Keuzes()
    assert any(d.keuze_nodig for p in w.plannen for d in p.dagen)


def test_past_op_een_klein_laptopscherm(app, venster):  # noqa: F811
    from werkrooster_sync.ui import theme

    theme.laad_lettertype()  # zoals de echte app; anders meet je een ander lettertype
    w, _ = venster
    w.show()
    w.resize(900, 500)
    w.load_files([str(DEFINITIEF)])
    wacht(app, w)
    assert (w.width(), w.height()) == (900, 500)
    onder = w.zet_btn.mapTo(w, w.zet_btn.rect().bottomRight())
    assert w.rect().contains(onder)
    w.start_bijwerken()
    wacht(app, w)
    for maak in (w.open_settings, w.open_instelhulp):
        maak()
        wacht(app, w)
        assert (w.width(), w.height()) == (900, 500)
        vak = w._extra_vak
        assert not vak.horizontalScrollBar().maximum(), (
            maak.__name__, vak.widget().minimumSizeHint())


def test_logboek_houdt_bestandsnaam_en_verbergt_accountnaam():
    from werkrooster_sync.core.logbook import schoon

    r = schoon('  File "/Applications/x.app/Contents/werkrooster_sync/core/bijwerken.py", line 12')
    assert "bijwerken.py" in r and "Applications" not in r
    assert "Vries" not in schoon(r"fout in C:\Users\Jan de Vries\Desktop\x.pdf")
    assert "Vries" not in schoon(r"error at C:\Users\Jan de Vries")
    assert "Neil" not in schoon(r"C:\Users\Jan O'Neil\AppData\x")


def test_foutmeldingen_in_het_logboek_zonder_inhoud():
    from werkrooster_sync.calendars.outlook_windows import _uitleg
    from werkrooster_sync.core.logbook import schoon, zonder_inhoud

    try:
        try:
            raise ValueError("b'Jansen 12345678'")
        except ValueError as exc:
            raise RuntimeError("Jansen") from exc
    except RuntimeError as exc:
        tekst = zonder_inhoud(exc)
    assert "Jansen" not in tekst and "ValueError" in tekst and "test_ui_2_5.py" in tekst
    fout = Exception()
    fout.excepinfo = (0, "Outlook", "Kan de map “jan@voorbeeld.nl” niet openen.")
    assert "jan@voorbeeld.nl" in _uitleg(fout) and "jan@" not in schoon(_uitleg(fout))


def test_app_vanuit_downloads_wordt_herkend(monkeypatch):
    from werkrooster_sync.core import updater

    monkeypatch.setattr(updater.sys, "platform", "darwin")
    assert not updater.op_tijdelijke_plek()
    monkeypatch.setattr(updater.sys, "executable",
                        "/private/var/folders/x/AppTranslocation/1/d/W.app/Contents/MacOS/W")
    assert updater.op_tijdelijke_plek()


def test_voorbeeldrooster_behoudt_kolommen_op_vervolgpagina(monkeypatch):
    from werkrooster_sync.core import voorbeeld

    kop = [(10, "Datum"), (60, "Soort"), (120, "Activiteit")]
    paginas = [[kop, [(10, "01-01-2027"), (60, "DIENST")]], [[(60, "DIENST"), (120, "Jansen")]]]
    monkeypatch.setattr(voorbeeld, "PdfReader", lambda p: type("R", (), {"pages": paginas}))
    monkeypatch.setattr(voorbeeld, "_page_rows", lambda p: p)
    monkeypatch.setattr(voorbeeld, "_find_header", lambda r: (
        0, [(10, "datum"), (60, "soort"), (120, "activiteit")]) if r[0] is kop else None)
    laatste = voorbeeld.voorbeeld_uit_pdf("x").strip().splitlines()[-1]
    assert laatste == "60:DIENST  120:xxxxxx"
