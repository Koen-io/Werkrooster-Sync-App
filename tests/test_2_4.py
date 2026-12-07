"""Versie 2.4.0: indeling, herinnering bij aanpassen en ongedaan maken."""
from datetime import datetime, timedelta

from tests.nep_agenda import NepAgenda
from tests.test_bijwerken import GEN, ZONDER_VRIJ, instellingen, rooster, stand, werk_bij
from werkrooster_sync.core import bijwerken as b
from werkrooster_sync.core.classifier import apply_classification, onbekende_codes
from werkrooster_sync.core.models import Shift, ShiftType

DAG = datetime(2027, 3, 1)


def deel_in(*soorten, concept=False):
    shifts = []
    for soort in soorten:
        x = Shift(start=DAG, end=DAG + timedelta(days=1), original_summary=soort, all_day=True)
        x.is_concept = concept
        shifts.append(x)
    return apply_classification(shifts, instellingen())


def test_korte_dienst_blijft_een_dienst():
    (x,) = deel_in("DIENST 13:00-17:30")
    assert x.shift_type == ShiftType.LAAT and not x.onbekend


def test_onbekende_code_met_tijden_wordt_nagevraagd():
    xs = deel_in("XYZ 07:00-15:00")
    assert xs[0].shift_type == ShiftType.OCHTEND
    assert onbekende_codes(xs) == ["XYZ"]
    assert onbekende_codes(deel_in("DIENST 07:00-15:00")) == []


def test_halve_dag_verlof_blijft_een_blok_en_hele_dag_verlof_niet():
    half = [x for x in deel_in("VERLOF 08:00-12:00", "DIENST 13:00-18:30")
            if x.shift_type == ShiftType.VRIJ]
    assert [(x.all_day, x.start.hour, x.end.hour) for x in half] == [(False, 8, 12)]
    (heel,) = deel_in("VERLOF 08:00-16:30")
    assert heel.shift_type == ShiftType.VRIJ and heel.all_day


def test_afspraak_uit_conceptrooster_heet_concept():
    (x,) = deel_in("CONSIG 07:00-16:00", concept=True)
    assert x.shift_type == ShiftType.AFSPRAAK and x.display_name == "CONSIG (concept)"
    assert deel_in("CONSIG 07:00-16:00")[0].display_name == "CONSIG"


def test_herinnering_volgt_het_rooster_als_de_soort_verandert():
    agenda = NepAgenda()
    werk_bij(agenda, rooster([[]]))                                  # Vrij: geen herinnering
    assert [i.reminder_minutes for i in agenda.items.values()] == [None]
    werk_bij(agenda, rooster([["DIENST 07:00-16:30"]], gen=GEN + timedelta(days=1)))
    (item,) = agenda.items.values()
    assert item.title.startswith("Ochtend") and item.reminder_minutes == 60


def test_eigen_herinnering_blijft_bij_dezelfde_soort():
    agenda = NepAgenda()
    werk_bij(agenda, rooster([["DIENST 07:00-16:30"]], concept=True))
    (nummer,) = agenda.items
    agenda.items[nummer].reminder_minutes = 15                      # zelf veranderd
    werk_bij(agenda, rooster([["DIENST 07:00-16:30"]], gen=GEN + timedelta(days=1)))
    assert agenda.items[nummer].title == "Ochtend - Werk" or "concept" not in agenda.items[nummer].title
    assert agenda.items[nummer].reminder_minutes == 15


def test_ongedaan_maken_na_concept_en_definitief_in_een_ronde_laat_niets_achter():
    agenda = NepAgenda()
    s = instellingen(**ZONDER_VRIJ)
    beheer = b.Beheer.laad()
    concept = rooster([["DIENST 07:00-16:00"]], concept=True, s=s)
    definitief = rooster([["DIENST 07:00-12:00", "DIENST 13:00-18:00"]],
                         gen=GEN + timedelta(days=1), s=s)
    for r in (concept, definitief):
        plan = b.maak_plan(r, r.shifts, agenda, s, beheer, None)
        b.voer_uit(plan, agenda, beheer, b.Keuzes(verwijderen_bevestigd=True), None, "r1")
    assert len(stand(agenda)) == 2
    terug = b.maak_ongedaan(agenda, b.Beheer.laad())
    assert not terug.fouten and stand(agenda) == []


def test_mac_herinnering_lezen():
    from werkrooster_sync.calendars.macos_calendar import _minuten_vooraf
    assert [_minuten_vooraf(t) for t in ("-60", "0", "-30,0", "", "missing value", "540")] == [
        60, 0, 30, None, None, None]
