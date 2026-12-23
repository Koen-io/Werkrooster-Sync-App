"""Verbeterpunten uit de grote nakijkronde van november 2026."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from tests.nep_agenda import NepAgenda, Uitgevallen
from tests.test_bijwerken import D1, GEN, ZONDER_VRIJ, instellingen, rooster, stand, werk_bij
from werkrooster_sync.core import bijwerken as b
from werkrooster_sync.core import pdf_parser, settings as settings_mod
from werkrooster_sync.core.classifier import apply_classification
from werkrooster_sync.core.models import Shift, ShiftType
from werkrooster_sync.core.settings import Settings


def _soort(code: str) -> ShiftType:
    start = datetime(2026, 11, 23)
    x = Shift(start=start, end=start + timedelta(days=1), original_summary=code, all_day=True)
    return apply_classification([x], Settings())[0].shift_type


# --- trefwoorden alleen aan het begin van een woord --------------------
@pytest.mark.parametrize("code, soort", [
    ("SERVER 07:00-16:00", ShiftType.OCHTEND),     # niet "rver" (rouwverlof)
    ("Plaatsing 07:00-16:00", ShiftType.OCHTEND),  # niet "laat"
    ("RVER", ShiftType.VRIJ),
    ("Nachtdienst 07:00-16:00", ShiftType.NACHT),  # trefwoord vooraan in het woord
    ("A5 laat 07:00-16:00", ShiftType.LAAT),
    ("Ouderschapsverlof", ShiftType.VRIJ),         # lang trefwoord mag middenin
])
def test_trefwoord_past_alleen_op_woordbegin(code, soort):
    assert _soort(code) == soort


# --- nachtdienst op de grens van twee roosters --------------------------
def test_halve_nacht_tot_middernacht_blijft_een_nachtdienst():
    assert _soort("DIENST 22:30-00:00") == ShiftType.NACHT
    assert _soort("DIENST 00:00-07:30") == ShiftType.NACHT
    # Een korte afspraak overdag blijft een afspraak.
    assert _soort("OVERLEG 10:00-11:30") == ShiftType.AFSPRAAK


def test_melding_bij_nacht_op_de_laatste_dag():
    laatste = date(2026, 11, 29)
    r = pdf_parser.Roster(periode=(date(2026, 11, 23), laatste))
    dagen = {laatste: [pdf_parser._Dienst("DIENST 22:30-00:00")]}
    pdf_parser._meld_nacht_op_grens(dagen, r, Settings())
    assert len(r.meldingen) == 1 and "29-11-2026" in r.meldingen[0]

    r2 = pdf_parser.Roster(periode=(date(2026, 11, 23), laatste))
    pdf_parser._meld_nacht_op_grens({laatste: [pdf_parser._Dienst("DIENST 07:00-16:00")]},
                                    r2, Settings())
    assert not r2.meldingen


# --- meerdere roosters in één keer: samen ongedaan te maken -------------
def test_ongedaan_draait_alle_roosters_van_een_ronde_terug():
    agenda = NepAgenda()
    s = instellingen(**ZONDER_VRIJ)
    beheer = b.Beheer.laad()
    eerste = rooster([["DIENST 07:00-16:00"]], s=s)
    tweede = rooster([["DIENST 13:00-22:00"]], eerste=D1 + timedelta(days=28), s=s)
    for r in (eerste, tweede):
        plan = b.maak_plan(r, r.shifts, agenda, s, beheer, None)
        assert b.voer_uit(plan, agenda, beheer, None, None, "ronde-1").ok
    assert len(stand(agenda)) == 2

    terug = b.maak_ongedaan(agenda, b.Beheer.laad())
    assert not terug.fouten and terug.hersteld == 2
    assert stand(agenda) == []


def test_uitval_in_het_tweede_rooster_houdt_het_eerste_ongedaan_te_maken():
    agenda = NepAgenda()
    s = instellingen(**ZONDER_VRIJ)
    beheer = b.Beheer.laad()
    eerste = rooster([["DIENST 07:00-16:00"]], s=s)
    tweede = rooster([["DIENST 13:00-22:00"], ["DIENST 13:00-22:00"]],
                     eerste=D1 + timedelta(days=28), s=s)
    plan = b.maak_plan(eerste, eerste.shifts, agenda, s, beheer, None)
    b.voer_uit(plan, agenda, beheer, None, None, "ronde-1")
    # Uitval vóór de tweede dag: de volgende start moet nog echt iets doen.
    agenda.breek_bij, agenda.breek_na_uitvoeren = agenda.schrijfacties + 2, False
    with pytest.raises(Uitgevallen):
        plan = b.maak_plan(tweede, tweede.shifts, agenda, s, beheer, None)
        b.voer_uit(plan, agenda, beheer, None, None, "ronde-1")
    agenda.breek_bij = None

    # Nieuwe start van de app: een andere ronde maakt het rooster af.
    beheer = b.Beheer.laad()
    plan = b.maak_plan(tweede, tweede.shifts, agenda, s, beheer, None)
    assert b.voer_uit(plan, agenda, beheer, None, None, "ronde-2").ok
    assert len(stand(agenda)) == 3
    terug = b.maak_ongedaan(agenda, b.Beheer.laad())
    assert not terug.fouten
    assert stand(agenda) == []


def test_zonder_ronde_blijft_alleen_de_laatste_ongedaan_te_maken():
    agenda = NepAgenda()
    s = instellingen(**ZONDER_VRIJ)
    werk_bij(agenda, rooster([["DIENST 07:00-16:00"]], s=s), s)
    werk_bij(agenda, rooster([["DIENST 13:00-22:00"]], eerste=D1 + timedelta(days=28),
                             gen=GEN + timedelta(days=1), s=s), s)
    b.maak_ongedaan(agenda, b.Beheer.laad())
    assert len(stand(agenda)) == 1


# --- aantekeningen niet op te slaan: agenda is wel bijgewerkt -----------
def test_fout_bij_opslaan_aantekeningen_houdt_de_uitkomst(monkeypatch):
    agenda = NepAgenda()
    s = instellingen(**ZONDER_VRIJ)

    def kapot(self):
        raise PermissionError(13, "Toegang geweigerd")

    monkeypatch.setattr(b.Beheer, "bewaar", kapot)
    _plan, uit = werk_bij(agenda, rooster([["DIENST 07:00-16:00"]], s=s), s)
    assert uit.toegevoegd == 1 and uit.fouten and "aantekeningen" in uit.fouten[0]
    assert any(r.get("fase") == "einde" for r in b._lees_journaal())


def test_journaal_met_onbekend_veld_is_nog_te_lezen():
    item = b._item_uit({"native_id": "1", "title": "x", "start": "2026-11-23T07:00:00",
                        "end": "2026-11-23T16:00:00", "veld_uit_de_toekomst": 1})
    assert item.title == "x"


# --- instellingen ------------------------------------------------------
def test_instellingen_met_bom_zijn_leesbaar(tmp_path):
    pad = tmp_path / "settings.json"
    Settings(calendar_name="Werk").save(pad)
    pad.write_bytes(b"\xef\xbb\xbf" + pad.read_bytes())
    assert Settings.load(pad).calendar_name == "Werk"
    assert settings_mod.laadprobleem == ""


def test_kapotte_instellingen_worden_gemeld_en_bewaard(tmp_path):
    pad = tmp_path / "settings.json"
    pad.write_text("{ dit is geen json", encoding="utf-8")
    assert Settings.load(pad).calendar_name == Settings().calendar_name
    assert "standaardinstellingen" in settings_mod.laadprobleem
    assert (tmp_path / "settings.json.kapot").read_text(encoding="utf-8").startswith("{ dit")

    Settings(calendar_name="Werk").save(pad)      # goed
    Settings(calendar_name="Werk").save(pad)      # nu is er ook een reservekopie
    pad.write_text("kapot", encoding="utf-8")
    assert Settings.load(pad).calendar_name == "Werk"
    assert "vorige" in settings_mod.laadprobleem


# --- schermen ----------------------------------------------------------
@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_keuzekaart_werkt_met_het_toetsenbord(app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from werkrooster_sync.ui.widgets import KeuzeKaart

    kaart = KeuzeKaart("Apple Agenda", "uitleg")
    geklikt = []
    kaart.clicked.connect(lambda: geklikt.append(1))
    assert kaart.focusPolicy() == Qt.FocusPolicy.TabFocus
    assert kaart.accessibleName() == "Apple Agenda"
    QTest.keyClick(kaart, Qt.Key.Key_Return)
    QTest.keyClick(kaart, Qt.Key.Key_Space)
    assert len(geklikt) == 2


def test_updatevenster_sluit_niet_tijdens_downloaden(app):
    from werkrooster_sync.core.updater import UpdateInfo
    from werkrooster_sync.ui.update_dialog import UpdateDialog

    class Bezig:
        def isRunning(self):  # noqa: N802 (Qt API)
            return True

    velden = UpdateInfo.__dataclass_fields__
    info = UpdateInfo(**{k: ("2.2.0" if k == "version" else "" if f.type in ("str", str)
                             else 0) for k, f in velden.items()})
    d = UpdateDialog(info, "2.1.0")
    d.show()
    d._worker = Bezig()
    d.reject()
    assert d.isVisible()
    d._worker = None
    d.reject()
    assert not d.isVisible()
