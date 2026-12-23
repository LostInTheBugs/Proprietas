"""Texte détaillé d'une résolution : sous-ensemble HTML minimal, nettoyé, et rendu PDF.

Le texte est saisi dans un éditeur visuel (gras, italique, souligné, listes à puces et
numérotées, titre de niveau 3, retour à la ligne) et stocké en HTML limité à :
``p``, ``br``, ``strong``, ``em``, ``u``, ``ul``, ``ol``, ``li``, ``h3`` — sans aucun attribut.

Tout le reste est retiré à l'écriture (balises inconnues, attributs, scripts, styles) par
``nettoyer_texte_riche``. Un texte historique en clair (sans balise) est converti à la volée :
ligne vide = nouveau paragraphe, retour à la ligne simple = ``<br/>``. Aucune migration de
données n'est donc nécessaire.

``vers_flowables`` convertit le HTML nettoyé en paragraphes reportlab (gras, italique, souligné,
puces et numéros) pour les PDF (PV notamment).
"""
from __future__ import annotations

import re
from copy import copy
from html import escape
from html.parser import HTMLParser

from reportlab.platypus import Paragraph

from app.services.pdf_base import style

BALISES_AUTORISEES = ("p", "br", "strong", "em", "u", "ul", "ol", "li", "h3")
# Balises dont le contenu entier est jeté (pas seulement la balise).
_CONTENU_RETIRE = ("script", "style", "iframe", "object", "embed", "template", "svg", "math",
                   "noscript", "title", "head", "form", "select", "textarea", "button")


class _Extracteur(HTMLParser):
    """Réécrit le HTML en ne gardant que les balises autorisées, sans attribut."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.morceaux: list[str] = []
        self.ouvertes: list[str] = []   # balises autorisées non refermées
        self.retirees: list[str] = []   # balises dont le contenu est en cours d'abandon
        self.balise_vue = False

    def handle_starttag(self, tag, attrs):
        self.balise_vue = True
        if tag in _CONTENU_RETIRE:
            self.retirees.append(tag)
            return
        if self.retirees:
            return
        if tag == "br":
            self.morceaux.append("<br/>")
        elif tag in BALISES_AUTORISEES:
            self.ouvertes.append(tag)
            self.morceaux.append(f"<{tag}>")

    def handle_startendtag(self, tag, attrs):
        self.balise_vue = True
        if self.retirees or tag in _CONTENU_RETIRE:
            return
        if tag == "br":
            self.morceaux.append("<br/>")

    def handle_endtag(self, tag):
        self.balise_vue = True
        if tag in _CONTENU_RETIRE:
            if tag in self.retirees:
                while self.retirees:
                    if self.retirees.pop() == tag:
                        break
            return
        if self.retirees or tag not in BALISES_AUTORISEES or tag == "br":
            return
        if tag in self.ouvertes:
            while self.ouvertes:
                fermee = self.ouvertes.pop()
                self.morceaux.append(f"</{fermee}>")
                if fermee == tag:
                    break

    def handle_data(self, data):
        if self.retirees:
            return
        texte = re.sub(r"\s+", " ", escape(data, quote=False))
        if not texte.strip():
            # Espace entre deux morceaux en ligne (« <b>gras</b> <a>lien</a> ») : conservé ;
            # simple retour à la ligne entre deux blocs (sortie de l'éditeur) : ignoré.
            if texte == " " and "\n" not in data and "\t" not in data:
                self.morceaux.append(" ")
            return
        self.morceaux.append(texte)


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


def nettoyer_texte_riche(texte: str | None) -> str:
    """HTML limité aux balises autorisées ; texte en clair converti en paragraphes."""
    if not texte or not texte.strip():
        return ""
    extracteur = _Extracteur()
    extracteur.feed(texte)
    extracteur.close()
    if not extracteur.balise_vue:
        return _depuis_texte_brut(texte)
    while extracteur.ouvertes:
        extracteur.morceaux.append(f"</{extracteur.ouvertes.pop()}>")
    sortie = "".join(extracteur.morceaux).strip()
    # Un éditeur vide produit <p></p> : paragraphe sans contenu à retirer.
    return re.sub(r"<p></p>", "", sortie)


# ---------- Rendu PDF (reportlab) ----------

class _Noeud:
    __slots__ = ("balise", "enfants")

    def __init__(self, balise: str) -> None:
        self.balise = balise
        self.enfants: list = []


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
        else:
            tampon.append(enfant)
    vider()
    return flux


def vers_flowables(texte: str | None, style_nom: str = "small", **kw) -> list:
    """Paragraphes reportlab d'un texte détaillé (HTML nettoyé ou texte en clair historique)."""
    propre = nettoyer_texte_riche(texte)
    if not propre:
        return []
    constructeur = _Constructeur()
    constructeur.feed(propre)
    constructeur.close()
    return _rendre(constructeur.racine.enfants, style(style_nom, **kw))
