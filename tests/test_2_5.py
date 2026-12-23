"""Versie 2.5.0: herinneringen volgen de instellingen, geen valse conflicten,
standaardinstellingen en veiliger ongedaan maken."""
from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from tests.nep_agenda import NepAgenda
from tests.test_bijwerken import D1, instellingen, rooster, stand, werk_bij
from werkrooster_sync.calendars.base import CalendarError
from werkrooster_sync.core import bijwerken as b
from werkrooster_sync.core.pdf_parser import _Dienst, _plak_nachtdiensten, Roster
from werkrooster_sync.core.settings import Settings

WEEK = [["DIENST 06:30-15:00"], ["DIENST 14:30-23:00"], [], ["DIENST 22:30-07:30"], []]
JA = b.Keuzes(verwijderen_bevestigd=True)


def ronde(agenda, s, keuzes=None):
    return werk_bij(agenda, rooster(WEEK, s=s), s, keuzes)


def herinneringen(agenda):
    return {i.start.day - D1.day: i.reminder_minutes for i in agenda.items.values()}


def test_tijden_van_de_foto_en_terug_naar_standaard():
    agenda, s = NepAgenda(), instellingen()
    for d, (van, tot) in zip(s.dienstsoorten, [("07:00", "15:00"), ("15:00", "23:00"),
                                               ("23:00", "07:00")]):
        d["van"], d["tot"] = van, tot
    s.save()
    ronde(agenda, s)
    assert [r.split()[-1] for r in stand(agenda)][:2] == ["Nacht", "Ochtend"]
    n = s.standaard()
    n.save()
    assert (n.calendar_name, n.calendar_key) == ("Werk", "agenda-1")
    _, uit = ronde(agenda, n)
    assert uit.ok and uit.toegevoegd == uit.verwijderd == 0
    assert [r.split()[-1] for r in stand(agenda)] == [
        "Ochtend", "Laat", "Vrij", "Nacht", "Slaapdag"]


def test_andere_herinnering_komt_ook_bij_bestaande_items():
    agenda, s = NepAgenda(), instellingen()
    s.reminders["ochtend"] = {"enabled": True, "minutes": 15}
    s.save()
    ronde(agenda, s)
    assert herinneringen(agenda)[0] == 15
    n = s.standaard()
    n.save()
    plan, uit = ronde(agenda, n)
    assert herinneringen(agenda)[0] == 60 and uit.bijgewerkt == 1
    assert ronde(agenda, n)[1].bijgewerkt == 0


def test_zelf_gezette_herinnering_blijft_ook_na_andere_instelling():
    agenda, s = NepAgenda(), instellingen()
    s.save()
    ronde(agenda, s)
    nr = next(k for k, i in agenda.items.items() if i.start.date() == D1)
    agenda.items[nr] = replace(agenda.items[nr], reminder_minutes=45)
    s.reminders["ochtend"] = {"enabled": True, "minutes": 30}
    s.save()
    ronde(agenda, s)
    assert agenda.items[nr].reminder_minutes == 45


def test_herinnering_van_voor_2_5_zonder_aantekening():
    """beheer.json van 2.4.0 weet niets over herinneringen; de geschiedenis in
    de instellingen wel."""
    agenda, s = NepAgenda(), instellingen()
    s.save()
    ronde(agenda, s)
    beheer = b.Beheer.laad()
    for a in beheer.data["agendas"].values():
        for d in a["dagen"].values():
            d.pop("herinnering")
    beheer.bewaar()
    s.reminders["laat"] = {"enabled": True, "minutes": 120}
    s.save()
    ronde(agenda, s)
    assert herinneringen(agenda)[1] == 120 and herinneringen(agenda)[0] == 60


def test_agenda_die_geen_herinnering_laat_weghalen_blijft_niet_vragen():
    agenda, s = NepAgenda(), instellingen()
    agenda.kan_herinnering_weghalen = False
    s.save()
    ronde(agenda, s)
    s.reminders["ochtend"] = {"enabled": False, "minutes": 60}
    s.save()
    plan, uit = ronde(agenda, s)
    assert uit.bijgewerkt == 0 and any("herinnering" in m for m in plan.meldingen)


@pytest.mark.parametrize("verander", [
    lambda s: s.display.update(ochtend="all_day"),
    lambda s: s.rules.update(na_nachtdienst="leeg"),
    lambda s: s.rules.update(empty_day_is_vrij=False),
])
def test_andere_weergave_is_geen_ander_rooster(verander):
    agenda, s = NepAgenda(), instellingen()
    ronde(agenda, s)
    verander(s)
    plan, _ = ronde(agenda, s, JA)
    assert not [d for d in plan.dagen if d.keuze_nodig]
    plan, _ = ronde(agenda, instellingen(), JA)
    assert not [d for d in plan.dagen if d.keuze_nodig]
    assert len(agenda.items) == 5


def test_vingerafdruk_van_2_4_geeft_geen_vals_conflict():
    agenda, s = NepAgenda(), instellingen()
    r = rooster(WEEK, s=s)
    werk_bij(agenda, r, s)
    beheer = b.Beheer.laad()
    dagen = next(iter(beheer.data["agendas"].values()))["dagen"]
    for sleutel in dagen:
        ruw = [x for x in r.shifts if f"{x.roster_date:%Y%m%d}" == sleutel]
        dagen[sleutel]["inhoud"] = b._afdruk_dag(ruw, True, True)
    beheer.bewaar()
    plan, _ = ronde(agenda, s)
    assert [d.uitkomst for d in plan.dagen] == [b.STAAT_ER_AL] * 5


def test_hele_dag_item_geeft_geen_melding_de_avond_ervoor():
    s = instellingen()
    s.display["ochtend"] = "all_day"
    r = rooster([["DIENST 07:00-16:00"], ["ZIEK 00:00-24:00"]], s=s)
    assert [x.reminder_minutes for x in r.shifts] == [None, None]
    s.reminders["ochtend"] = {"enabled": True, "minutes": 720}
    assert rooster([["DIENST 07:00-16:00"]], s=s).shifts[0].reminder_minutes == 720


def test_mislukte_toevoeging_die_toch_in_de_agenda_staat_wordt_opgeruimd():
    class Traag(NepAgenda):
        def add_item(self, *a):
            super().add_item(*a)
            raise CalendarError("geen antwoord")
    agenda = Traag()
    _, uit = werk_bij(agenda, rooster([["DIENST 07:00-16:00"]]))
    assert uit.niet_bijgewerkt and not agenda.items


def test_ongedaan_maken_bij_trage_agenda_kan_later_opnieuw():
    agenda = NepAgenda()
    werk_bij(agenda, rooster([["DIENST 07:00-16:00"]]))
    werk_bij(agenda, rooster([["DIENST 15:00-23:00"]],
                             gen=b.datetime(2026, 11, 21)))
    echt = dict(agenda.items)
    nr = next(iter(echt))
    agenda.items[nr] = replace(echt[nr], title="Ochtend")  # nog de oude stand
    uit = b.maak_ongedaan(agenda, b.Beheer.laad())
    assert uit.hersteld == 0 and uit.blijft_staan and b.kan_ongedaan()
    agenda.items = echt
    assert b.maak_ongedaan(agenda, b.Beheer.laad()).hersteld == 1
    assert "Ochtend" in stand(agenda)[0]


def test_ongedaan_maken_wacht_op_trage_agenda(monkeypatch):
    agenda = NepAgenda()
    werk_bij(agenda, rooster([["DIENST 07:00-16:00"]]))
    echt = dict(agenda.items)
    nr = next(iter(echt))
    agenda.items[nr] = replace(echt[nr], title="Iets ouds")
    monkeypatch.setattr(b, "HERLEES", (1,))
    monkeypatch.setattr(b.time, "sleep", lambda t: t and agenda.items.update(echt))
    assert b.maak_ongedaan(agenda, b.Beheer.laad()).hersteld == 1


def test_ongedaan_maken_ondanks_eigen_melding_van_de_agenda():
    agenda = NepAgenda()
    werk_bij(agenda, rooster([["DIENST 07:00-16:00"]]))
    nr = next(iter(agenda.items))
    agenda.items[nr] = replace(agenda.items[nr], reminder_minutes=15)
    assert b.maak_ongedaan(agenda, b.Beheer.laad()).hersteld == 1 and not agenda.items


def test_mac_herinnering_uit_en_weer_aan_blijft_de_instelling_volgen():
    class Mac(NepAgenda):
        kan_herinnering_weghalen = False

        def update_item(self, naam, key, item):
            if item.reminder_minutes is None:
                item = replace(item, reminder_minutes=self.items[item.native_id].reminder_minutes)
            super().update_item(naam, key, item)
    agenda, s = Mac(), instellingen()
    s.save()
    werk_bij(agenda, rooster([["DIENST 07:00-16:00"], []], s=s), s)
    s.reminders["ochtend"]["enabled"] = False
    s.save()
    werk_bij(agenda, rooster([["DIENST 07:00-16:00"], ["DIENST 15:00-23:00"]], s=s,
                             gen=b.datetime(2026, 11, 21)), s)
    s.reminders["ochtend"] = {"enabled": True, "minutes": 120}
    s.save()
    werk_bij(agenda, rooster([["DIENST 07:00-16:00"], ["DIENST 15:00-23:00"]], s=s,
                             gen=b.datetime(2026, 11, 21)), s)
    assert herinneringen(agenda)[0] == 120


def test_hele_dag_na_avonddienst_is_geen_rest_van_een_nacht():
    dagen = {date(2027, 1, 4): [_Dienst("DIENST 22:00-00:00")],
             date(2027, 1, 5): [_Dienst("DIENST 00:00-24:00")]}
    _plak_nachtdiensten(dagen, Roster(), Settings())
    assert dagen[date(2027, 1, 5)]


def test_vreemde_geschiedenis_in_instellingen_breekt_niets():
    s = Settings.from_dict({"eerdere_herinneringen": {"laat": [None, 5, "x", True], "nacht": 3}})
    assert s.eerdere_herinneringen == {"laat": [None, 5]}
