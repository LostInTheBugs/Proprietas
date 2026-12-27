"""Charges récupérables sur le locataire (décret n° 87-713 du 26 août 1987 ; demande de Fred, 08/12/2026).

Le copropriétaire bailleur doit savoir, pour une année, quelle part de ses charges il peut refacturer à son
locataire et quelle part reste à sa charge.

- Chaque dépense a un taux récupérable : par défaut celui de sa catégorie (énergie et entretien 100 % ; assurance,
  charges, autre et travaux 0 %), modifiable dépense par dépense (0 à 100 %, ex. 75 % pour un contrat d'ascenseur).
- La quote-part du lot suit la répartition de la dépense (clé ou tantièmes généraux, ou lot imputé) ; les
  versements au fonds de travaux et les remboursements d'avances ne sont pas des charges et ne figurent pas.
- Par copropriétaire et par année : détail par catégorie et par dépense, totaux récupérable / non récupérable ;
  PDF à remettre au locataire. Le syndic voit tout le monde ; un copropriétaire seulement lui-même.
"""
from io import BytesIO

from pypdf import PdfReader

from app.core.security import create_access_token
from app.models.mouvement import Mouvement
from tests.conftest import auth
from tests.test_regularisation_charges import _exercice


def _get(client, token, annee):
    r = client.get(f"/api/charges-recuperables?annee={annee}", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _ligne(d, lot):
    return next(x for x in d["lignes"] if lot in x["lots"])


def test_taux_par_defaut_de_la_categorie(client, db, copro_a, syndic_a, token_a):
    """Fixture : charges 700 et assurance 200 communes, entretien 50 imputé au lot 2, travaux 5 000 communs,
    fonds de travaux 100 (exclu) ; tantièmes 600 / 400."""
    ex, l1, l2 = _exercice(db, copro_a)
    d = _get(client, token_a, ex.annee)
    assert d["annee"] == ex.annee and ex.annee in d["annees"]
    un, deux = _ligne(d, "1"), _ligne(d, "2")
    assert (un["total"], un["recuperable"], un["non_recuperable"]) == (3540, 0, 3540)
    assert (deux["total"], deux["recuperable"], deux["non_recuperable"]) == (2410, 50, 2360)
    cats = {c["categorie"]: (c["total"], c["recuperable"]) for c in deux["categories"]}
    assert cats == {"charges": (280, 0), "assurance": (80, 0), "entretien": (50, 50), "travaux": (2000, 0)}
    assert all(dep["libelle"] != "Placement fonds" for dep in deux["depenses"])


def test_taux_modifie_sur_une_depense(client, db, copro_a, syndic_a, token_a):
    ex, l1, l2 = _exercice(db, copro_a)
    # Correction d'une dépense : elle se fait pendant l'exercice, avant l'approbation des comptes
    # (l'API refuse désormais de modifier un mouvement d'un exercice clôturé ou approuvé).
    ex.cloture, ex.comptes_approuves_le = False, None
    db.commit()
    m = db.query(Mouvement).filter(Mouvement.libelle == "Entretien").one()
    corps = {"date": m.date.isoformat(), "libelle": m.libelle, "type": "depense", "categorie": "charges",
             "montant": 700, "recuperable_pct": 75}
    r = client.put(f"/api/mouvements/{m.id}", json=corps, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["recuperable_pct"] == 75
    un = _ligne(_get(client, token_a, ex.annee), "1")
    assert (un["recuperable"], un["non_recuperable"]) == (315, 3225)     # 420 × 75 % ; 105 + 120 + 3 000
    dep = next(x for x in un["depenses"] if x["libelle"] == "Entretien")
    assert (dep["taux"], dep["quote_part"], dep["recuperable"]) == (75, 420, 315)

    corps["recuperable_pct"] = 120
    assert client.put(f"/api/mouvements/{m.id}", json=corps, headers=auth(token_a)).status_code == 422


def test_coproprietaire_voit_le_sien_et_son_pdf(client, db, copro_a, syndic_a, token_a):
    ex, l1, l2 = _exercice(db, copro_a)
    token2 = create_access_token(l2.proprietaire_id, copro_a.id)
    d = _get(client, token2, ex.annee)
    assert [x["lots"] for x in d["lignes"]] == [["2"]]
    r = client.get(f"/api/charges-recuperables/pdf?annee={ex.annee}&personne_id={l2.proprietaire_id}",
                   headers=auth(token2))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    r = client.get(f"/api/charges-recuperables/pdf?annee={ex.annee}&personne_id={l1.proprietaire_id}",
                   headers=auth(token2))
    assert r.status_code == 403
    assert client.get(f"/api/charges-recuperables/pdf?annee={ex.annee}&personne_id={l1.proprietaire_id}",
                      headers=auth(token_a)).status_code == 200


def test_annee_sans_exercice(client, db, copro_a, syndic_a, token_a):
    ex, *_ = _exercice(db, copro_a)
    d = _get(client, token_a, ex.annee - 5)
    assert all(x["total"] == 0 for x in d["lignes"])


def test_pdf_detail_par_defaut_et_sans_detail(client, db, copro_a, syndic_a, token_a):
    """Le détail des dépenses est inclus par défaut ; `detail=0` ne garde que le récapitulatif et les totaux."""
    ex, l1, l2 = _exercice(db, copro_a)
    url = f"/api/charges-recuperables/pdf?annee={ex.annee}&personne_id={l2.proprietaire_id}"

    def texte(r):
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
        assert r.content.startswith(b"%PDF")
        return " ".join(" ".join((p.extract_text() or "") for p in PdfReader(BytesIO(r.content)).pages).split())

    complet = texte(client.get(url, headers=auth(token_a)))
    assert "Récapitulatif par nature de charges" in complet
    assert "Détail des dépenses récupérables" in complet and "Montant total" in complet
    assert "Débouchage lot 2" in complet and "2 410,00 €" in complet

    resume = texte(client.get(url + "&detail=0", headers=auth(token_a)))
    assert "Récapitulatif par nature de charges" in resume and "2 410,00 €" in resume
    assert "Détail des dépenses récupérables" not in resume and "Montant total" not in resume
    assert "Débouchage lot 2" not in resume
