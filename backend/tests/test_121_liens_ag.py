"""Liens d'e-mail vers la page AG (tâche 121) : chaque message pointe vers l'onglet utile.

Avant la refonte les trois messages citaient l'URL nue `{url}/ag`. Ils visent maintenant l'onglet
où le destinataire agit : Séance pour « répondre en ligne », Date pour un sondage de dates.
"""
from datetime import date, datetime
from types import SimpleNamespace

from app.core.config import get_settings
from app.services.emailer import (
    convocation_texte,
    lien_ag,
    rappel_sondage_syndic_texte,
    sondage_invitation_texte,
)


def _copro(frontend_url: str = "https://copro.exemple.fr"):
    return SimpleNamespace(nom="Résidence A", frontend_url=frontend_url)


def _ag(ag_id: int | None = 7, type_ag: str = "annuelle"):
    return SimpleNamespace(
        id=ag_id, type_ag=type_ag, date=date(2027, 3, 15), heure="18:00", lieu="Salle",
        lien_visio="", rappel_jours=21,
        sondage=SimpleNamespace(
            date_limite=datetime(2027, 1, 5, 18, 0), duree_minutes=60,
            propositions=[SimpleNamespace(date=date(2027, 3, 15), heure_debut="18:00",
                                          heure_fin="20:00", ordre=0)],
        ),
    )


def test_convocation_lien_onglet_seance():
    corps = convocation_texte(_copro(), _ag(), [], "Le syndic")
    assert "https://copro.exemple.fr/ag/7/seance" in corps.splitlines()
    # L'ancienne URL nue a disparu : plus de ligne qui s'arrête à /ag.
    assert "https://copro.exemple.fr/ag" not in corps.splitlines()


def test_convocation_consultation_ecrite_lien_ordre_du_jour():
    corps = convocation_texte(_copro(), _ag(type_ag="consultation_ecrite"), [], "Le syndic")
    assert "https://copro.exemple.fr/ag/7/ordre-du-jour" in corps.splitlines()
    assert "https://copro.exemple.fr/ag/7/seance" not in corps


def test_sondage_invitation_lien_date():
    corps = sondage_invitation_texte(_copro(), _ag(), "Le syndic")
    assert "https://copro.exemple.fr/ag/7/date" in corps.splitlines()
    assert "https://copro.exemple.fr/ag" not in corps.splitlines()


def test_rappel_syndic_lien_date():
    corps = rappel_sondage_syndic_texte(_copro(), _ag(), "Fred")
    assert "https://copro.exemple.fr/ag/7/date" in corps.splitlines()
    assert "https://copro.exemple.fr/ag" not in corps.splitlines()


def test_lien_sans_adresse_publique(monkeypatch):
    monkeypatch.setattr(get_settings(), "frontend_url", "")
    copro = _copro(frontend_url="")
    corps = [
        convocation_texte(copro, _ag(), [], "Le syndic"),
        sondage_invitation_texte(copro, _ag(), "Le syndic"),
        rappel_sondage_syndic_texte(copro, _ag(), "Fred"),
    ]
    for texte in corps:
        assert "http" not in texte
        assert "/ag" not in texte


def test_lien_ag_sans_id_ne_produit_pas_none():
    assert lien_ag(_copro(), SimpleNamespace()) == "https://copro.exemple.fr/ag"
    assert lien_ag(_copro(), _ag(ag_id=None), "seance") == "https://copro.exemple.fr/ag"
    corps = convocation_texte(_copro(), _ag(ag_id=None), [], "Le syndic")
    assert "/ag/None" not in corps


def test_lien_ag_sans_etape_reste_sur_ag():
    assert lien_ag(_copro(), _ag()) == "https://copro.exemple.fr/ag"


def test_lien_ag_adresse_de_la_copropriete_prioritaire(monkeypatch):
    monkeypatch.setattr(get_settings(), "frontend_url", "https://instance.exemple.fr")
    corps = convocation_texte(_copro("https://ma-copro.fr"), _ag(), [], "Le syndic")
    assert "https://ma-copro.fr/ag/7/seance" in corps.splitlines()
    assert "instance.exemple.fr" not in corps


def test_lien_ag_sans_double_slash():
    assert lien_ag(_copro("https://copro.exemple.fr/"), _ag(), "date") == "https://copro.exemple.fr/ag/7/date"
