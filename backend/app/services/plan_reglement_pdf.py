"""Courriers de rappel des plans de règlement (PDF) — une lettre par copropriétaire débiteur.

Le PDF reprend mot pour mot le texte du rappel e-mail (`plans_reglement.preparer_rappel`) :
même décision, mêmes montants, même échéance, même mention du RIB (ou phrase générique).
Il porte en tête l'adresse postale du copropriétaire quand elle est connue. Un PDF par personne
ou un PDF groupé (un courrier par page). Le PDF n'est jamais envoyé automatiquement par la poste :
il est seulement généré et remis au syndic.
"""
from __future__ import annotations

from datetime import date
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from app.services.pdf_base import page_margins, register_fonts, style
from app.services.plans_reglement import preparer_rappel

MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"]


def _date_longue(d: date | None) -> str:
    return f"{d.day} {MOIS_FR[d.month - 1]} {d.year}" if d else "—"


def _adresse_copro(copro) -> str:
    morceaux = [copro.nom or "", getattr(copro, "adresse", "") or "",
                f"{(copro.code_postal or '').strip()} {(copro.ville or '').strip()}".strip()]
    return "<br/>".join(m for m in morceaux if m)


def _lettre(copro, plan, element: dict, ag_date, syndic_nom: str) -> list:
    """Flowables d'une lettre (une page)."""
    el = []
    el.append(Paragraph(_adresse_copro(copro), style("normal")))
    el.append(Spacer(1, 14))
    nom = element["nom"] or "—"
    adresse = (element.get("adresse") or "").strip()
    dest = nom if adresse else f"{nom}<br/>(adresse postale non renseignée)"
    if adresse:
        dest = f"{nom}<br/>{adresse.replace(chr(10), '<br/>')}"
    el.append(Paragraph(dest, style("normal")))
    el.append(Spacer(1, 18))
    el.append(Paragraph(f"Le {_date_longue(date.today())}", style("normal")))
    el.append(Spacer(1, 14))
    sujet, corps = preparer_rappel(copro, plan, element["info"], element["personne"], ag_date, syndic_nom)
    el.append(Paragraph(f"<b>Objet : {sujet}</b>", style("normal_bold")))
    el.append(Spacer(1, 10))
    for bloc in corps.split("\n\n"):
        el.append(Paragraph(bloc.replace("\n", "<br/>"), style("normal")))
        el.append(Spacer(1, 6))
    return el


def generer_courriers_pdf(copro, plan, elements: list[dict], ag_date=None,
                          syndic_nom: str = "") -> BytesIO:
    """PDF des courriers de rappel : un courrier par page, dans l'ordre reçu."""
    register_fonts()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        title=f"Rappel — {plan.libelle} — {copro.nom}",
        author=syndic_nom or copro.nom,
        **page_margins(),
    )
    story = []
    for i, element in enumerate(elements):
        if i:
            story.append(PageBreak())
        story.extend(_lettre(copro, plan, element, ag_date, syndic_nom or "Le syndic"))
    if not story:
        story.append(Paragraph("Aucun courrier à générer.", style("normal")))
    doc.build(story)
    buf.seek(0)
    return buf
