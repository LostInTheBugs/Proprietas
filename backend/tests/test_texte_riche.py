"""Texte détaillé d'une résolution : nettoyage HTML à liste blanche et rendu PDF.

Le stockage est un sous-ensemble HTML limité (p, br, strong, em, u, ul, ol, li, h3), sans attribut.
Un texte historique en clair est converti à la volée (ligne vide = paragraphe, retour à la ligne
simple = <br/>). Le PV reportlab rend les listes avec des puces et les numéros.
"""
import re
import time
import tracemalloc
from io import BytesIO

import pytest
from pypdf import PdfReader

from app.models.ag import AG, Resolution
from app.services.pv_pdf import generer_pv_pdf
from app.services.texte_riche import (TableauTropGrand, nettoyer_texte_riche,
                                      nettoyer_texte_riche_lisible, vers_flowables)
from tests.conftest import auth
from tests.test_pdf import _pdf_non_vide, _setup, _texte_pdf


def test_balises_autorisees_conservees():
    html = ("<h3>Objet</h3><p>Un <strong>texte</strong> <em>italique</em> <u>souligné</u>.</p>"
            "<ul><li>Puces</li></ul><ol><li>Un</li><li>Deux</li></ol><p>Ligne<br/>suivante</p>")
    assert nettoyer_texte_riche(html) == html


def test_balises_interdites_et_attributs_retires():
    sale = ('<div class="x"><p style="color:red" onclick="evil()">Bonjour <span>monde</span> '
            '<a href="http://exemple.fr" target="_blank">lien</a></p>'
            '<img src="x" onerror="alert(1)"></div>')
    propre = nettoyer_texte_riche(sale)
    assert propre == "<p>Bonjour monde lien</p>"
    for interdit in ("div", "span", "img", "href", "style", "onclick", "onerror", "class", "src"):
        assert interdit not in propre


def test_script_et_style_supprimes_avec_leur_contenu():
    sale = '<p>Avant</p><script>alert("xss")</script><style>p{color:red}</style><p onclick="x()">Après</p>'
    propre = nettoyer_texte_riche(sale)
    assert propre == "<p>Avant</p><p>Après</p>"
    for absent in ("script", "alert", "style", "color", "onclick"):
        assert absent not in propre


def test_texte_brut_existant_conserve():
    brut = "Première ligne\nDeuxième ligne\n\nSecond paragraphe"
    assert nettoyer_texte_riche(brut) == "<p>Première ligne<br/>Deuxième ligne</p><p>Second paragraphe</p>"


def test_texte_brut_caracteres_speciaux_echappes():
    assert nettoyer_texte_riche("Loyer < 500 € & charges") == "<p>Loyer &lt; 500 € &amp; charges</p>"


def test_balises_non_refermees_fermees_et_vide():
    assert nettoyer_texte_riche("<p>Un <strong>texte") == "<p>Un <strong>texte</strong></p>"
    assert nettoyer_texte_riche("<p></p>") == ""
    assert nettoyer_texte_riche("") == ""
    assert nettoyer_texte_riche(None) == ""


def test_vers_flowables_vide():
    assert vers_flowables("") == []
    assert vers_flowables("<p></p>") == []


def test_api_nettoie_texte_a_l_ecriture_et_relit_le_texte_brut(client, token_a, db, copro_a):
    h = auth(token_a)
    ag = client.post("/api/ag", json={"date": "2026-06-15", "type_ag": "annuelle"}, headers=h).json()
    sale = ('<p onclick="x()" style="color:red">Texte <script>alert(1)</script>'
            '<strong>gras</strong></p><img src=x onerror=alert(1)>')
    r = client.post(f"/api/ag/{ag['id']}/resolutions",
                    json={"numero": 1, "libelle": "Travaux", "texte": sale, "majorite": "art24"}, headers=h)
    assert r.status_code in (200, 201), r.text
    assert r.json()["texte"] == "<p>Texte <strong>gras</strong></p>"
    db.expire_all()
    en_base = db.query(Resolution).filter(Resolution.ag_id == ag["id"]).first()
    assert en_base.texte == "<p>Texte <strong>gras</strong></p>", "le nettoyage se fait À L'ÉCRITURE, pas seulement à la sortie"

    # Texte en clair historique (déjà en base, hors API) : relu converti en paragraphes, sans perte.
    en_base.texte = "Ligne une\nLigne deux\n\nNouveau paragraphe"
    db.commit()
    ags = client.get("/api/ag", headers=h).json()
    relue = next(res for a in ags if a["id"] == ag["id"] for res in a["resolutions"] if res["id"] == en_base.id)
    assert relue["texte"] == "<p>Ligne une<br/>Ligne deux</p><p>Nouveau paragraphe</p>"


def test_pv_pdf_texte_mis_en_forme(client, token_a, db, copro_a):
    _p, _lot, _ex, _appel, ag, res = _setup(client, token_a, db, copro_a)
    h = auth(token_a)
    texte = ('<h3>Objet des travaux</h3><p>Un texte <strong>en gras</strong> pour le PV.</p>'
             '<ul><li>Premier point</li><li>Deuxième point</li></ul>'
             '<ol><li>Étape un</li><li>Étape deux</li></ol>')
    r = client.put(f"/api/resolutions/{res['id']}", json={
        "numero": 1, "libelle": "Approbation des comptes", "texte": texte, "majorite": "art25",
        "nature": "autre", "exercice_id": None, "cle_id": None,
        "mandat_mois": None, "mandat_personnes": None}, headers=h)
    assert r.status_code == 200, r.text
    db.expire_all()
    data = _pdf_non_vide(generer_pv_pdf(copro_a, db.get(AG, ag["id"]), db))
    extrait = " ".join(_texte_pdf(data).split())
    assert "Un texte en gras pour le PV." in extrait
    assert "Premier point" in extrait and "Deuxième point" in extrait
    assert "Étape un" in extrait and "Étape deux" in extrait
    for balise in ("<strong>", "<li>", "<ul>", "<h3>", "<p>"):
        assert balise not in extrait, f"balise brute dans le PDF : {balise}"


def test_tableau_conserve_sans_attributs():
    html = ('<table style="width:100%" class="x" border="1"><colgroup><col width="80"></colgroup>'
            '<thead><tr><th style="background:red" class="c" colwidth="80">'
            'Désignation</th></tr></thead><tbody><tr style="font-weight:bold">'
            '<td style="color:red" data-x="1"><p>Un <strong>texte</strong></p></td>'
            '</tr></tbody></table>')
    propre = nettoyer_texte_riche(html)
    assert propre == ('<table><thead><tr><th>Désignation</th></tr></thead>'
                      '<tbody><tr><td><p>Un <strong>texte</strong></p></td></tr></tbody></table>')
    for attribut in ("style", "class", "colspan", "rowspan", "colwidth", "border", "data-x",
                     "background", "width"):
        assert attribut not in propre, f"attribut conservé : {attribut}"


def test_tableau_structure_reconstruite():
    assert nettoyer_texte_riche("<table><tr><td>A</td><td>B</td></tr></table>") == (
        "<table><tbody><tr><td>A</td><td>B</td></tr></tbody></table>")
    assert nettoyer_texte_riche("<table><td>A</td><td>B</td></table>") == (
        "<table><tbody><tr><td>A</td><td>B</td></tr></tbody></table>")


def test_tableau_imbrique_aplati_en_texte():
    html = ('<table><tbody><tr><td>Avant<table><tbody><tr><td>X</td><td>Y</td></tr>'
            '</tbody></table>Après</td></tr></tbody></table>')
    propre = nettoyer_texte_riche(html)
    assert propre == "<table><tbody><tr><td>Avant X Y Après</td></tr></tbody></table>"
    assert propre.count("<table") == 1


def test_liste_et_titre_dans_cellule_aplatis_en_texte():
    html = ('<table><tbody><tr><td><ul><li>Un</li><li>Deux</li></ul>'
            '<h3>Titre</h3></td></tr></tbody></table>')
    assert nettoyer_texte_riche(html) == '<table><tbody><tr><td>Un Deux Titre</td></tr></tbody></table>'


def test_tr_orphelin_retire_et_texte_conserve():
    propre = nettoyer_texte_riche("<p>Avant</p><tr><td>Cellule</td></tr><p>Après</p>")
    assert propre == "<p>Avant</p>Cellule<p>Après</p>"
    assert "<tr" not in propre and "<td" not in propre
    propre = nettoyer_texte_riche("<thead><tr><td>X</td></tr></thead><td>Seul</td><p>Y</p>")
    assert propre == "XSeul<p>Y</p>"


def test_tableau_limite_directe():
    valide = ("<table><tbody>" + "".join(
        "<tr>" + "".join(f"<td>{j}</td>" for j in range(12)) + "</tr>" for _ in range(50))
        + "</tbody></table>")
    propre = nettoyer_texte_riche(valide)
    assert propre.count("<tr>") == 50
    trop_lignes = valide.replace("<tbody>", "<tbody><tr><td>x</td></tr>", 1)
    with pytest.raises(TableauTropGrand, match="51 lignes"):
        nettoyer_texte_riche(trop_lignes)
    trop_colonnes = ("<table><tbody><tr>" + "".join(f"<td>{j}</td>" for j in range(13))
                     + "</tr></tbody></table>")
    with pytest.raises(TableauTropGrand, match="13 colonnes"):
        nettoyer_texte_riche(trop_colonnes)


def test_api_refuse_tableau_trop_grand_en_422(client, token_a, db, copro_a):
    h = auth(token_a)
    ag = client.post("/api/ag", json={"date": "2026-06-15", "type_ag": "annuelle"}, headers=h).json()
    corps = {"numero": 1, "libelle": "Travaux", "majorite": "art24", "nature": "autre",
             "exercice_id": None, "cle_id": None, "mandat_mois": None, "mandat_personnes": None}
    trop_lignes = ("<table><tbody>" + "".join(
        "<tr>" + "".join(f"<td>{j}</td>" for j in range(12)) + "</tr>" for _ in range(51))
        + "</tbody></table>")
    r = client.post(f"/api/ag/{ag['id']}/resolutions", json={**corps, "texte": trop_lignes}, headers=h)
    assert r.status_code == 422, r.text
    assert "50 lignes" in r.json()["detail"] and "12 colonnes" in r.json()["detail"]
    trop_colonnes = ("<table><tbody><tr>" + "".join(f"<td>{j}</td>" for j in range(13))
                     + "</tr></tbody></table>")
    r = client.post(f"/api/ag/{ag['id']}/resolutions", json={**corps, "texte": trop_colonnes}, headers=h)
    assert r.status_code == 422, r.text
    assert "13 colonnes" in r.json()["detail"]
    valide = ("<table><tbody>" + "".join(
        "<tr>" + "".join(f"<td>{j}</td>" for j in range(12)) + "</tr>" for _ in range(50))
        + "</tbody></table>")
    r = client.post(f"/api/ag/{ag['id']}/resolutions", json={**corps, "texte": valide}, headers=h)
    assert r.status_code in (200, 201), r.text
    assert r.json()["texte"].count("<tr>") == 50


def test_pv_pdf_tableau_sur_deux_pages(client, token_a, db, copro_a):
    _p, _lot, _ex, _appel, ag, res = _setup(client, token_a, db, copro_a)
    h = auth(token_a)
    lignes = "".join(f"<tr><td>Poste {i:02d}</td><td>{i * 100} €</td></tr>" for i in range(1, 46))
    texte = ('<table><thead><tr><th>Poste de charge</th><th>Montant</th></tr></thead>'
             f'<tbody>{lignes}</tbody></table>')
    r = client.put(f"/api/resolutions/{res['id']}", json={
        "numero": 1, "libelle": "Approbation des comptes", "texte": texte, "majorite": "art25",
        "nature": "autre", "exercice_id": None, "cle_id": None,
        "mandat_mois": None, "mandat_personnes": None}, headers=h)
    assert r.status_code == 200, r.text
    db.expire_all()
    data = _pdf_non_vide(generer_pv_pdf(copro_a, db.get(AG, ag["id"]), db))
    lecteur = PdfReader(BytesIO(data))
    assert len(lecteur.pages) >= 2
    pages = [" ".join((page.extract_text() or "").split()) for page in lecteur.pages]
    avec_entete = [i for i, texte_page in enumerate(pages) if "Poste de charge Montant" in texte_page]
    assert len(avec_entete) >= 2, "l'en-tête du tableau est répété sur la page suivante"
    assert any("Poste 45" in texte_page for texte_page in pages)
    joint = " ".join(pages)
    for balise in ("<table", "<td", "<th", "colspan"):
        assert balise not in joint


def _cellules_par_ligne(propre: str):
    """Cellules (td/th) de chaque ligne d'un tableau nettoyé, dans l'ordre."""
    return [re.findall(r"<t[dh]>(.*?)</t[dh]>", ligne)
            for ligne in re.findall(r"<tr>(.*?)</tr>", propre)]


def test_tableau_excel_colspan_defusionne():
    """Tableau collé depuis Excel : le colspan est défusionné sans décaler les valeurs."""
    html = ('<table><tbody>'
            '<tr><td colspan="2">Poste de travaux</td><td>Montant</td></tr>'
            '<tr><td>Ravalement facade</td><td>12 000 €</td><td>2027</td></tr>'
            "<tr><td>Peinture cage d'escalier</td><td>3 500 €</td><td>2027</td></tr>"
            '<tr><td>TOTAL</td><td colspan="2"><strong>15 500 €</strong></td></tr>'
            '</tbody></table>')
    propre = nettoyer_texte_riche(html)
    assert "colspan" not in propre and "rowspan" not in propre
    lignes = _cellules_par_ligne(propre)
    assert [len(ligne) for ligne in lignes] == [3, 3, 3, 3]
    assert lignes == [
        ["Poste de travaux", "", "Montant"],
        ["Ravalement facade", "12 000 €", "2027"],
        ["Peinture cage d'escalier", "3 500 €", "2027"],
        ["TOTAL", "<strong>15 500 €</strong>", ""],
    ]


def test_tableau_rowspan_defusionne():
    html = ('<table><tbody>'
            '<tr><td rowspan="2">Poste</td><td>A</td><td>1</td></tr>'
            '<tr><td>B</td><td>2</td></tr>'
            '<tr><td>C</td><td>3</td><td>4</td></tr>'
            '</tbody></table>')
    assert _cellules_par_ligne(nettoyer_texte_riche(html)) == [
        ["Poste", "A", "1"],
        ["", "B", "2"],
        ["C", "3", "4"],
    ]
    # Un rowspan qui dépasse la dernière ligne crée la ligne manquante.
    assert _cellules_par_ligne(nettoyer_texte_riche(
        '<table><tbody><tr><td rowspan="2">Seul</td><td>X</td></tr></tbody></table>')) == [
        ["Seul", "X"], ["", ""]]


def test_tableau_colspan_valeur_invalide_compte_pour_un():
    html = ('<table><tbody>'
            '<tr><td colspan="abc">A</td><td>B</td></tr>'
            '<tr><td colspan="99">C</td><td>D</td><td>E</td></tr>'
            '</tbody></table>')
    propre = nettoyer_texte_riche(html)
    assert "colspan" not in propre
    assert _cellules_par_ligne(propre) == [["A", "B", ""], ["C", "D", "E"]]


def _tableau(lignes: int, colonnes: int) -> str:
    return ("<table><tbody>" + "".join(
        "<tr>" + "".join(f"<td>{j}</td>" for j in range(colonnes)) + "</tr>" for _ in range(lignes))
        + "</tbody></table>")


def test_tableau_adversarial_refuse_en_moins_d_une_seconde():
    """Une ligne de 5 000 cellules colspan=12 puis 5 000 lignes : refus immédiat, sans explosion."""
    html = ("<table><tbody><tr>" + "".join('<td colspan="12">x</td>' for _ in range(5000))
            + "</tr>" + "".join("<tr><td>y</td></tr>" for _ in range(5000)) + "</tbody></table>")
    debut = time.perf_counter()
    with pytest.raises(TableauTropGrand):
        nettoyer_texte_riche(html)
    duree = time.perf_counter() - debut
    # Pic memoire mesure a part : tracemalloc ralentit le parseur et fausserait le chronometre.
    tracemalloc.start()
    with pytest.raises(TableauTropGrand):
        nettoyer_texte_riche(html)
    _courant, pic = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"adversarial: duree={duree:.4f}s pic={pic / 1024 / 1024:.2f} Mo")
    # Borne large (5 s) : sous la charge de la suite complète, ce test dépassait 1 s sans aucune
    # régression. Le vrai garde-fou est la mémoire, déterministe et indépendante de la charge :
    # une grille lignes × colonnes construite avant contrôle exploserait à ~1 Go (18,7 s mesurés).
    assert duree < 5.0, f"{duree:.3f} s pour un tableau adversarial"
    assert pic < 20 * 1024 * 1024, f"pic memoire {pic / 1024 / 1024:.1f} Mo"


def test_51_lignes_ou_13_colonnes_refusees():
    with pytest.raises(TableauTropGrand, match="51 lignes"):
        nettoyer_texte_riche(_tableau(51, 12))
    with pytest.raises(TableauTropGrand, match="13 colonnes"):
        nettoyer_texte_riche(_tableau(1, 13))


def test_rowspan_qui_cree_la_51e_ligne_refuse():
    html = ("<table><tbody>" + "".join("<tr><td>x</td></tr>" for _ in range(49))
            + '<tr><td rowspan="2">y</td></tr></tbody></table>')
    with pytest.raises(TableauTropGrand, match="51 lignes"):
        nettoyer_texte_riche(html)


def test_tableau_50x12_accepte():
    propre = nettoyer_texte_riche(_tableau(50, 12))
    assert propre.count("<tr>") == 50
    assert propre.count("<td>") == 600


def test_plus_de_20_tableaux_refuse():
    table = "<table><tbody><tr><td>A</td></tr></tbody></table>"
    assert nettoyer_texte_riche("<p>x</p>" + table * 20).count("<table") == 20
    with pytest.raises(TableauTropGrand, match="20 tableaux"):
        nettoyer_texte_riche("<p>x</p>" + table * 21)


def test_nettoyer_texte_riche_lisible_retire_les_tableaux():
    trop = ("<p>Avant</p>" + _tableau(51, 12) + "<p>Apres</p>")
    relu = nettoyer_texte_riche_lisible(trop)
    assert relu == "<p>Avant</p><p>Apres</p>", relu
    assert vers_flowables(trop)  # le PV ne leve pas
    assert nettoyer_texte_riche_lisible("<p>Normal</p>") == "<p>Normal</p>"


def test_api_refuse_texte_trop_long_en_422(client, token_a, db, copro_a):
    h = auth(token_a)
    ag = client.post("/api/ag", json={"date": "2026-06-15", "type_ag": "annuelle"}, headers=h).json()
    corps = {"numero": 1, "libelle": "Travaux", "majorite": "art24", "nature": "autre",
             "exercice_id": None, "cle_id": None, "mandat_mois": None, "mandat_personnes": None}
    r = client.post(f"/api/ag/{ag['id']}/resolutions",
                    json={**corps, "texte": "<p>" + "a" * 100_000 + "</p>"}, headers=h)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    message = detail if isinstance(detail, str) else " ".join(str(x.get("msg", "")) for x in detail)
    assert "trop long" in message and "100 000" in message, r.text
    r = client.post(f"/api/ag/{ag['id']}/resolutions",
                    json={**corps, "texte": "<p>" + "a" * 99_990 + "</p>"}, headers=h)
    assert r.status_code in (200, 201), r.text


def test_lecture_texte_trop_grand_en_base_sans_erreur_500(client, token_a, db, copro_a):
    h = auth(token_a)
    ag = client.post("/api/ag", json={"date": "2026-06-15", "type_ag": "annuelle"}, headers=h).json()
    r = client.post(f"/api/ag/{ag['id']}/resolutions",
                    json={"numero": 1, "libelle": "Travaux", "texte": "<p>Ok</p>", "majorite": "art24"},
                    headers=h)
    assert r.status_code in (200, 201), r.text
    db.expire_all()
    res = db.get(Resolution, r.json()["id"])
    res.texte = "<p>Avant</p>" + _tableau(51, 12) + "<p>Apres</p>"
    db.commit()
    rep = client.get("/api/ag", headers=h)
    assert rep.status_code == 200, rep.text
    relue = next(x for a in rep.json() if a["id"] == ag["id"] for x in a["resolutions"] if x["id"] == res.id)
    assert "<table" not in relue["texte"]
    assert "Avant" in relue["texte"] and "Apres" in relue["texte"]


def test_pv_pdf_texte_trop_grand_ne_casse_pas(client, token_a, db, copro_a):
    _p, _lot, _ex, _appel, ag, res = _setup(client, token_a, db, copro_a)
    db.expire_all()
    obj = db.get(Resolution, res["id"])
    obj.texte = _tableau(51, 12)
    db.commit()
    data = _pdf_non_vide(generer_pv_pdf(copro_a, db.get(AG, ag["id"]), db))
    assert data.startswith(b"%PDF")

def test_colspan_5000_chiffres_sans_exception_cellule_non_fusionnee():
    html = '<table><tr><td colspan="' + "9" * 5000 + '">x</td></tr></table>'
    propre = nettoyer_texte_riche(html)
    assert propre.count("<td") == 1, propre[:200]
    assert "colspan" not in propre


def test_colspan_zeros_en_tete():
    def cellules(span):
        html = '<table><tr><td colspan="' + span + '">x</td></tr></table>'
        return nettoyer_texte_riche(html).count("<td")
    assert cellules("007") == 7
    assert cellules("0007") == 1


def test_api_resolution_colspan_5000_chiffres_jamais_500(client, token_a, db, copro_a):
    h = auth(token_a)
    ag = client.post("/api/ag", json={"date": "2026-06-15", "type_ag": "annuelle"}, headers=h).json()
    texte = '<table><tr><td colspan="' + "9" * 5000 + '">x</td></tr></table>'
    r = client.post(f"/api/ag/{ag['id']}/resolutions",
                    json={"numero": 1, "libelle": "Travaux", "texte": texte, "majorite": "art24"},
                    headers=h)
    assert r.status_code in (200, 201, 422), r.text

