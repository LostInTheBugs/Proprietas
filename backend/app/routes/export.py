import csv
import io
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.orm import Session
from app.core import audit
from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.models.user import User
from app.models.lot import Lot
from app.models.exercice import Exercice
from app.models.appel import AppelFonds, AppelLot
from app.models.mouvement import Mouvement
from app.routes.copro import get_or_create_copro
from app.routes.relances import _etat_lots
from app.services import avances, envoi_serie
from app.routes.documents import _content_disposition   # noms accentués (en-tête HTTP en latin-1)
from app.services.compte_gestion import generer_compte_gestion_pdf
from app.services.quittances import generer_quittances_pdf
from app.services.rapport_annuel import generer_rapport_annuel_pdf
from app.services.emailer import envoyer_email, situation_texte
from app.core.money import D, arrondi, somme
from app.schemas import InvitationsResult

router = APIRouter(prefix="/api/export", tags=["export"])


@router.get("/rapport-annuel/{exercice_id}")
def rapport_annuel(exercice_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Rapport annuel complet en PDF : garde + KPI + compte de gestion + statistiques + PPT."""
    from app.models.copropriete import Copropriete
    copro = get_or_create_copro(db, user)
    ex = db.query(Exercice).filter(Exercice.id == exercice_id, Exercice.copropriete_id == copro.id).first()
    if not ex:
        raise HTTPException(404, "Exercice introuvable")
    pdf = generer_rapport_annuel_pdf(copro, ex, db)
    audit.enregistrer(db, "export_rapport_annuel", user=user, copro_id=copro.id,
                      detail=f"Exercice {ex.annee}", request=request)
    db.commit()
    nom = f"Rapport_annuel_{ex.annee}_{copro.nom.replace(' ', '_')}.pdf"
    return Response(
        content=pdf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": _content_disposition(nom)},
    )


@router.get("/compte-gestion/{exercice_id}")
def compte_gestion(exercice_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Compte de gestion annuel en PDF (présenté en AG pour approbation)."""
    from app.models.copropriete import Copropriete
    copro = get_or_create_copro(db, user)
    ex = db.query(Exercice).filter(Exercice.id == exercice_id, Exercice.copropriete_id == copro.id).first()
    if not ex:
        raise HTTPException(404, "Exercice introuvable")
    pdf = generer_compte_gestion_pdf(copro, ex, db)
    audit.enregistrer(db, "export_compte_gestion", user=user, copro_id=copro.id,
                      detail=f"Exercice {ex.annee}", request=request)
    db.commit()
    nom = f"Compte_de_gestion_{ex.annee}_{copro.nom.replace(' ', '_')}.pdf"
    return Response(
        content=pdf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": _content_disposition(nom)},
    )


@router.get("/annexes-comptables/{exercice_id}")
def annexes_comptables(exercice_id: int, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    """Annexes 1 à 5 des comptes de l'exercice (décret n° 2005-240 et arrêté du 14 mars 2005), en PDF."""
    from app.services.annexes_comptables import annexes_pdf
    copro = get_or_create_copro(db, user)
    ex = db.query(Exercice).filter(Exercice.id == exercice_id, Exercice.copropriete_id == copro.id).first()
    if not ex:
        raise HTTPException(404, "Exercice introuvable")
    pdf = annexes_pdf(db, copro, ex)
    audit.enregistrer(db, "export_annexes_comptables", user=user, copro_id=copro.id,
                      detail=f"Exercice {ex.annee}", request=request)
    db.commit()
    nom = f"Annexes_comptables_{ex.annee}_{copro.nom.replace(' ', '_')}.pdf"
    return Response(content=pdf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": _content_disposition(nom)})


@router.get("/quittances/{exercice_id}")
def quittances(exercice_id: int, request: Request, lot_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Quittances d'appels de fonds de l'exercice, groupées en un PDF (une page par lot).

    - lot_id absent : toutes les quittances de l'exercice (pour un copropriétaire : seulement ses lots)
    - lot_id présent : quittance d'un seul lot (404 si ce lot n'est pas le sien)
    """
    copro = get_or_create_copro(db, user)
    ex = db.query(Exercice).filter(Exercice.id == exercice_id, Exercice.copropriete_id == copro.id).first()
    if not ex:
        raise HTTPException(404, "Exercice introuvable")
    if user.role == "syndic":
        lot_ids = {lot_id} if lot_id else None
    else:
        lots_propres = {lot.id for lot in db.query(Lot).filter(
            Lot.copropriete_id == copro.id, Lot.proprietaire_id == user.id)}
        if lot_id is not None:
            if lot_id not in lots_propres:
                raise HTTPException(404, "Lot introuvable")
            lot_ids = {lot_id}
        else:
            lot_ids = lots_propres
    pdf = generer_quittances_pdf(copro, ex, db, lot_ids=lot_ids)
    audit.enregistrer(db, "export_quittances", user=user, copro_id=copro.id,
                      detail=f"Exercice {ex.annee}" + (f", lot {lot_id}" if lot_id else ""),
                      request=request)
    db.commit()
    suffixe = f"_lot{lot_id}" if lot_id else ""
    nom = f"Quittances_{ex.annee}{suffixe}_{copro.nom.replace(' ', '_')}.pdf"
    return Response(
        content=pdf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": _content_disposition(nom)},
    )


@router.post("/situation-fonds")
def envoyer_situation_fonds(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Envoie à chaque copropriétaire la situation du fonds de travaux et de son lot."""
    from app.models.exercice import Exercice, BudgetLine
    from app.models.copropriete import Copropriete
    copro = get_or_create_copro(db, user)
    acteur = envoi_serie.acteur_de(user)
    syndic_nom = user.nom or "le syndic"

    def charger(session):
        ex = (session.query(Exercice)
              .filter(Exercice.copropriete_id == copro.id, Exercice.cloture == False)
              .order_by(Exercice.annee.desc()).first())
        if not ex:
            ex = (session.query(Exercice).filter(Exercice.copropriete_id == copro.id)
                  .order_by(Exercice.annee.desc()).first())
        if not ex:
            raise HTTPException(404, "Aucun exercice — créez d'abord l'exercice en cours dans l'onglet Comptes")

        budget = somme(b.montant for b in session.query(BudgetLine).filter(BudgetLine.exercice_id == ex.id).all())
        objectif_ft = arrondi(budget * D("0.05"))
        ft_encaisse = arrondi(somme(m.montant for m in session.query(Mouvement).filter(
            Mouvement.type == "encaissement", Mouvement.categorie == "fonds_travaux").all()))
        ft_depense = arrondi(somme(m.montant for m in session.query(Mouvement).filter(
            Mouvement.type == "depense", Mouvement.categorie == "fonds_travaux").all()))
        ft_encours = arrondi(ft_encaisse - ft_depense)

        courriels, sans_email = [], 0
        for e in _etat_lots(session, copro):
            p = e["personne"]
            if not p or not p.email:
                sans_email += 1
                continue
            sujet = f"Situation du fonds de travaux — {copro.nom}"
            corps = situation_texte(
                copro, p.prenom, e["lot"].numero, e["solde"],
                ft_encaisse, ft_depense, ft_encours, objectif_ft,
                syndic_nom,
            )
            courriels.append(envoi_serie.Courriel(
                destinataire=envoi_serie.Destinataire(p.id, f"{p.prenom} {p.nom}", p.email),
                sujet=sujet, corps=corps,
            ))
        return envoi_serie.Preparation(expedition=envoi_serie.expedition_de(copro), courriels=courriels,
                                       contexte={"sans_email": sans_email, "copro_id": copro.id})

    def enregistrer(session, preparation, envois):
        erreurs = [f"{e.courriel.destinataire.nom}: {e.message}" for e in envois if e.statut == "erreur"]
        envoye = len(envois) - len(erreurs)
        sans_email = preparation.contexte["sans_email"]
        audit.enregistrer(session, "situation_fonds", user=acteur, copro_id=preparation.contexte["copro_id"],
                          detail=f"{envoye} envoi(s), {sans_email} sans email", request=request)
        return InvitationsResult(envoyes=envoye, sans_email=sans_email, erreurs=erreurs)

    return envoi_serie.envoyer_en_serie(db, charger, enregistrer, envoyer_email)


def _csv(data: list[list], headers: list[str]) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(headers)
    writer.writerows(data)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=export.csv"},
    )


@router.get("/registre")
def export_registre(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Données utiles pour la déclaration au registre des copropriétés
    (registre.coproprietes.gouv.fr)."""
    copro = get_or_create_copro(db, user)
    audit.enregistrer(db, "export_registre", user=user, copro_id=copro.id,
                      detail=copro.nom, request=request)
    db.commit()
    lots = db.query(Lot).filter(Lot.copropriete_id == copro.id).all()
    rows = []
    for lot in lots:
        prop = lot.proprietaire
        rows.append([
            copro.nom, copro.adresse, copro.code_postal, copro.ville,
            lot.numero, lot.type, lot.tantiemes,
            prop.nom if prop else "", prop.prenom if prop else "",
            prop.email if prop else "",
        ])
    return _csv(rows, [
        "Copro", "Adresse", "Code postal", "Ville", "Lot", "Type",
        "Millièmes", "Propriétaire nom", "Propriétaire prénom", "Email",
    ])


@router.get("/compte-gestion")
def export_compte_gestion(request: Request, exercice_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Grand livre comptable de l'exercice en CSV (dates, appels par lot, mouvements, totaux)."""
    copro = get_or_create_copro(db, user)
    audit.enregistrer(db, "export_csv", user=user, copro_id=copro.id,
                      detail=f"Exercice {exercice_id or 'dernier'}", request=request)
    db.commit()
    ex = None
    if exercice_id:
        ex = db.query(Exercice).filter(Exercice.id == exercice_id, Exercice.copropriete_id == copro.id).first()
    if not ex:
        ex = db.query(Exercice).filter(Exercice.copropriete_id == copro.id).order_by(Exercice.annee.desc()).first()
    if not ex:
        return _csv([], ["Date", "Libellé", "Lot", "Catégorie", "Débit (€)", "Crédit (€)"])
    rows = []
    total_debit = D(0)
    total_credit = D(0)

    def ligne(date, libelle, lot, categorie, debit, credit):
        nonlocal total_debit, total_credit
        rows.append([date, libelle, lot, categorie,
                     f"{debit:.2f}".replace(".", ",") if debit else "",
                     f"{credit:.2f}".replace(".", ",") if credit else ""])
        total_debit += debit or D(0)
        total_credit += credit or D(0)

    # Appels de fonds (une ligne par lot)
    appels = db.query(AppelFonds).filter(AppelFonds.exercice_id == ex.id).order_by(AppelFonds.date_echeance, AppelFonds.id).all()
    for appel in appels:
        for part in appel.parts:
            lot = db.query(Lot).filter(Lot.id == part.lot_id).first()
            label = appel.libelle or "Appel de fonds"
            ligne(appel.date_echeance.strftime("%d/%m/%Y") if appel.date_echeance else "",
                  f"{label} — charges", f"lot {lot.numero}" if lot else "",
                  "appel charges", part.montant_charges, 0)
            if part.montant_fonds_travaux > 0:
                ligne(appel.date_echeance.strftime("%d/%m/%Y") if appel.date_echeance else "",
                      f"{label} — fonds de travaux", f"lot {lot.numero}" if lot else "",
                      "appel fonds travaux", part.montant_fonds_travaux, 0)

    # Mouvements (dépenses et encaissements)
    mouvements = db.query(Mouvement).filter(Mouvement.exercice_id == ex.id).order_by(Mouvement.date, Mouvement.id).all()
    for m in mouvements:
        lot = db.query(Lot).filter(Lot.id == m.lot_id).first() if m.lot_id else None
        cat = "fonds de travaux" if m.categorie == "fonds_travaux" else "charges"
        if m.avance_par_id is not None:          # avances (services/avances.py)
            cat = {"avance": f"{cat}, payée par {m.avance_par_nom} (hors banque)",
                   "remboursement": f"remboursement d'avance à {m.avance_par_nom}",
                   "deduction": f"{cat}, avance de {m.avance_par_nom} déduite (hors banque)"}[
                avances.nature(m.type, m.categorie, m.avance_par_id)]
        if m.a_payer:
            cat += ", à payer" + (f" (échéance le {m.echeance:%d/%m/%Y})" if m.echeance else "")
        elif m.paye_le:
            cat += f", payée le {m.paye_le:%d/%m/%Y}"
        if m.type == "depense":
            ligne(m.date.strftime("%d/%m/%Y"), m.libelle, f"lot {lot.numero}" if lot else "copro",
                  f"dépense {cat}", m.montant, 0)
        else:
            ligne(m.date.strftime("%d/%m/%Y"), m.libelle, f"lot {lot.numero}" if lot else "copro",
                  f"encaissement {cat}", 0, m.montant)

    rows.append(["TOTAL", "", "", "", f"{total_debit:.2f}".replace(".", ","), f"{total_credit:.2f}".replace(".", ",")])
    rows.append(["", "Solde (débits − crédits)", "", "", "",
                 f"{(total_debit - total_credit):.2f}".replace(".", ",")])
    return _csv(rows, ["Date", "Libellé", "Lot", "Catégorie", "Débit (€)", "Crédit (€)"])
