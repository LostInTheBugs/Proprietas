"""Texte détaillé d'une résolution : nettoyage HTML à liste blanche et rendu PDF.

Le stockage est un sous-ensemble HTML limité (p, br, strong, em, u, ul, ol, li, h3), sans attribut.
Un texte historique en clair est converti à la volée (ligne vide = paragraphe, retour à la ligne
simple = <br/>). Le PV reportlab rend les listes avec des puces et les numéros.
"""
from app.models.ag import AG, Resolution
from app.services.pv_pdf import generer_pv_pdf
from app.services.texte_riche import nettoyer_texte_riche, vers_flowables
from tests.conftest import auth
from tests.test_pdf import _pdf_non_vide, _setup, _texte_pdf


def test_balises_autorisees_conservees():
    html = ("<h3>Objet</h3><p>Un <strong>texte</strong> <em>italique</em> <u>souligné</u>.</p>"
            "<ul><li>Puces</li></ul><ol><li>Un</li><li>Deux</li></ol><p>Ligne<br/>suivante</p>")
    assert nettoyer_texte_riche(html) == html


def test_balises_interdites_et_attributs_retires():
    sale = ('<div class="x"><p style="color:red" onclick="evil()">Bonjour <span>monde</span> '
            '<a href="http://exemple.fr" target="_blank">lien</a></p>'
            '<table><tr><td>cellule</td></tr></table><img src="x" onerror="alert(1)"></div>')
    propre = nettoyer_texte_riche(sale)
    assert propre == "<p>Bonjour monde lien</p>cellule"
    for interdit in ("div", "span", "table", "td", "img", "href", "style", "onclick", "onerror", "class", "src"):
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
