"""Sondage de dates d'une AG : propositions, créneaux d'une heure, réponses par personne, agrégats.

Règles retenues (décisions de Fred, tâche 112) :

- meilleur créneau : nombre de personnes disponibles, puis tantièmes généraux, puis le créneau le plus tôt ;
- date limite avec heure : une réponse est refusée dès que l'instant est atteint (>=) ;
- après validation d'un créneau, l'AG reste en « projet » : le syndic convoque ensuite ;
- le syndic ajoute, modifie ou supprime des propositions tant qu'aucune réponse n'existe (409 ensuite) ;
- une plage a un début libre (16h30 accepté) et une durée en heures entières.
"""
from datetime import date as date_type, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import audit
from app.models.ag import (AG, AgSondage, AgSondageCreneau, AgSondageProposition,
                           AgSondageReponse)
from app.models.lot import Lot
from app.schemas import SondageCreneauOut, SondageOut, SondagePropositionOut

DUREE_HEURES = "La plage doit faire un nombre entier d'heures."


def minutes(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return h * 60 + m


def decouper(jour: date_type, heure_debut: str, heure_fin: str) -> list[tuple[datetime, datetime]]:
    """Créneaux d'une heure d'une plage : 16h-19h → 16-17, 17-18, 18-19."""
    debut, fin = minutes(heure_debut), minutes(heure_fin)
    if fin <= debut:
        raise HTTPException(422, "La fin de la plage doit être après son début.")
    if (fin - debut) % 60:
        raise HTTPException(422, DUREE_HEURES)
    premier = datetime.combine(jour, time(debut // 60, debut % 60))
    return [(premier + timedelta(hours=k), premier + timedelta(hours=k + 1))
            for k in range((fin - debut) // 60)]


def exiger_date(ag: AG) -> None:
    """Refuse une action qui suppose une date fixée (convocation, PV, présences…)."""
    if ag.date is None:
        raise HTTPException(422, "La date de l'AG n'est pas fixée : validez un créneau du sondage avant de continuer.")


def libelle_date(ag: AG) -> str:
    return ag.date.strftime("%d/%m/%Y") if ag.date else "date à définir"


def _sondage(ag: AG) -> AgSondage:
    if ag.sondage is None:
        raise HTTPException(404, "Cette AG n'a pas de sondage de dates.")
    return ag.sondage


def _reponses(db: Session, sondage: AgSondage) -> int:
    return (db.query(AgSondageReponse)
            .join(AgSondageCreneau, AgSondageReponse.creneau_id == AgSondageCreneau.id)
            .join(AgSondageProposition, AgSondageCreneau.proposition_id == AgSondageProposition.id)
            .filter(AgSondageProposition.sondage_id == sondage.id).count())


def exiger_propositions_modifiables(db: Session, sondage: AgSondage) -> None:
    """Une réponse reçue fige les propositions (409) : les totaux publiés ne bougent plus."""
    if _reponses(db, sondage):
        raise HTTPException(409, "Des copropriétaires ont déjà répondu : les propositions ne peuvent plus changer. "
                                 "Annulez leurs réponses pour modifier le sondage.")


def _plage_deja_proposee(db: Session, sondage: AgSondage, proposition, sauf_id: int | None = None) -> bool:
    q = db.query(AgSondageProposition).filter(
        AgSondageProposition.sondage_id == sondage.id,
        AgSondageProposition.date == proposition.date,
        AgSondageProposition.heure_debut == proposition.heure_debut,
        AgSondageProposition.heure_fin == proposition.heure_fin,
    )
    if sauf_id is not None:
        q = q.filter(AgSondageProposition.id != sauf_id)
    return q.first() is not None


def _poser_creneaux(db: Session, proposition: AgSondageProposition) -> None:
    for debut, fin in decouper(proposition.date, proposition.heure_debut, proposition.heure_fin):
        db.add(AgSondageCreneau(proposition_id=proposition.id, debut=debut, fin=fin))


def creer(db: Session, ag: AG, date_limite: datetime, propositions) -> AgSondage:
    """Crée le sondage de l'AG, ses propositions et leurs créneaux d'une heure (atomique avec l'AG)."""
    if date_limite.tzinfo is not None:
        date_limite = date_limite.replace(tzinfo=None)
    sondage = AgSondage(ag_id=ag.id, date_limite=date_limite, statut="ouvert", cree_le=datetime.now())
    db.add(sondage)
    db.flush()
    for ordre, p in enumerate(propositions):
        proposition = AgSondageProposition(sondage_id=sondage.id, date=p.date, heure_debut=p.heure_debut,
                                           heure_fin=p.heure_fin, ordre=ordre)
        db.add(proposition)
        db.flush()
        _poser_creneaux(db, proposition)
    db.flush()
    return sondage


def ajouter_proposition(db: Session, ag: AG, p) -> AgSondage:
    sondage = _sondage(ag)
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : ses propositions ne changent plus.")
    exiger_propositions_modifiables(db, sondage)
    if _plage_deja_proposee(db, sondage, p):
        raise HTTPException(409, "Cette plage est déjà proposée.")
    ordre = max((x.ordre for x in sondage.propositions), default=-1) + 1
    proposition = AgSondageProposition(sondage_id=sondage.id, date=p.date, heure_debut=p.heure_debut,
                                       heure_fin=p.heure_fin, ordre=ordre)
    db.add(proposition)
    db.flush()
    _poser_creneaux(db, proposition)
    db.flush()
    return sondage


def modifier_proposition(db: Session, proposition: AgSondageProposition, p) -> AgSondage:
    sondage = proposition.sondage
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : ses propositions ne changent plus.")
    exiger_propositions_modifiables(db, sondage)
    if _plage_deja_proposee(db, sondage, p, sauf_id=proposition.id):
        raise HTTPException(409, "Cette plage est déjà proposée.")
    # Les créneaux d'une plage sont recalculés : ils n'ont aucune réponse (sinon 409 ci-dessus).
    for creneau in list(proposition.creneaux):
        db.delete(creneau)
    db.flush()
    proposition.date, proposition.heure_debut, proposition.heure_fin = p.date, p.heure_debut, p.heure_fin
    _poser_creneaux(db, proposition)
    db.flush()
    return sondage


def supprimer_proposition(db: Session, proposition: AgSondageProposition) -> AgSondage:
    sondage = proposition.sondage
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : ses propositions ne changent plus.")
    exiger_propositions_modifiables(db, sondage)
    if len(sondage.propositions) <= 1:
        raise HTTPException(422, "Un sondage doit garder au moins une plage horaire.")
    db.delete(proposition)
    db.flush()
    return sondage


def possede_un_lot(db: Session, copro_id: int, personne_id: int) -> bool:
    return db.query(Lot).filter(Lot.copropriete_id == copro_id,
                                Lot.proprietaire_id == personne_id).first() is not None


def repondre(db: Session, ag: AG, personne, creneau_ids: list[int]) -> AgSondage:
    """Remplace atomiquement les disponibilités de cette personne pour ce sondage."""
    sondage = _sondage(ag)
    if sondage.statut != "ouvert":
        raise HTTPException(422, "Le sondage est clos : les réponses ne sont plus acceptées.")
    if datetime.now() >= sondage.date_limite:
        raise HTTPException(422, "La date limite du sondage est dépassée : les réponses ne sont plus acceptées.")
    if not possede_un_lot(db, ag.copropriete_id, personne.id):
        raise HTTPException(403, "Seul un copropriétaire de l'immeuble peut répondre au sondage.")
    ids = sorted(set(creneau_ids))
    creneaux = []
    if ids:
        creneaux = (db.query(AgSondageCreneau)
                    .join(AgSondageProposition, AgSondageCreneau.proposition_id == AgSondageProposition.id)
                    .filter(AgSondageCreneau.id.in_(ids), AgSondageProposition.sondage_id == sondage.id)
                    .all())
        if len(creneaux) != len(ids):
            raise HTTPException(422, "Créneau inconnu pour ce sondage.")
    tous = (db.query(AgSondageCreneau.id)
            .join(AgSondageProposition, AgSondageCreneau.proposition_id == AgSondageProposition.id)
            .filter(AgSondageProposition.sondage_id == sondage.id))
    db.query(AgSondageReponse).filter(AgSondageReponse.creneau_id.in_(tous),
                                      AgSondageReponse.personne_id == personne.id) \
        .delete(synchronize_session=False)
    maintenant = datetime.now()
    for c in creneaux:
        db.add(AgSondageReponse(creneau_id=c.id, personne_id=personne.id, repondu_le=maintenant))
    db.flush()
    return sondage


def valider(db: Session, ag: AG, creneau_id: int, user, request=None) -> AgSondage:
    """Fixe la date de l'AG sur le créneau retenu, clôt le sondage ; l'AG reste en « projet »."""
    sondage = _sondage(ag)
    if sondage.statut == "clos":
        raise HTTPException(409, "Le sondage est déjà clos.")
    creneau = (db.query(AgSondageCreneau)
               .join(AgSondageProposition, AgSondageCreneau.proposition_id == AgSondageProposition.id)
               .filter(AgSondageCreneau.id == creneau_id, AgSondageProposition.sondage_id == sondage.id)
               .first())
    if creneau is None:
        raise HTTPException(404, "Créneau introuvable pour ce sondage.")
    ag.date = creneau.debut.date()
    ag.heure = creneau.debut.strftime("%H:%M")
    sondage.statut = "clos"
    sondage.creneau_retenu_id = creneau.id
    sondage.valide_le = datetime.now()
    audit.enregistrer(db, "ag_sondage_valide", user=user, copro_id=ag.copropriete_id, request=request,
                      detail=f"AG du {libelle_date(ag)} : créneau du {creneau.debut:%d/%m/%Y %H:%M} retenu")
    db.flush()
    return sondage


def etat(db: Session, ag: AG, user) -> SondageOut:
    """Sondage complet : totaux par créneau (personnes distinctes, tantièmes généraux) et meilleur créneau."""
    sondage = _sondage(ag)
    # Tantièmes généraux par personne : la somme des tantièmes de tous ses lots de la copropriété.
    tantiemes: dict[int, int] = {}
    for lot in db.query(Lot).filter(Lot.copropriete_id == ag.copropriete_id).all():
        if lot.proprietaire_id:
            tantiemes[lot.proprietaire_id] = tantiemes.get(lot.proprietaire_id, 0) + (lot.tantiemes or 0)
    propositions = []
    tous: list[SondageCreneauOut] = []
    for p in sorted(sondage.propositions, key=lambda x: (x.date, x.heure_debut, x.ordre or 0)):
        creneaux = []
        for c in sorted(p.creneaux, key=lambda x: x.debut):
            personnes = {r.personne_id for r in c.reponses if r.personne_id in tantiemes}
            out = SondageCreneauOut(
                id=c.id, debut=c.debut, fin=c.fin,
                nb_disponibles=len(personnes),
                tantiemes_disponibles=sum(tantiemes[pid] for pid in personnes),
                ma_dispo=bool(user is not None and any(r.personne_id == user.id for r in c.reponses)),
            )
            creneaux.append(out)
            tous.append(out)
        propositions.append(SondagePropositionOut(id=p.id, date=p.date, heure_debut=p.heure_debut,
                                                  heure_fin=p.heure_fin, creneaux=creneaux))
    # Meilleur créneau : plus de personnes, puis plus de tantièmes, puis le plus tôt (tri par début croissant,
    # comparaison stricte : à égalité, le premier — donc le plus tôt — est gardé).
    meilleur = None
    for c in sorted(tous, key=lambda x: x.debut):
        if c.nb_disponibles and (meilleur is None or
                                 (c.nb_disponibles, c.tantiemes_disponibles) >
                                 (meilleur.nb_disponibles, meilleur.tantiemes_disponibles)):
            meilleur = c
    if meilleur is not None:
        meilleur.meilleur = True
    return SondageOut(id=sondage.id, ag_id=ag.id, date_limite=sondage.date_limite, statut=sondage.statut,
                      creneau_retenu_id=sondage.creneau_retenu_id, propositions=propositions)
