"""Texte détaillé d'une résolution : sous-ensemble HTML minimal, nettoyé, et rendu PDF.

Le texte est saisi dans un éditeur visuel (gras, italique, souligné, listes à puces et
numérotées, titre de niveau 3, retour à la ligne, tableaux simples) et stocké en HTML limité à :
``p``, ``br``, ``strong``, ``em``, ``u``, ``ul``, ``ol``, ``li``, ``h3``, ``table``, ``thead``,
``tbody``, ``tr``, ``th``, ``td`` — sans aucun attribut.

Tout le reste est retiré à l'écriture (balises inconnues, attributs, scripts, styles) par
``nettoyer_texte_riche``. Un texte historique en clair (sans balise) est converti à la volée :
ligne vide = nouveau paragraphe, retour à la ligne simple = ``<br/>``. Aucune migration de
données n'est donc nécessaire.

Règles des tableaux :
- aucun attribut n'est conservé (colspan, rowspan, style, class, colwidth… sont retirés) ;
- les fusions sont défusionnées et non supprimées : une cellule ``colspan=n`` devient la cellule
  d'origine suivie de ``n-1`` cellules vides du même type (``th``/``td``), une cellule
  ``rowspan=n`` insère une cellule vide à la même position dans les ``n-1`` lignes suivantes ;
  seules les valeurs entières de 1 à 12 comptent (toute autre valeur vaut 1) ; chaque ligne est
  ensuite complétée de cellules vides jusqu'au nombre maximal de colonnes (tableau rectangulaire) ;
- une cellule ne contient que du texte en ligne et des ``p``, ``br``, ``strong``, ``em``, ``u`` :
  un tableau imbriqué, une liste ou un titre dans une cellule sont aplatis en texte ;
- la structure est reconstruite quand c'est possible (``tbody`` ajouté, ``tr`` implicite pour des
  cellules isolées) ; une balise de tableau orpheline (``tr`` hors tableau, ``td``/``th`` hors
  ligne, ``thead``/``tbody`` hors tableau) est retirée et son texte est conservé ;
- 50 lignes × 12 colonnes au maximum et 20 tableaux au plus par texte : les dimensions sont
  contrôlées PENDANT la reconstruction (lignes rencontrées ou créées par un rowspan, position de
  colonne), avant toute allocation de la grille — un tableau démesuré est refusé sans explosion
  mémoire ; ``TableauTropGrand`` est levée (l'API répond 422) ;
- à la LECTURE (écran, vote en ligne, PV), ``nettoyer_texte_riche_lisible`` ne lève jamais : un
  texte déjà stocké hors limites est rendu sans ses tableaux, le reste est conservé.

``vers_flowables`` convertit le HTML nettoyé en paragraphes reportlab (gras, italique, souligné,
puces et numéros, tableaux) pour les PDF (PV notamment).
"""
from __future__ import annotations

import re
from copy import copy
from html import escape
from html.parser import HTMLParser

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

from app.services.pdf_base import page_margins, style

BALISES_AUTORISEES = ("p", "br", "strong", "em", "u", "ul", "ol", "li", "h3",
                      "table", "thead", "tbody", "tr", "th", "td")
BALISES_CELLULE = ("p", "br", "strong", "em", "u")
# Balises dont le contenu entier est jeté (pas seulement la balise).
_CONTENU_RETIRE = ("script", "style", "iframe", "object", "embed", "template", "svg", "math",
                   "noscript", "title", "head", "form", "select", "textarea", "button")
# Éléments structurants interdits dans une cellule : leur sous-arbre est aplati en texte.
_APLATIR_CELLULE = ("table", "thead", "tbody", "tr", "td", "th", "ul", "ol", "li", "h3")
MAX_LIGNES = 50
MAX_COLONNES = 12
MAX_TABLEAUX = 20


class TableauTropGrand(ValueError):
    """Tableau au-delà de la limite 50 lignes × 12 colonnes."""


class _Noeud:
    __slots__ = ("balise", "enfants", "colspan", "rowspan")

    def __init__(self, balise: str) -> None:
        self.balise = balise
        self.enfants: list = []
        self.colspan = 1
        self.rowspan = 1


class _Extracteur(HTMLParser):
    """Réécrit le HTML en arbre limité aux balises autorisées, sans attribut."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.racine = _Noeud("racine")
        self.pile = [self.racine]
        self.retirees: list[str] = []   # balises dont le contenu est en cours d'abandon
        self.ignores: list[list] = []   # [balise, profondeur] : sous-arbre aplati en texte
        self.balise_vue = False

    # ----- helpers -----

    def _append(self, noeud: _Noeud) -> None:
        self.pile[-1].enfants.append(noeud)
        self.pile.append(noeud)

    def _texte(self, morceau: str) -> None:
        self.pile[-1].enfants.append(morceau)

    def _espace(self) -> None:
        """Sépare deux morceaux d'un contenu aplati (sinon les cellules se collent)."""
        enfants = self.pile[-1].enfants
        if not enfants:
            return
        dernier = enfants[-1]
        if isinstance(dernier, str):
            if dernier and not dernier.endswith(" "):
                enfants.append(" ")
        else:
            enfants.append(" ")

    def _dans_cellule(self) -> bool:
        return any(n.balise in ("td", "th") for n in self.pile)

    def _dans_table(self) -> bool:
        return any(n.balise == "table" for n in self.pile)

    def _index_table(self) -> int | None:
        for i in range(len(self.pile) - 1, 0, -1):
            if self.pile[i].balise == "table":
                return i
        return None

    def _section(self) -> None:
        """Garantit qu'un tableau ouvert a une section (tbody) courante."""
        if self.pile[-1].balise == "table":
            self._append(_Noeud("tbody"))

    def _ligne_pour_cellule(self) -> None:
        """Garantit une ligne (tr) ouverte dans le tableau courant."""
        while len(self.pile) > 1 and self.pile[-1].balise not in ("table", "thead", "tbody", "tr"):
            self.pile.pop()
        if self.pile[-1].balise == "table":
            self._section()
        if self.pile[-1].balise in ("thead", "tbody"):
            self._append(_Noeud("tr"))

    # ----- événements HTMLParser -----

    def handle_starttag(self, tag, attrs):
        self.balise_vue = True
        if tag in _CONTENU_RETIRE:
            self.retirees.append(tag)
            return
        if self.retirees:
            return

        # Sous-arbre en cours d'aplatissement dans une cellule.
        if self.ignores:
            if tag == self.ignores[-1][0]:
                self.ignores[-1][1] += 1
            if tag in ("td", "th", "tr", "li", "h3", "p"):
                self._espace()
            return

        if tag == "table":
            if self._dans_cellule() or self._dans_table():
                # Tableau imbriqué : tout son contenu est aplati en texte dans la cellule.
                self._espace()
                self.ignores.append(["table", 1])
                return
            # Referme ce qui précède (un tableau est un bloc, jamais dans un p).
            while len(self.pile) > 1 and self.pile[-1].balise in ("p", "strong", "em", "u", "h3", "li", "ul", "ol"):
                self.pile.pop()
            self._append(_Noeud("table"))
            return

        if tag == "br":
            if self._dans_cellule() or not self._dans_table():
                self.pile[-1].enfants.append(_Noeud("br"))
            return

        if tag in ("td", "th"):
            if not self._dans_table():
                # Cellule orpheline : balise retirée, son texte est conservé.
                return
            idx = self._index_table()
            # Referme la cellule ouverte (et ses descendants) avant d'ouvrir la suivante.
            while len(self.pile) > idx + 1 and self.pile[-1].balise not in ("table", "thead", "tbody", "tr", "td", "th"):
                self.pile.pop()
            if self.pile[-1].balise in ("td", "th"):
                self.pile.pop()
            self._ligne_pour_cellule()
            cellule = _Noeud(tag)
            # colspan/rowspan sont lus AVANT de perdre les attributs : ils pilotent la défusion.
            attributs: dict[str, str | None] = {}
            for nom, valeur in attrs:
                attributs.setdefault(nom.lower(), valeur)
            cellule.colspan = _valeur_span(attributs.get("colspan"))
            cellule.rowspan = _valeur_span(attributs.get("rowspan"))
            self._append(cellule)
            return

        if self._dans_cellule():
            if tag in BALISES_CELLULE:
                if tag == "p":
                    # Un nouveau paragraphe referme le précédent dans la cellule.
                    while len(self.pile) > 1 and self.pile[-1].balise not in ("td", "th"):
                        self.pile.pop()
                self._append(_Noeud(tag))
            elif tag in ("thead", "tbody", "tr"):
                # Balise structurante isolée dans une cellule : aplatie en texte.
                self._espace()
                self.ignores.append([tag, 1])
            elif tag in _APLATIR_CELLULE:
                self._espace()
                self.ignores.append([tag, 1])
            # Balise inconnue (span, a, font…) : transparente, le texte est conservé.
            return

        if self._dans_table():
            # Hors cellule, dans un tableau : seules la structure de tableau est acceptée.
            if tag in ("thead", "tbody"):
                idx = self._index_table()
                if idx is not None:
                    del self.pile[idx + 1:]
                self._append(_Noeud(tag))
            elif tag == "tr":
                idx = self._index_table()
                if idx is not None:
                    while len(self.pile) > idx + 1 and self.pile[-1].balise not in ("thead", "tbody"):
                        self.pile.pop()
                    if self.pile[-1].balise == "table":
                        self._section()
                    self._append(_Noeud("tr"))
            return

        # Hors tableau.
        if tag in ("thead", "tbody", "tr", "td", "th"):
            # Balise de tableau orpheline : retirée, son texte est conservé.
            return
        if tag in BALISES_AUTORISEES:
            self._append(_Noeud(tag))

    def handle_startendtag(self, tag, attrs):
        self.balise_vue = True
        if self.retirees or tag in _CONTENU_RETIRE or self.ignores:
            return
        if tag == "br":
            if self._dans_cellule() or not self._dans_table():
                self.pile[-1].enfants.append(_Noeud("br"))

    def handle_endtag(self, tag):
        self.balise_vue = True
        if tag in _CONTENU_RETIRE:
            if tag in self.retirees:
                while self.retirees:
                    if self.retirees.pop() == tag:
                        break
            return
        if self.retirees:
            return

        if self.ignores:
            if tag == self.ignores[-1][0]:
                self.ignores[-1][1] -= 1
                if self.ignores[-1][1] == 0:
                    self.ignores.pop()
                    self._espace()
            elif tag in ("td", "th", "tr", "li", "h3", "p"):
                self._espace()
            return

        if tag == "br":
            return

        if tag in ("table", "thead", "tbody", "tr", "td", "th"):
            idx = self._index_table()
            if idx is None:
                return
            if tag == "table":
                del self.pile[idx:]
                return
            for i in range(len(self.pile) - 1, idx, -1):
                if self.pile[i].balise == tag:
                    del self.pile[i:]
                    return
            if tag in ("td", "th"):
                # Fermeture d'une cellule : referme la cellule ouverte la plus proche.
                for i in range(len(self.pile) - 1, idx, -1):
                    if self.pile[i].balise in ("td", "th"):
                        del self.pile[i:]
                        return
            return

        if tag not in BALISES_AUTORISEES:
            return
        for i in range(len(self.pile) - 1, 0, -1):
            if self.pile[i].balise == tag:
                # Ne referme pas une balise à travers une cellule ou un tableau.
                if any(self.pile[j].balise in ("table", "td", "th") for j in range(i + 1, len(self.pile))):
                    return
                del self.pile[i:]
                return

    def handle_data(self, data):
        if self.retirees:
            return
        if self.ignores:
            texte = re.sub(r"\s+", " ", escape(data, quote=False))
            if texte.strip():
                self._texte(texte)
            elif texte == " " and "\n" not in data and "\t" not in data:
                self._espace()
            return
        if self._dans_table() and not self._dans_cellule():
            return
        texte = re.sub(r"\s+", " ", escape(data, quote=False))
        if not texte.strip():
            # Espace entre deux morceaux en ligne (« <b>gras</b> <a>lien</a> ») : conservé ;
            # simple retour à la ligne entre deux blocs (sortie de l'éditeur) : ignoré.
            if texte == " " and "\n" not in data and "\t" not in data:
                self._texte(" ")
            return
        self._texte(texte)


def _depuis_texte_brut(texte: str) -> str:
    """Texte en clair : ligne vide = paragraphe, retour à la ligne simple = <br/>."""
    lignes = texte.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocs: list[list[str]] = []
    courant: list[str] = []
    for ligne in lignes:
        if ligne.strip():
            courant.append(ligne.strip())
        elif courant:
            blocs.append(courant)
            courant = []
    if courant:
        blocs.append(courant)
    return "".join(
        "<p>" + "<br/>".join(escape(ligne, quote=False) for ligne in bloc) + "</p>" for bloc in blocs
    )


def _enfants_serialises(noeud: _Noeud) -> str:
    morceaux = []
    for enfant in noeud.enfants:
        if isinstance(enfant, str):
            morceaux.append(enfant)
        elif enfant.balise == "br":
            morceaux.append("<br/>")
        else:
            interieur = _enfants_serialises(enfant)
            if enfant.balise == "table" and "<tr" not in interieur:
                continue
            if enfant.balise in ("td", "th"):
                interieur = interieur.strip()
            morceaux.append(f"<{enfant.balise}>{interieur}</{enfant.balise}>")
    return "".join(morceaux)


def _lignes_tableau(noeud: _Noeud) -> list[list[_Noeud]]:
    """Lignes (listes de cellules td/th) d'un tableau, sections thead/tbody comprises."""
    lignes: list[list[_Noeud]] = []
    for enfant in noeud.enfants:
        if isinstance(enfant, str):
            continue
        if enfant.balise in ("thead", "tbody"):
            for tr in enfant.enfants:
                if isinstance(tr, str) or tr.balise != "tr":
                    continue
                cellules = [c for c in tr.enfants if not isinstance(c, str) and c.balise in ("td", "th")]
                lignes.append(cellules)
        elif enfant.balise == "tr":
            cellules = [c for c in enfant.enfants if not isinstance(c, str) and c.balise in ("td", "th")]
            lignes.append(cellules)
    return lignes


def _valeur_span(valeur: str | None) -> int:
    """colspan/rowspan : seul un entier de 1 à 12 compte, toute autre valeur vaut 1.

    La longueur est bornée AVANT int() : sous Python 3.11, int("9" * 5000) lève
    ValueError (« Exceeds the limit (4300 digits) for integer string conversion »).
    Trois chiffres au plus : « 007 » vaut 7, « 0007 » vaut 1 (4 chiffres, refusé
    comme toute valeur plus longue, vide, signée ou avec un espace interne).
    """
    if valeur is None:
        return 1
    valeur = valeur.strip()
    if not re.fullmatch(r"[0-9]{1,3}", valeur):
        return 1
    nombre = int(valeur)
    return nombre if 1 <= nombre <= MAX_COLONNES else 1


def _defusionner_tableau(table: _Noeud, stats: dict | None = None) -> None:
    """Défusionne colspan/rowspan sur la grille, puis complète le tableau en rectangle.

    Chaque cellule fusionnée garde son contenu dans la cellule d'origine ; les autres cases de
    la fusion deviennent des cellules vides du même type (th/td). Les positions sont calculées
    sur une grille : une cellule qui suit saute les cases déjà occupées par un rowspan.
    """
    lignes: list[tuple[_Noeud | None, _Noeud]] = []
    for enfant in table.enfants:
        if isinstance(enfant, str):
            continue
        if enfant.balise in ("thead", "tbody"):
            for ligne in enfant.enfants:
                if not isinstance(ligne, str) and ligne.balise == "tr":
                    _ajouter_ligne(lignes, enfant, ligne)
        elif enfant.balise == "tr":
            _ajouter_ligne(lignes, None, enfant)
    if not lignes:
        return

    grille: dict[tuple[int, int], _Noeud] = {}
    derniere_ligne = len(lignes) - 1
    derniere_colonne = -1
    for i, (_section, ligne) in enumerate(lignes):
        cellules = [c for c in ligne.enfants if not isinstance(c, str) and c.balise in ("td", "th")]
        colonne = 0
        for cellule in cellules:
            while (i, colonne) in grille:
                colonne += 1
            # Contrôle AVANT toute allocation : une position hors 12 colonnes ou une ligne créée
            # par un rowspan au-delà de 50 refuse le tableau sans construire la grille.
            if colonne + cellule.colspan > MAX_COLONNES:
                raise TableauTropGrand(_message_trop_grand(colonnes=colonne + cellule.colspan))
            if i + cellule.rowspan > MAX_LIGNES:
                raise TableauTropGrand(_message_trop_grand(lignes=i + cellule.rowspan))
            for dr in range(cellule.rowspan):
                for dc in range(cellule.colspan):
                    if stats is not None:
                        stats["cellules"] = stats.get("cellules", 0) + 1
                    if dr == 0 and dc == 0:
                        grille[(i, colonne)] = cellule
                    else:
                        grille[(i + dr, colonne + dc)] = _Noeud(cellule.balise)
                    derniere_ligne = max(derniere_ligne, i + dr)
                    derniere_colonne = max(derniere_colonne, colonne + dc)
            colonne += cellule.colspan
    if derniere_colonne < 0:
        return
    nb_colonnes = derniere_colonne + 1

    # Un rowspan qui déborde de la dernière ligne crée les lignes manquantes.
    section_fin = lignes[-1][0]
    while len(lignes) <= derniere_ligne:
        ligne = _Noeud("tr")
        if section_fin is not None:
            section_fin.enfants.append(ligne)
        else:
            table.enfants.append(ligne)
        lignes.append((section_fin, ligne))

    for i, (_section, ligne) in enumerate(lignes):
        presentes = [grille.get((i, colonne)) for colonne in range(nb_colonnes)]
        occupees = [c for c in presentes if c is not None]
        type_vide = "th" if occupees and all(c.balise == "th" for c in occupees) else "td"
        ligne.enfants = [c if c is not None else _Noeud(type_vide) for c in presentes]


def _message_trop_grand(lignes: int | None = None, colonnes: int | None = None) -> str:
    """Message 422, même formulation que le contrôle final quand les deux dimensions sont connues."""
    if lignes is not None and colonnes is not None:
        lignes_txt = f"{lignes} ligne{'s' if lignes > 1 else ''}"
        colonnes_txt = f"{colonnes} colonne{'s' if colonnes > 1 else ''}"
        return (f"Le tableau ({lignes_txt} × {colonnes_txt}) dépasse la taille "
                f"maximale autorisée de {MAX_LIGNES} lignes × {MAX_COLONNES} colonnes.")
    if lignes is not None:
        return (f"Le tableau ({lignes} lignes) dépasse la taille maximale autorisée de "
                f"{MAX_LIGNES} lignes × {MAX_COLONNES} colonnes.")
    return (f"Le tableau ({colonnes} colonnes) dépasse la taille maximale autorisée de "
            f"{MAX_LIGNES} lignes × {MAX_COLONNES} colonnes.")


def _message_trop_de_tableaux() -> str:
    return f"Le texte compte plus de {MAX_TABLEAUX} tableaux : {MAX_TABLEAUX} au maximum."


def _ajouter_ligne(lignes: list, section: _Noeud | None, ligne: _Noeud) -> None:
    """Recense une ligne en refusant la 51e AVANT de construire la grille."""
    if len(lignes) >= MAX_LIGNES:
        raise TableauTropGrand(_message_trop_grand(lignes=MAX_LIGNES + 1))
    lignes.append((section, ligne))


def _defusionner_tableaux(noeud: _Noeud, compteur: list[int] | None = None,
                          stats: dict | None = None) -> None:
    if compteur is None:
        compteur = [0]
    for enfant in noeud.enfants:
        if isinstance(enfant, str):
            continue
        if enfant.balise == "table":
            compteur[0] += 1
            if compteur[0] > MAX_TABLEAUX:
                raise TableauTropGrand(_message_trop_de_tableaux())
            _defusionner_tableau(enfant, stats)
        _defusionner_tableaux(enfant, compteur, stats)


def _verifier_taille(noeud: _Noeud, compteur: list[int] | None = None) -> None:
    """Filet de sécurité après reconstruction : dimensions finales et nombre de tableaux."""
    if compteur is None:
        compteur = [0]
    for enfant in noeud.enfants:
        if isinstance(enfant, str):
            continue
        if enfant.balise == "table":
            compteur[0] += 1
            if compteur[0] > MAX_TABLEAUX:
                raise TableauTropGrand(_message_trop_de_tableaux())
            lignes = _lignes_tableau(enfant)
            colonnes = max((len(l) for l in lignes), default=0)
            if len(lignes) > MAX_LIGNES or colonnes > MAX_COLONNES:
                raise TableauTropGrand(_message_trop_grand(lignes=len(lignes), colonnes=colonnes))
        _verifier_taille(enfant, compteur)


def nettoyer_texte_riche(texte: str | None, stats: dict | None = None) -> str:
    """HTML limité aux balises autorisées ; texte en clair converti en paragraphes.

    `stats` (facultatif) reçoit le nombre de cellules allouées dans les grilles : borne
    déterministe pour prouver qu'un tableau démesuré est refusé avant toute construction.
    """
    if not texte or not texte.strip():
        return ""
    extracteur = _Extracteur()
    extracteur.feed(texte)
    extracteur.close()
    if not extracteur.balise_vue:
        return _depuis_texte_brut(texte)
    _defusionner_tableaux(extracteur.racine, stats=stats)
    _verifier_taille(extracteur.racine)
    sortie = _enfants_serialises(extracteur.racine).strip()
    # Un éditeur vide produit <p></p> : paragraphe sans contenu à retirer.
    return re.sub(r"<p></p>", "", sortie)


def _sans_tableaux(noeud: _Noeud) -> None:
    """Retire les tableaux (contenu compris) d'un arbre : repli d'affichage."""
    noeud.enfants = [e for e in noeud.enfants if isinstance(e, str) or e.balise != "table"]
    for enfant in noeud.enfants:
        if not isinstance(enfant, str):
            _sans_tableaux(enfant)


def nettoyer_texte_riche_lisible(texte: str | None) -> str:
    """Nettoyage à la LECTURE (écran, vote en ligne, PV) : ne lève jamais sur la taille.

    Un texte déjà stocké qui dépasse les limites (tableau de plus de 50 × 12, plus de 20
    tableaux) ne doit pas faire tomber la page qui l'affiche : ses tableaux sont retirés et le
    reste du texte est nettoyé et échappé comme d'habitude. Le texte en base n'est pas modifié.
    """
    try:
        return nettoyer_texte_riche(texte)
    except TableauTropGrand:
        if not texte or not texte.strip():
            return ""
        extracteur = _Extracteur()
        extracteur.feed(texte)
        extracteur.close()
        if not extracteur.balise_vue:
            return _depuis_texte_brut(texte)
        _sans_tableaux(extracteur.racine)
        sortie = _enfants_serialises(extracteur.racine).strip()
        return re.sub(r"<p></p>", "", sortie)


# ---------- Rendu PDF (reportlab) ----------

class _Constructeur(HTMLParser):
    """Construit l'arbre du HTML NETTOYÉ (donc bien formé) pour le rendu PDF."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.racine = _Noeud("racine")
        self.pile = [self.racine]

    def handle_starttag(self, tag, attrs):
        noeud = _Noeud(tag)
        self.pile[-1].enfants.append(noeud)
        if tag != "br":
            self.pile.append(noeud)

    def handle_startendtag(self, tag, attrs):
        self.pile[-1].enfants.append(_Noeud(tag))

    def handle_endtag(self, tag):
        for i in range(len(self.pile) - 1, 0, -1):
            if self.pile[i].balise == tag:
                del self.pile[i:]
                break

    def handle_data(self, data):
        self.pile[-1].enfants.append(escape(data, quote=False))


_INLINE = {"strong": "b", "em": "i", "u": "u"}


def _en_ligne(enfants: list) -> str:
    """Balises reportlab : <b>, <i>, <u>, <br/>."""
    morceaux = []
    for enfant in enfants:
        if isinstance(enfant, str):
            morceaux.append(enfant)
        elif enfant.balise == "br":
            morceaux.append("<br/>")
        elif enfant.balise in _INLINE:
            balise = _INLINE[enfant.balise]
            morceaux.append(f"<{balise}>{_en_ligne(enfant.enfants)}</{balise}>")
        elif enfant.balise in ("ul", "ol"):
            continue  # traité par les blocs, pas en ligne
        else:
            morceaux.append(_en_ligne(enfant.enfants))
    return "".join(morceaux)


def _style_puce(base, profondeur: int):
    s = copy(base)
    s.leftIndent = 14 + 14 * profondeur
    s.bulletIndent = 2 + 14 * profondeur
    s.spaceAfter = 1
    return s


def _liste(noeud: _Noeud, base, profondeur: int) -> list:
    flux = []
    items = [e for e in noeud.enfants if not isinstance(e, str) and e.balise == "li"]
    for rang, item in enumerate(items, 1):
        puce = "•" if noeud.balise == "ul" else f"{rang}."
        en_ligne: list = []
        listes: list[_Noeud] = []
        for enfant in item.enfants:
            if isinstance(enfant, str):
                en_ligne.append(enfant)
            elif enfant.balise == "p":
                if en_ligne:
                    en_ligne.append(" ")
                en_ligne.extend(enfant.enfants)
            elif enfant.balise in ("ul", "ol"):
                listes.append(enfant)
            else:
                en_ligne.append(enfant)
        texte = _en_ligne(en_ligne).strip()
        flux.append(Paragraph(texte or "&nbsp;", _style_puce(base, profondeur), bulletText=puce))
        for sous in listes:
            flux.extend(_liste(sous, base, profondeur + 1))
    return flux


def _contenu_cellule(cellule: _Noeud) -> str:
    """Contenu d'une cellule en balises inline reportlab (p séparés par <br/>)."""
    morceaux = []
    for enfant in cellule.enfants:
        if isinstance(enfant, str):
            morceaux.append(enfant)
        elif enfant.balise == "p":
            morceaux.append(_en_ligne(enfant.enfants))
        elif enfant.balise == "br":
            morceaux.append("<br/>")
        else:
            morceaux.append(_en_ligne([enfant]))
    return "<br/>".join(m for m in morceaux if m.strip()).strip()


def _table_flowables(noeud: _Noeud, base) -> list:
    """Tableau reportlab : bordures fines, en-tête gras sur fond gris clair, découpage répété."""
    lignes = _lignes_tableau(noeud)
    if not lignes:
        return []
    lignes = [l for l in lignes if l]
    if not lignes:
        return []

    # Lignes d'en-tête : section thead si présente, sinon lignes de tête uniquement faites de th.
    entetes = 0
    thead = next((e for e in noeud.enfants if not isinstance(e, str) and e.balise == "thead"), None)
    if thead is not None:
        entetes = sum(1 for tr in thead.enfants
                      if not isinstance(tr, str) and tr.balise == "tr"
                      and any(not isinstance(c, str) and c.balise in ("td", "th") for c in tr.enfants))
    else:
        for ligne in lignes:
            if ligne and all(c.balise == "th" for c in ligne):
                entetes += 1
            else:
                break

    nb_colonnes = max(len(l) for l in lignes)
    marges = page_margins()
    dispo = A4[0] - marges["leftMargin"] - marges["rightMargin"]
    largeur = dispo / nb_colonnes

    style_cellule = copy(base)
    style_cellule.spaceBefore = 0
    style_cellule.spaceAfter = 0
    style_entete = copy(style_cellule)
    style_entete.fontName = "DejaVu-Bold"

    donnees = []
    for rang, ligne in enumerate(lignes):
        cellules = []
        est_entete = rang < entetes
        for cellule in ligne:
            texte = _contenu_cellule(cellule)
            gras = est_entete or cellule.balise == "th"
            cellules.append(Paragraph(texte or "&nbsp;", style_entete if gras else style_cellule))
        while len(cellules) < nb_colonnes:
            cellules.append(Paragraph("&nbsp;", style_cellule))
        donnees.append(cellules)

    tableau = Table(donnees, colWidths=[largeur] * nb_colonnes, repeatRows=entetes, hAlign="LEFT")
    etat = TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ])
    if entetes:
        etat.add("BACKGROUND", (0, 0), (-1, entetes - 1), colors.HexColor("#e8e8e8"))
    tableau.setStyle(etat)
    return [tableau, Spacer(1, 4)]


def _rendre(enfants: list, base) -> list:
    flux: list = []
    tampon: list = []

    def vider() -> None:
        if tampon:
            texte = _en_ligne(tampon).strip()
            if texte:
                flux.append(Paragraph(texte, base))
            tampon.clear()

    for enfant in enfants:
        if isinstance(enfant, str):
            tampon.append(enfant)
            continue
        if enfant.balise == "p":
            vider()
            texte = _en_ligne(enfant.enfants).strip()
            if texte:
                flux.append(Paragraph(texte, base))
        elif enfant.balise == "h3":
            vider()
            etat = copy(base)
            etat.fontName = "DejaVu-Bold"
            etat.spaceBefore = 4
            texte = _en_ligne(enfant.enfants).strip()
            if texte:
                flux.append(Paragraph(texte, etat))
        elif enfant.balise in ("ul", "ol"):
            vider()
            flux.extend(_liste(enfant, base, 0))
        elif enfant.balise == "table":
            vider()
            flux.extend(_table_flowables(enfant, base))
        else:
            tampon.append(enfant)
    vider()
    return flux


def vers_flowables(texte: str | None, style_nom: str = "small", **kw) -> list:
    """Paragraphes reportlab d'un texte détaillé (HTML nettoyé ou texte en clair historique).

    Passe par ``nettoyer_texte_riche_lisible`` : un texte stocké hors limites ne casse pas le PV.
    """
    propre = nettoyer_texte_riche_lisible(texte)
    if not propre:
        return []
    constructeur = _Constructeur()
    constructeur.feed(propre)
    constructeur.close()
    return _rendre(constructeur.racine.enfants, style(style_nom, **kw))
