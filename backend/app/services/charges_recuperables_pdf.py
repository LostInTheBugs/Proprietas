"""Décompte annuel des charges récupérables d'un copropriétaire, à remettre à son locataire
(services/charges_recuperables.py ; décret n° 87-713 du 26 août 1987)."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

from app.services.pdf_base import fmt_eur, page_margins, register_fonts, style, table_style


def _adresse(copro) -> str:
    return " ".join(x for x in (copro.adresse, copro.code_postal, copro.ville) if x)


def decompte_pdf(copro, annee: int, ligne: dict, detail: bool = True) -> BytesIO:
    register_fonts()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"Charges récupérables {annee} — {copro.nom}", **page_margins())
    lots = ", ".join(ligne["lots"])
    el = [Paragraph(f"Charges récupérables {annee}", style("titre")),
          Paragraph(f"Copropriété {escape(copro.nom)}" + (f" — {escape(_adresse(copro))}" if _adresse(copro) else ""),
                    style("sous_titre")),
          Paragraph(f"Copropriétaire : <b>{escape(ligne['nom'])}</b> — lot{'s' if len(ligne['lots']) > 1 else ''} "
                    f"{escape(lots)}. Exercice {annee}, d'après les dépenses enregistrées par le syndic.",
                    style("normal", spaceAfter=8)),
          Paragraph("Récapitulatif par nature de charges", style("section"))]
    rows = [["Nature", "Quote-part du lot", "Récupérable", "Non récupérable"]]
    for c in ligne["categories"]:
        rows.append([Paragraph(escape(c["libelle"]), style("cell")), fmt_eur(c["total"]), fmt_eur(c["recuperable"]),
                     fmt_eur(c["non_recuperable"])])
    rows.append([Paragraph("<b>Total</b>", style("cell")), fmt_eur(ligne["total"]), fmt_eur(ligne["recuperable"]),
                 fmt_eur(ligne["non_recuperable"])])
    t = Table(rows, colWidths=[78 * mm, 32 * mm, 30 * mm, 32 * mm], repeatRows=1)
    t.setStyle(table_style())
    el += [t, Spacer(1, 6),
           Paragraph(f"<b>Montant récupérable sur le locataire pour {annee} : {fmt_eur(ligne['recuperable'])}</b>, "
                     "à comparer aux provisions pour charges qu'il a versées.", style("normal", spaceAfter=6))]
    recup = [d for d in ligne["depenses"] if d["recuperable"]]
    if detail and recup:
        el.append(Paragraph("Détail des dépenses récupérables", style("section")))
        rows = [["Date", "Dépense", "Montant total", "Quote-part", "Taux", "Récupérable"]]
        for d in recup:
            rows.append([d["date"].strftime("%d/%m/%Y"), Paragraph(escape(d["libelle"]), style("cell")),
                         fmt_eur(d["total_depense"]), fmt_eur(d["quote_part"]), f"{d['taux']:g} %",
                         fmt_eur(d["recuperable"])])
        t = Table(rows, colWidths=[20 * mm, 62 * mm, 26 * mm, 24 * mm, 14 * mm, 26 * mm], repeatRows=1)
        t.setStyle(table_style())
        el.append(t)
    el += [Spacer(1, 8),
           Paragraph("Charges récupérables : liste limitative du décret n° 87-713 du 26 août 1987 (loi n° 89-462 du "
                     "6 juillet 1989, art. 23). Le classement des dépenses est fait par le syndic ; ce décompte ne "
                     "remplace pas le conseil d'un professionnel. Les justificatifs sont tenus à la disposition du "
                     "locataire pendant six mois après l'envoi du décompte.", style("small"))]
    doc.build(el)
    buf.seek(0)
    return buf
