"""Export PDF des comptes par année (composant frontend ComptesParAnnee.tsx).

Mêmes lignes que l'écran, pour l'année seule ou en cumul : appelé, pas encore appelé (seulement
s'il est non nul pour quelqu'un), aurait dû verser, a versé, reste (« doit X € » / « crédit X € »
/ « à jour »), et la ligne Total. Même socle et même style que les charges récupérables
(pdf_base.py, polices DejaVu embarquées), aucune dépendance supplémentaire.
"""
from datetime import date
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

from app.services.pdf_base import fmt_eur, page_margins, register_fonts, style, table_style


def _adresse(copro) -> str:
    return " ".join(x for x in (copro.adresse, copro.code_postal, copro.ville) if x)


def _reste(v: Decimal) -> Paragraph:
    """« doit X € » en rouge, « crédit X € » en vert, « à jour » en gris — le mot porte le sens ;
    espaces insécables pour que le montant ne soit jamais coupé."""
    if abs(v) < Decimal("0.005"):
        return Paragraph("à jour", style("cell", alignment=TA_RIGHT, textColor=colors.HexColor("#64748b")))
    if v > 0:
        return Paragraph(f"<b>doit&nbsp;{escape(fmt_eur(v)).replace(' ', '&nbsp;')}</b>",
                         style("cell", alignment=TA_RIGHT, textColor=colors.HexColor("#b91c1c")))
    return Paragraph(f"<b>crédit&nbsp;{escape(fmt_eur(-v)).replace(' ', '&nbsp;')}</b>",
                     style("cell", alignment=TA_RIGHT, textColor=colors.HexColor("#047857")))


def _montant(v) -> Paragraph:
    return Paragraph(escape(fmt_eur(v)).replace(" ", "&nbsp;"), style("cell", alignment=TA_RIGHT))


def _entete(txt: str, droite: bool = True) -> Paragraph:
    return Paragraph(txt, style("th", alignment=TA_RIGHT if droite else 0))


def tableau_pdf(copro, t: dict) -> BytesIO:
    register_fonts()
    annee, cumul = t["annee"], t["cumul"]
    mode = f"Cumul jusqu'à {annee} (toutes les années depuis le début)" if cumul else f"Exercice {annee} (année seule)"
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            title=f"Comptes par année {annee} — {copro.nom}", **page_margins())
    el = [Paragraph("Comptes par année", style("titre")),
          Paragraph(f"Copropriété {escape(copro.nom)}"
                    + (f" — {escape(_adresse(copro))}" if _adresse(copro) else ""), style("sous_titre")),
          Paragraph(f"{escape(mode)}. Compte de chaque copropriétaire : ce qu'il aurait dû verser, "
                    "ce qu'il a versé et ce qu'il reste.", style("normal", spaceAfter=4)),
          Paragraph(f"Édité le {date.today().strftime('%d/%m/%Y')}.", style("small", spaceAfter=8))]

    rows = [[_entete("Copropriétaire", droite=False), _entete("Appelé")]]
    if t["avec_ajustement"]:
        rows[0].append(_entete("Pas encore appelé*"))
    rows[0] += [_entete("Aurait dû verser"), _entete("A versé"), _entete("Reste")]
    for ligne in t["lignes"]:
        nom = (f"<b>{escape(ligne['nom'])}</b><br/>"
               f"<font size='7' color='#666666'>lot{'s' if len(ligne['lots']) > 1 else ''} "
               f"{escape(', '.join(ligne['lots']))}</font>")
        row = [Paragraph(nom, style("cell")), _montant(ligne["appele"])]
        if t["avec_ajustement"]:
            row.append(_montant(ligne["non_appele"]))
        row += [_montant(ligne["du"]), _montant(ligne["paye"]), _reste(ligne["estime"])]
        rows.append(row)
    if len(t["lignes"]) > 1:
        total = t["total"]
        row = [Paragraph("<b>Total</b>", style("cell")), _montant(total["appele"])]
        if t["avec_ajustement"]:
            row.append(_montant(total["non_appele"]))
        row += [_montant(total["du"]), _montant(total["paye"]), _reste(total["estime"])]
        rows.append(row)

    if t["avec_ajustement"]:
        widths = [39 * mm, 24 * mm, 24 * mm, 24 * mm, 27 * mm, 36 * mm]
    else:
        widths = [57 * mm, 27 * mm, 27 * mm, 27 * mm, 36 * mm]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(table_style())
    el += [table, Spacer(1, 8),
           Paragraph("« Aurait dû verser » = appels de fonds émis (charges et fonds de travaux ; le solde repris de "
                     "l'historique compte dans son année)"
                     + (" + la part pas encore appelée. « Reste » = aurait dû verser − a versé."
                        if t["avec_ajustement"] else ". « Reste » = aurait dû verser − a versé."),
                     style("small", spaceAfter=4))]
    if t["avec_ajustement"]:
        el.append(Paragraph("* Estimation : charges réelles non régularisées, travaux sans appel et fonds de travaux "
                            "non appelé ; négatif s'il a été trop appelé. Ces sommes ne sont dues qu'une fois "
                            "appelées.", style("small")))
    doc.build(el)
    buf.seek(0)
    return buf
