"""Génération des quittances d'appels de fonds en PDF groupé (une page par lot)."""
from datetime import date
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, HRFlowable, PageBreak,
)

from app.core.money import D, somme
from app.services.emailer import _date_fr
from app.services import ensembles
from app.services.pdf_base import register_fonts, style, table_style, page_margins, fmt_eur


def generer_quittances_pdf(copro, exercice, db, lot_ids=None) -> BytesIO:
    """Quittances d'appels de fonds de l'exercice, groupées (une page par lot, ou par ensemble de lots non séparables)."""
    from app.models.appel import AppelFonds, AppelLot
    from app.models.mouvement import Mouvement
    from app.models.user import User

    register_fonts()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        title=f"Quittances {copro.nom} {exercice.annee}",
        **page_margins(),
    )

    # Lots non séparables : une quittance par ensemble (lot principal + annexes).
    groupes = ensembles.ensembles(db, copro.id)
    if lot_ids is not None:
        groupes = [g for g in groupes if any(l.id in lot_ids for l in g)]
    appels = db.query(AppelFonds).filter(AppelFonds.exercice_id == exercice.id).order_by(AppelFonds.date_emission).all()

    el = []
    for i, groupe in enumerate(groupes):
        lot = groupe[0]
        ids = [l.id for l in groupe]
        numeros = {l.id: l.numero for l in groupe}
        personne = db.query(User).filter(User.id == lot.proprietaire_id).first() if lot.proprietaire_id else None
        proprietaire = f"{personne.prenom} {personne.nom}".strip() if personne else "—"

        el.append(Paragraph("QUITTANCE D'APPELS DE FONDS", style("titre", fontSize=15)))
        el.append(Paragraph(f"Exercice {exercice.annee} — {copro.nom}", style("sous_titre")))

        infos = [
            ("Lots" if len(groupe) > 1 else "Lot",
             " ; ".join(f"Lot {l.numero}" + (f" — {l.designation}" if l.designation and len(groupe) > 1 else "")
                        + f" ({l.tantiemes}‰)" for l in groupe)),
            ("Propriétaire", proprietaire),
            ("Adresse de l'immeuble", f"{copro.adresse} {copro.code_postal or ''} {copro.ville or ''}".strip()),
            ("Date de la quittance", _date_fr(date.today())),
        ]
        t = Table([[Paragraph(f"<b>{k}</b>", style("cell")), Paragraph(str(v), style("cell"))] for k, v in infos],
                  colWidths=[50 * 2.835, 118 * 2.835])
        t.setStyle(table_style())
        el.append(t)
        el.append(Spacer(1, 8))

        # Appels de fonds
        parts = db.query(AppelLot).filter(AppelLot.lot_id.in_(ids)).all()
        ordre = {a.id: k for k, a in enumerate(appels)}
        parts = sorted((p for p in parts if p.appel_id in ordre), key=lambda p: (ordre[p.appel_id], ids.index(p.lot_id)))
        appels_par_id = {a.id: a for a in appels}
        el.append(Paragraph("1. APPELS DE FONDS", style("section")))
        rows = [[Paragraph("<b>Échéance</b>", style("th")), Paragraph("<b>Libellé</b>", style("th")),
                 Paragraph("<b>Charges</b>", style("th")), Paragraph("<b>Fonds travaux</b>", style("th")),
                 Paragraph("<b>Total</b>", style("th"))]]
        total_charges = D(0)
        total_ft = D(0)
        for p in parts:
            a = appels_par_id[p.appel_id]
            total_charges += D(p.montant_charges)
            total_ft += D(p.montant_fonds_travaux)
            rows.append([
                Paragraph((a.date_echeance or a.date_emission).strftime("%d/%m/%Y"), style("cell")),
                Paragraph(a.libelle + (f" — lot {numeros[p.lot_id]}" if len(groupe) > 1 else ""), style("cell")),
                Paragraph(fmt_eur(p.montant_charges), style("cell")),
                Paragraph(fmt_eur(p.montant_fonds_travaux), style("cell")),
                Paragraph(fmt_eur(D(p.montant_charges) + D(p.montant_fonds_travaux)), style("cell")),
            ])
        rows.append([
            Paragraph("", style("cell")), Paragraph("<b>Total appelé</b>", style("th")),
            Paragraph(fmt_eur(total_charges), style("cell")), Paragraph(fmt_eur(total_ft), style("cell")),
            Paragraph(fmt_eur(total_charges + total_ft), style("cell")),
        ])
        at = Table(rows, colWidths=[30 * 2.835, 62 * 2.835, 30 * 2.835, 30 * 2.835, 26 * 2.835])
        at.setStyle(table_style())
        el.append(at)
        el.append(Spacer(1, 8))

        # Encaissements
        # Paiements de l'exercice, sur tous les lots de l'ensemble.
        encaissements = db.query(Mouvement).filter(
            Mouvement.lot_id.in_(ids), Mouvement.type == "encaissement", Mouvement.exercice_id == exercice.id,
        ).order_by(Mouvement.date).all()
        el.append(Paragraph("2. PAIEMENTS REÇUS", style("section")))
        if not encaissements:
            el.append(Paragraph("Aucun paiement enregistré sur l'exercice.", style("small", textColor=colors.HexColor("#666666"))))
        else:
            rows = [[Paragraph("<b>Date</b>", style("th")), Paragraph("<b>Libellé</b>", style("th")),
                     Paragraph("<b>Catégorie</b>", style("th")), Paragraph("<b>Montant</b>", style("th"))]]
            total_paye = D(0)
            for m in encaissements:
                total_paye += D(m.montant)
                rows.append([
                    Paragraph(m.date.strftime("%d/%m/%Y"), style("cell")),
                    Paragraph(m.libelle, style("cell")),
                    Paragraph("Fonds de travaux" if m.categorie in ("fonds_travaux", "travaux") else "Charges",
                              style("cell")),
                    Paragraph(fmt_eur(m.montant), style("cell")),
                ])
            rows.append([Paragraph("", style("cell")), Paragraph("", style("cell")),
                         Paragraph("<b>Total payé</b>", style("th")), Paragraph(fmt_eur(total_paye), style("cell"))])
            et = Table(rows, colWidths=[30 * 2.835, 62 * 2.835, 40 * 2.835, 26 * 2.835])
            et.setStyle(table_style())
            el.append(et)
        el.append(Spacer(1, 8))

        # Synthèse
        total_appele = total_charges + total_ft
        total_paye = somme(D(m.montant) for m in encaissements)
        solde = total_appele - total_paye
        el.append(Paragraph("3. SYNTHÈSE", style("section")))
        statut_txt = ("QUITTANCÉ — aucun solde restant dû", "#059669") if solde <= D("0.005") else \
                     (f"RESTE DÛ : {fmt_eur(solde)}", "#dc2626")
        rows = [
            [Paragraph("Total appelé (charges + fonds travaux)", style("cell")), Paragraph(fmt_eur(total_appele), style("cell"))],
            [Paragraph("Total payé", style("cell")), Paragraph(fmt_eur(total_paye), style("cell"))],
            [Paragraph("<b>Solde</b>", style("th")), Paragraph(f"<b>{fmt_eur(solde)}</b>", style("cell"))],
        ]
        st = Table(rows, colWidths=[130 * 2.835, 38 * 2.835])
        st.setStyle(table_style())
        el.append(st)
        el.append(Spacer(1, 4))
        el.append(Paragraph(
            f"<b><font color='{statut_txt[1]}'>{statut_txt[0]}</font></b>",
            style("normal_bold", fontSize=10),
        ))

        el.append(Spacer(1, 10))
        el.append(HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#94a3b8"), spaceAfter=6))
        el.append(Paragraph(
            "Quittance délivrée conformément à l'article 16 du décret n°67-223 du 17 mars 1967. "
            "Le syndic bénévole se tient à la disposition des copropriétaires pour toute précision.",
            style("legal"),
        ))

        if i < len(groupes) - 1:
            el.append(PageBreak())

    doc.build(el)
    buf.seek(0)
    return buf
