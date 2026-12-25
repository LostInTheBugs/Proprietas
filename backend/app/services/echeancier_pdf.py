"""Échéancier PDF : une page par ensemble (lot principal + annexes) (tâche 150)."""
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table

from app.services import comptes_bancaires
from app.services.echeancier import RAPPEL, date_fr, montants_paiement
from app.services.pdf_base import fmt_eur, page_margins, register_fonts, style, table_style

LARGEURS = (19, 19, 30, 18, 16, 18, 17, 17, 20)   # mm — total 174 mm (A4 utile)
ENTETES = ("Émission", "Échéance", "Libellé", "Charges", "Fonds trav.", "Total", "Réglé", "Reste", "Statut")


def _eur(v) -> str:
    return fmt_eur(v).replace(" ", "&nbsp;")


def _c(**kw):
    """Cellule compacte du tableau (8 pt) : 12 mensualités + arriérés tiennent sur une page A4."""
    return style("cell", fontSize=8, leading=9.5, **kw)


def _ligne(l) -> list:
    return [Paragraph(date_fr(l.get("emission")), _c()),
            Paragraph(date_fr(l["echeance"]), _c()),
            Paragraph(l["libelle"] or "", _c()),
            Paragraph(_eur(l["charges"]), _c(alignment=TA_RIGHT)),
            Paragraph(_eur(l["fonds"]), _c(alignment=TA_RIGHT)),
            Paragraph(_eur(l["appele"]), _c(alignment=TA_RIGHT)),
            Paragraph(_eur(l["regle"]), _c(alignment=TA_RIGHT)),
            Paragraph(_eur(l["reste"]), _c(alignment=TA_RIGHT)),
            Paragraph(l["statut_label"], _c())]


def _tableau(lignes, fond=None) -> Table:
    rows = [[Paragraph(f"<b>{t}</b>", style("th", fontSize=8, leading=9.5)) for t in ENTETES]]
    rows += [_ligne(l) for l in lignes]
    t = Table(rows, colWidths=[w * mm for w in LARGEURS], repeatRows=1)
    st = table_style()
    st.add("TOPPADDING", (0, 0), (-1, -1), 1.5)
    st.add("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)
    # Deux colonnes de dates en plus : marges de cellule réduites à 2 pt (une date 8 pt tient dans 19 mm).
    st.add("LEFTPADDING", (0, 0), (-1, -1), 2)
    st.add("RIGHTPADDING", (0, 0), (-1, -1), 2)
    if fond:
        st.add("BACKGROUND", (0, 1), (-1, -1), colors.HexColor(fond))
    t.setStyle(st)
    return t


def _page(copro, e) -> list:
    annee = e["exercice"]
    prop = e["ensemble"]["proprietaire"] or {}
    el = [Paragraph("ÉCHÉANCIER DES APPELS DE FONDS", style("titre")),
          Paragraph(f"Exercice {annee} — {copro.nom}", style("sous_titre"))]
    adresse = " ".join(x for x in (copro.adresse, copro.code_postal, copro.ville) if x).strip()
    proprietaire = prop.get("nom_complet") or prop.get("nom") or "—"
    if prop.get("adresse"):
        proprietaire += f" — {prop['adresse']}"
    infos = [
        ("Copropriété", f"{copro.nom} — {adresse}" if adresse else (copro.nom or "")),
        ("Copropriétaire", proprietaire),
        ("Lots", " ; ".join(f"Lot {x['numero']}" + (f" — {x['designation']}" if x["designation"] else "")
                             for x in e["ensemble"]["lots"])),
    ]
    t = Table([[Paragraph(f"<b>{k}</b>", style("cell")), Paragraph(str(v), style("cell"))] for k, v in infos],
              colWidths=[32 * mm, 142 * mm])
    t.setStyle(table_style())
    el += [t, Spacer(1, 8)]

    def section(titre, lignes, fond=None, note=""):
        el.append(Paragraph(titre, style("section")))
        if note:
            el.append(Paragraph(note, style("small")))
        el.append(_tableau(lignes, fond))
        el.append(Spacer(1, 6))

    if e["provisions"]:
        section("Provisions (budget de l'exercice)", e["provisions"])
    if e["arrieres"]:
        echeances = sorted({date_fr(l["echeance"]) for l in e["arrieres"]})
        section("ARRIÉRÉS", e["arrieres"], fond="#fde68a",
                note="Arriérés constatés en AG — échéance : " + ", ".join(echeances))
    if e["travaux"]:
        section("Travaux", e["travaux"])
    if not (e["provisions"] or e["arrieres"] or e["travaux"]):
        el.append(Paragraph("Aucun appel de fonds pour cet exercice.", style("normal")))

    if e["avoirs"]:
        el.append(Paragraph("Avoirs (crédit constaté en AG)", style("section")))
        for a in e["avoirs"]:
            el.append(Paragraph(f"{date_fr(a['date'])} — {a['libelle']} : {fmt_eur(a['montant'])}", style("small")))
        el.append(Paragraph(f"<b>Total des avoirs : {fmt_eur(e['total_avoirs'])}</b>", style("small")))
        el.append(Spacer(1, 6))

    tot = e["totaux"]
    rows = [[Paragraph("<b>Total de l'année</b>", style("th")), Paragraph("<b>Appelé</b>", style("th")),
             Paragraph("<b>Réglé</b>", style("th")), Paragraph("<b>Reste à payer</b>", style("th"))],
            [Paragraph(str(annee), style("cell")),
             Paragraph(_eur(tot["appele"]), style("cell", alignment=TA_RIGHT)),
             Paragraph(_eur(tot["regle"]), style("cell", alignment=TA_RIGHT)),
             Paragraph(_eur(tot["reste"]), style("cell", alignment=TA_RIGHT))]]
    if e["reste_arrieres"] > 0:
        rows.append([Paragraph("dont arriérés", style("cell")), Paragraph("", style("cell")),
                     Paragraph("", style("cell")),
                     Paragraph(_eur(e["reste_arrieres"]), style("cell", alignment=TA_RIGHT))])
    tt = Table(rows, colWidths=[56 * mm, 38 * mm, 38 * mm, 42 * mm])
    tt.setStyle(table_style())
    el += [tt, Spacer(1, 8)]

    charges, fonds = montants_paiement(e)
    bloc = comptes_bancaires.lignes_paiement_complet(copro, charges, fonds)
    for ligne in bloc:
        alerte = ligne.startswith("Les coordonnées bancaires ont changé")
        el.append(Paragraph(ligne.replace("&", "&amp;"), style("normal_bold") if alerte else style("normal")))
    if bloc:
        el.append(Spacer(1, 4))
    el.append(Paragraph(RAPPEL, style("normal_bold")))
    return el


def _build(copro, liste, titre) -> BytesIO:
    register_fonts()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=titre, **page_margins())
    el = []
    for i, e in enumerate(liste):
        if i:
            el.append(PageBreak())
        el += _page(copro, e)
    if not el:
        el.append(Paragraph("Aucun ensemble à imprimer.", style("normal")))
    doc.build(el)
    return buf


def echeancier_pdf(copro, e) -> BytesIO:
    """Un ensemble : un PDF d'une page."""
    return _build(copro, [e], f"Échéancier {e['exercice']} — {copro.nom}")


def echeanciers_pdf(copro, liste) -> BytesIO:
    """PDF groupé (voie postale) : une page par ensemble."""
    titre = f"Échéanciers {liste[0]['exercice']} — {copro.nom}" if liste else f"Échéanciers — {copro.nom}"
    return _build(copro, liste, titre)


def situation_pdf(copro, exercice, lignes) -> BytesIO:
    """Tableau « Situation de tous les copropriétaires » (montants seuls, aucune coordonnée)."""
    register_fonts()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            title=f"Situation des copropriétaires {exercice} — {copro.nom}", **page_margins())
    el = [Paragraph("SITUATION DE TOUS LES COPROPRIÉTAIRES", style("titre")),
          Paragraph(f"Exercice {exercice} — {copro.nom}", style("sous_titre")),
          Paragraph("Montants de l'exercice : appelé, réglé, reste à payer et arriérés. "
                    "Aucune coordonnée personnelle n'y figure.", style("small")),
          Spacer(1, 6)]
    entetes = ("Copropriétaire", "Lots", "Appelé", "Réglé", "Reste", "Arriérés", "Statut")
    largeurs = (46, 26, 20, 20, 20, 20, 22)
    rows = [[Paragraph(f"<b>{t}</b>", style("th")) for t in entetes]]
    for l in lignes:
        rows.append([Paragraph(l["nom"] or "—", style("cell")),
                     Paragraph(" ; ".join(l["lots"]) or "—", style("cell")),
                     Paragraph(_eur(l["appele"]), style("cell", alignment=TA_RIGHT)),
                     Paragraph(_eur(l["regle"]), style("cell", alignment=TA_RIGHT)),
                     Paragraph(_eur(l["reste"]), style("cell", alignment=TA_RIGHT)),
                     Paragraph(_eur(l["arrieres"]), style("cell", alignment=TA_RIGHT)),
                     Paragraph(l["statut_label"], style("cell"))])
    t = Table(rows, colWidths=[w * mm for w in largeurs], repeatRows=1)
    t.setStyle(table_style())
    el.append(t)
    doc.build(el)
    return buf
