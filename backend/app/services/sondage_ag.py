"""Sondage de dates d'une AG : propositions par plage, intervalles de disponibilité, débuts candidats.

Règles retenues (décisions de Fred, tâche 113) :

- une plage a des bornes libres, à la minute : fin > début, et la plage doit contenir une AG de la durée
  estimée du sondage (422 sinon) ;
- la durée estimée vaut pour tout le sondage (60 min par défaut) et se modifie tant qu'aucune réponse n'existe ;
- chaque personne donne des intervalles de disponibilité dans la plage, non chevauchants (422 sinon) ;
- les débuts candidats d'une proposition sont son début de plage et les débuts des intervalles des réponses ;
  une personne est disponible pour un début D si un de ses intervalles couvre [D, D + durée] ;
- meilleur début : nombre de personnes disponibles, puis tantièmes généraux, puis le plus tôt ;
- le syndic retient n'importe quel début candidat : la date et l'heure de l'AG sont fixées, elle reste en
  « projet » ;
- après validation, le sondage est clos ; le syndic ajoute, modifie ou supprime des propositions tant
  qu'aucune réponse n'existe (409 ensuite) ;
- le syndic peut aussi retenir une heure libre à la minute dans une plage, ou fixer une date hors du sondage
  (tâche 125) : même effet, même sans aucune réponse, et le sondage clos garde la marque « hors sondage ».
"""
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import audit
from app.models.ag import AG, AgSondage, AgSondageDisponibilite, AgSondageProposition
from app.models.lot import Lot
from app.schemas import (IntervalleOut, InvitationsResult, SondageDebutOut, SondageEmailsOut, SondageOut,
                         SondagePropositionOut)
from app.services import emailer, envoi_serie, presences

DUREE_PLAGE = "La plage doit être au moins aussi longue que la durée estimée de l'AG."


def minutes(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return h * 60 + m


def heure(hhmm: str) -> time:
    h, m = (int(x) for x in hhmm.split(":"))
    return time(h, m)


def bornes(objet) -> tuple[datetime, datetime]:
    """Bornes d'une plage (proposition stockée ou saisie) : date + heures, à la minute."""
    return (datetime.combine(objet.date, heure(objet.heure_debut)),
            datetime.combine(objet.date, heure(objet.heure_fin)))


def verifier_plage(objet, duree_minutes: int) -> None:
    """Fin après le début et plage assez longue pour une AG de la durée estimée (422 sinon)."""
    debut, fin = bornes(objet)
    if fin <= debut:
        raise HTTPException(422, "La fin de la plage doit être après son début.")
    if fin - debut < timedelta(minutes=duree_minutes):
        raise HTTPException(422, DUREE_PLAGE)


def exiger_date(ag: AG) -> None:
    """Refuse une action qui suppose une date fixée (convocation, PV, présences…)."""
    if ag.date is None:
        raise HTTPException(422, "La date de l'AG n'est pas fixée : validez un début du sondage avant de continuer.")


def libelle_date(ag: AG) -> str:
    return ag.date.strftime("%d/%m/%Y") if ag.date else "date à définir"


def jour_modele(ag: AG) -> date:
    """Jour de référence des résolutions types quand l'AG n'a pas encore de date.

    L'AG se tiendra dans les plages proposées au sondage : c'est l'année de la première proposition qui
    décide des exercices à approuver (exercice écoulé, budget suivant). À défaut de proposition :
    aujourd'hui.
    """
    if ag.date is not None:
        return ag.date
    jours = [p.date for p in (ag.sondage.propositions if ag.sondage else [])]
    return min(jours) if jours else date.today()


def _sondage(ag: AG) -> AgSondage:
    if ag.sondage is None:
        raise HTTPException(404, "Cette AG n'a pas de sondage de dates.")
    return ag.sondage


def _reponses(db: Session, sondage: AgSondage) -> int:
    return (db.query(AgSondageDisponibilite)
            .join(AgSondageProposition, AgSondageDisponibilite.proposition_id == AgSondageProposition.id)
            .filter(AgSondageProposition.sondage_id == sondage.id).count())


def exiger_propositions_modifiables(db: Session, sondage: AgSondage) -> None:
    """Une réponse reçue fige les propositions et la durée estimée (409)."""
    if _reponses(db, sondage):
        raise HTTPException(409, "Des copropriétaires ont déjà répondu : le sondage ne peut plus changer. "
                                 "Annulez leurs réponses pour le modifier.")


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


def creer(db: Session, ag: AG, date_limite: datetime, propositions, duree_minutes: int = 60) -> AgSondage:
    """Crée le sondage de l'AG et ses propositions (atomique avec l'AG)."""
    if date_limite.tzinfo is not None:
        date_limite = date_limite.replace(tzinfo=None)
    for p in propositions:
        verifier_plage(p, duree_minutes)
    sondage = AgSondage(ag_id=ag.id, date_limite=date_limite, duree_minutes=duree_minutes,
                        statut="ouvert", cree_le=datetime.now())
    db.add(sondage)
    db.flush()
    for ordre, p in enumerate(propositions):
        db.add(AgSondageProposition(sondage_id=sondage.id, date=p.date, heure_debut=p.heure_debut,
                                    heure_fin=p.heure_fin, ordre=ordre))
    db.flush()
    return sondage


def ajouter_proposition(db: Session, ag: AG, p) -> AgSondage:
    sondage = _sondage(ag)
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : ses propositions ne changent plus.")
    exiger_propositions_modifiables(db, sondage)
    verifier_plage(p, sondage.duree_minutes)
    if _plage_deja_proposee(db, sondage, p):
        raise HTTPException(409, "Cette plage est déjà proposée.")
    ordre = max((x.ordre for x in sondage.propositions), default=-1) + 1
    db.add(AgSondageProposition(sondage_id=sondage.id, date=p.date, heure_debut=p.heure_debut,
                                heure_fin=p.heure_fin, ordre=ordre))
    db.flush()
    return sondage


def modifier_proposition(db: Session, proposition: AgSondageProposition, p) -> AgSondage:
    sondage = proposition.sondage
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : ses propositions ne changent plus.")
    exiger_propositions_modifiables(db, sondage)
    verifier_plage(p, sondage.duree_minutes)
    if _plage_deja_proposee(db, sondage, p, sauf_id=proposition.id):
        raise HTTPException(409, "Cette plage est déjà proposée.")
    proposition.date, proposition.heure_debut, proposition.heure_fin = p.date, p.heure_debut, p.heure_fin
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


def modifier_date_limite(db: Session, ag: AG, date_limite: datetime, user=None, request=None) -> AgSondage:
    """Repousse (ou avance) la date limite d'un sondage ouvert, même passée (demande de Fred, 07/12/2026) : les
    réponses, l'invitation et la relance repartent jusqu'à elle, et le rappel automatique au syndic aussi.

    La date est dans le futur et précède le début de la dernière plage proposée (422) ; sondage clos : 409.
    """
    sondage = _sondage(ag)
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : sa date limite ne change plus.")
    if date_limite.tzinfo is not None:
        date_limite = date_limite.replace(tzinfo=None)
    if date_limite <= datetime.now():
        raise HTTPException(422, "La nouvelle date limite doit être dans le futur.")
    dernier = max((bornes(p)[0] for p in sondage.propositions), default=None)
    if dernier is not None and date_limite >= dernier:
        raise HTTPException(422, f"La date limite doit précéder le début de la dernière plage proposée "
                                 f"({dernier:%d/%m/%Y %H:%M}) : ajoutez d'abord des plages plus tardives.")
    avant = sondage.date_limite
    sondage.date_limite = date_limite
    sondage.rappel_syndic_envoye_le = None          # le rappel au syndic repartira à la nouvelle date limite
    sondage.relance_auto_envoyee_le = None          # la relance automatique aussi, 48 h avant la nouvelle date
    audit.enregistrer(db, "sondage_date_limite_modifiee", user=user, copro_id=ag.copropriete_id, request=request,
                      detail=f"AG du {libelle_date(ag)} : date limite du sondage {avant:%d/%m/%Y %H:%M} → "
                             f"{date_limite:%d/%m/%Y %H:%M}")
    db.flush()
    return sondage


def modifier_duree(db: Session, ag: AG, duree_minutes: int) -> AgSondage:
    """Durée estimée de l'AG pour tout le sondage, tant qu'aucune réponse n'existe (409 ensuite)."""
    sondage = _sondage(ag)
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : sa durée estimée ne change plus.")
    exiger_propositions_modifiables(db, sondage)
    for p in sondage.propositions:
        debut, fin = bornes(p)
        if fin - debut < timedelta(minutes=duree_minutes):
            raise HTTPException(422, f"La plage du {p.date:%d/%m/%Y} ({p.heure_debut}–{p.heure_fin}) est plus "
                                     f"courte que la durée estimée ({duree_minutes} min).")
    sondage.duree_minutes = duree_minutes
    db.flush()
    return sondage


def possede_un_lot(db: Session, copro_id: int, personne_id: int) -> bool:
    return db.query(Lot).filter(Lot.copropriete_id == copro_id,
                                Lot.proprietaire_id == personne_id).first() is not None


def _intervalles(proposition: AgSondageProposition, entrees) -> list[tuple[datetime, datetime]]:
    """Intervalle saisis pour une proposition : dans la plage, fin après début, sans chevauchement."""
    debut_plage, fin_plage = bornes(proposition)
    out = []
    for i in entrees:
        debut = datetime.combine(proposition.date, heure(i.debut))
        fin = datetime.combine(proposition.date, heure(i.fin))
        if fin <= debut:
            raise HTTPException(422, "Chaque intervalle doit finir après son début.")
        if debut < debut_plage or fin > fin_plage:
            raise HTTPException(422, f"Un intervalle sort de la plage du {proposition.date:%d/%m/%Y} "
                                     f"({proposition.heure_debut}–{proposition.heure_fin}).")
        out.append((debut, fin))
    out.sort()
    for (_, fin), (debut, _) in zip(out, out[1:]):
        if debut < fin:
            raise HTTPException(422, "Vos intervalles de disponibilité ne doivent pas se chevaucher.")
    return out


def repondre(db: Session, ag: AG, personne, propositions) -> AgSondage:
    """Remplace atomiquement les intervalles de disponibilité de cette personne pour ce sondage."""
    sondage = _sondage(ag)
    if sondage.statut != "ouvert":
        raise HTTPException(422, "Le sondage est clos : les réponses ne sont plus acceptées.")
    if datetime.now() >= sondage.date_limite:
        raise HTTPException(422, "La date limite du sondage est dépassée : les réponses ne sont plus acceptées.")
    if not possede_un_lot(db, ag.copropriete_id, personne.id):
        raise HTTPException(403, "Seul un copropriétaire de l'immeuble peut répondre au sondage.")
    connues = {p.id: p for p in sondage.propositions}
    ids = [e.proposition_id for e in propositions]
    if any(i not in connues for i in ids):
        raise HTTPException(422, "Proposition inconnue pour ce sondage.")
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "Proposition indiquée deux fois.")
    db.query(AgSondageDisponibilite).filter(
        AgSondageDisponibilite.proposition_id.in_(list(connues)),
        AgSondageDisponibilite.personne_id == personne.id) \
        .delete(synchronize_session=False)
    maintenant = datetime.now()
    for entree in propositions:
        for debut, fin in _intervalles(connues[entree.proposition_id], entree.intervalles):
            db.add(AgSondageDisponibilite(proposition_id=entree.proposition_id, personne_id=personne.id,
                                          debut=debut, fin=fin, repondu_le=maintenant))
    db.flush()
    return sondage


def debuts_candidats(proposition: AgSondageProposition, duree_minutes: int) -> list[datetime]:
    """Début de plage et débuts d'intervalles où une AG de la durée estimée tient dans la plage."""
    debut_plage, fin_plage = bornes(proposition)
    duree = timedelta(minutes=duree_minutes)
    candidats = {debut_plage} | {d.debut for d in proposition.disponibilites}
    return sorted(d for d in candidats if debut_plage <= d and d + duree <= fin_plage)


def debuts_possibles(proposition: AgSondageProposition, duree_minutes: int,
                     tantiemes: dict[int, int]) -> list[SondageDebutOut]:
    """Débuts candidats avec personnes et tantièmes disponibles, triés : personnes, tantièmes, plus tôt."""
    duree = timedelta(minutes=duree_minutes)
    debuts = []
    for debut in debuts_candidats(proposition, duree_minutes):
        fin = debut + duree
        personnes = {d.personne_id for d in proposition.disponibilites
                     if d.personne_id in tantiemes and d.debut <= debut and d.fin >= fin}
        debuts.append(SondageDebutOut(debut=debut, fin=fin, nb_disponibles=len(personnes),
                                      tantiemes_disponibles=sum(tantiemes[p] for p in personnes)))
    debuts.sort(key=lambda x: (-x.nb_disponibles, -x.tantiemes_disponibles, x.debut))
    for d in debuts:
        if d.nb_disponibles:
            d.meilleur = True
            break
    return debuts


def valider(db: Session, ag: AG, proposition_id: int, debut: datetime, user, request=None) -> AgSondage:
    """Retient un début candidat, fixe la date de l'AG et clôt le sondage ; l'AG reste en « projet »."""
    sondage = _sondage(ag)
    if sondage.statut == "clos":
        raise HTTPException(409, "Le sondage est déjà clos.")
    proposition = next((p for p in sondage.propositions if p.id == proposition_id), None)
    if proposition is None:
        raise HTTPException(404, "Proposition introuvable pour ce sondage.")
    if debut.tzinfo is not None:
        debut = debut.replace(tzinfo=None)
    if debut not in debuts_candidats(proposition, sondage.duree_minutes):
        raise HTTPException(422, "Ce début n'est pas un début possible de cette proposition : il faut le début "
                                 "de la plage ou le début d'un intervalle de disponibilité, et la durée estimée "
                                 "doit tenir dans la plage.")
    ag.date = debut.date()
    ag.heure = debut.strftime("%H:%M")
    sondage.statut = "clos"
    sondage.debut_retenu = debut
    sondage.valide_le = datetime.now()
    sondage.hors_sondage = False
    audit.enregistrer(db, "ag_sondage_valide", user=user, copro_id=ag.copropriete_id, request=request,
                      detail=f"AG du {libelle_date(ag)} : début du {debut:%d/%m/%Y %H:%M} retenu")
    db.flush()
    return sondage


def retenir_autre_debut(db: Session, ag: AG, proposition_id: int, debut: datetime, user,
                        request=None) -> AgSondage:
    """Retient une heure libre à la minute dans une plage, si la durée estimée y tient (tâche 125).

    Même effet que `valider` : date et heure de l'AG fixées, sondage clos, AG en « projet ». Possible avant
    comme après la date limite et sans aucune réponse : le syndic a obtenu l'accord en direct.
    """
    sondage = _sondage(ag)
    if sondage.statut == "clos":
        raise HTTPException(409, "Le sondage est déjà clos.")
    proposition = next((p for p in sondage.propositions if p.id == proposition_id), None)
    if proposition is None:
        raise HTTPException(404, "Proposition introuvable pour ce sondage.")
    if debut.tzinfo is not None:
        debut = debut.replace(tzinfo=None)
    if debut.second or debut.microsecond:
        raise HTTPException(422, "L'heure retenue se choisit à la minute.")
    debut_plage, fin_plage = bornes(proposition)
    if debut < debut_plage or debut + timedelta(minutes=sondage.duree_minutes) > fin_plage:
        raise HTTPException(422, f"L'heure retenue doit tenir dans la plage du {proposition.date:%d/%m/%Y} "
                                 f"({proposition.heure_debut}–{proposition.heure_fin}) avec la durée estimée "
                                 f"de {sondage.duree_minutes} min.")
    ag.date = debut.date()
    ag.heure = debut.strftime("%H:%M")
    sondage.statut = "clos"
    sondage.debut_retenu = debut
    sondage.valide_le = datetime.now()
    sondage.hors_sondage = False
    audit.enregistrer(db, "ag_sondage_debut_libre_retenu", user=user, copro_id=ag.copropriete_id, request=request,
                      detail=f"AG du {libelle_date(ag)} : début du {debut:%d/%m/%Y %H:%M} retenu dans la plage "
                             f"du {proposition.date:%d/%m/%Y} ({proposition.heure_debut}–{proposition.heure_fin})")
    db.flush()
    return sondage


def fixer_hors_sondage(db: Session, ag: AG, debut: datetime, user, request=None) -> AgSondage:
    """Fixe une date et une heure quelconques, dans le futur, sans passer par le sondage (tâche 125).

    Le sondage est clos et garde `debut_retenu` marqué « hors sondage » ; l'AG reste en « projet ».
    """
    sondage = _sondage(ag)
    if sondage.statut == "clos":
        raise HTTPException(409, "Le sondage est déjà clos.")
    if debut.tzinfo is not None:
        debut = debut.replace(tzinfo=None)
    if debut.second or debut.microsecond:
        raise HTTPException(422, "L'heure retenue se choisit à la minute.")
    if debut <= datetime.now():
        raise HTTPException(422, "La date de l'AG doit être dans le futur.")
    ag.date = debut.date()
    ag.heure = debut.strftime("%H:%M")
    sondage.statut = "clos"
    sondage.debut_retenu = debut
    sondage.valide_le = datetime.now()
    sondage.hors_sondage = True
    audit.enregistrer(db, "ag_sondage_date_hors_sondage", user=user, copro_id=ag.copropriete_id, request=request,
                      detail=f"AG du {debut:%d/%m/%Y} : date fixée hors sondage, début à {debut:%H:%M}")
    db.flush()
    return sondage


def etat(db: Session, ag: AG, user) -> SondageOut:
    """Sondage complet : débuts candidats par proposition (personnes, tantièmes, meilleur) et mes intervalles."""
    sondage = _sondage(ag)
    # Tantièmes généraux par personne : la somme des tantièmes de tous ses lots de la copropriété.
    tantiemes: dict[int, int] = {}
    for lot in db.query(Lot).filter(Lot.copropriete_id == ag.copropriete_id).all():
        if lot.proprietaire_id:
            tantiemes[lot.proprietaire_id] = tantiemes.get(lot.proprietaire_id, 0) + (lot.tantiemes or 0)
    propositions = []
    for p in sorted(sondage.propositions, key=lambda x: (x.date, x.heure_debut, x.ordre or 0)):
        mes = []
        if user is not None:
            mes = [IntervalleOut(debut=d.debut, fin=d.fin)
                   for d in sorted(p.disponibilites, key=lambda x: x.debut) if d.personne_id == user.id]
        propositions.append(SondagePropositionOut(
            id=p.id, date=p.date, heure_debut=p.heure_debut, heure_fin=p.heure_fin,
            debuts=debuts_possibles(p, sondage.duree_minutes, tantiemes), mes_intervalles=mes))
    return SondageOut(id=sondage.id, ag_id=ag.id, date_limite=sondage.date_limite, statut=sondage.statut,
                      duree_minutes=sondage.duree_minutes, debut_retenu=sondage.debut_retenu,
                      hors_sondage=sondage.hors_sondage, propositions=propositions)


# ---------- E-mails du sondage (tâche 115) ----------
def exiger_envoi_autorise(sondage: AgSondage, maintenant: datetime | None = None) -> None:
    """Refuse invitation et relance d'un sondage clos ou dont la date limite est passée (409)."""
    if sondage.statut != "ouvert":
        raise HTTPException(409, "Le sondage est clos : aucun e-mail ne peut plus être envoyé.")
    if (maintenant or datetime.now()) >= sondage.date_limite:
        raise HTTPException(409, "La date limite du sondage est passée : aucun e-mail ne peut plus être envoyé.")


def _ont_repondu(db: Session, sondage: AgSondage) -> set[int]:
    """Personnes ayant au moins une disponibilité saisie pour ce sondage."""
    lignes = (db.query(AgSondageDisponibilite.personne_id)
              .join(AgSondageProposition, AgSondageDisponibilite.proposition_id == AgSondageProposition.id)
              .filter(AgSondageProposition.sondage_id == sondage.id).distinct().all())
    return {ligne[0] for ligne in lignes}


def destinataires(db: Session, ag: AG, relance: bool = False) -> tuple[list, list[str]]:
    """(copropriétaires avec adresse e-mail, noms de ceux qui n'en ont pas).

    `relance=True` : seulement ceux sans aucune disponibilité saisie.
    """
    sondage = _sondage(ag)
    personnes = presences.coproprietaires(db, ag.copropriete_id)
    if relance:
        repondu = _ont_repondu(db, sondage)
        personnes = [u for u in personnes if u.id not in repondu]
    avec = [u for u in personnes if (u.email or "").strip()]
    sans = [presences.nom(u) for u in personnes if not (u.email or "").strip()]
    return avec, sans


def apercu_emails(db: Session, ag: AG) -> SondageEmailsOut:
    """Ce que le syndic voit avant l'envoi : destinataires, sans adresse, cibles de la relance, derniers envois."""
    sondage = _sondage(ag)
    avec, sans = destinataires(db, ag, relance=False)
    avec_relance, _ = destinataires(db, ag, relance=True)
    from app.services.rappels_ag import DELAI_RELANCE_AUTO
    prevue = sondage.date_limite - DELAI_RELANCE_AUTO
    a_venir = (sondage.statut == "ouvert" and sondage.relance_auto_envoyee_le is None
               and sondage.date_limite > datetime.now())
    return SondageEmailsOut(destinataires=len(avec), sans_email=sans,
                            relance_cibles=len(avec_relance),
                            dernier_envoi=sondage.invitation_envoyee_le,
                            derniere_relance=sondage.relance_envoyee_le,
                            relance_auto_prevue=prevue if a_venir else None,
                            relance_auto_envoyee=sondage.relance_auto_envoyee_le)


def _envoyer_a(db: Session, ag: AG, copro, personnes, sujet: str, corps: str, action: str,
               user=None, request=None, champ_date: str = "", maintenant: datetime | None = None) -> tuple[int, list[str]]:
    """Envoie le même e-mail à chaque personne (adresse vérifiée par l'appelant) et trace chaque envoi.

    Lecture courte (destinataires, texte), envois hors session, puis journal d'audit et date
    d'envoi dans une session courte (issue #125).
    """
    acteur = envoi_serie.acteur_de(user)
    copro_id, sondage_id = copro.id, _sondage(ag).id
    quand = maintenant or datetime.now()

    def charger(session):
        courriels = []
        for p in personnes:
            adresse = (p.email or "").strip()
            courriels.append(envoi_serie.Courriel(
                destinataire=envoi_serie.Destinataire(p.id, presences.nom(p), adresse),
                sujet=sujet, corps=corps,
                donnees={"detail": f"AG du {libelle_date(ag)} : {presences.nom(p)} <{adresse}>"},
            ))
        return envoi_serie.Preparation(expedition=envoi_serie.expedition_de(copro), courriels=courriels)

    def enregistrer(session, preparation, envois):
        envoyes, erreurs = 0, []
        for e in envois:
            if e.statut == "envoye":
                envoyes += 1
                audit.enregistrer(session, action, user=acteur, copro_id=copro_id, request=request,
                                  detail=e.courriel.donnees["detail"])
            else:
                erreurs.append(f"{e.courriel.destinataire.nom}: {e.message}")
                audit.enregistrer(session, f"{action}_echec", user=acteur, copro_id=copro_id, request=request,
                                  detail=f"{e.courriel.donnees['detail']} — {e.message}")
        if champ_date and envoyes:
            sondage = session.get(AgSondage, sondage_id)
            if sondage is not None:
                setattr(sondage, champ_date, quand)
        return envoyes, erreurs

    return envoi_serie.envoyer_en_serie(db, charger, enregistrer, emailer.envoyer_email)


def envoyer_invitation(db: Session, ag: AG, copro, syndic_nom: str, user=None, request=None) -> InvitationsResult:
    """Invite par e-mail chaque copropriétaire ayant une adresse à donner ses disponibilités."""
    sondage = _sondage(ag)
    maintenant = datetime.now()
    exiger_envoi_autorise(sondage, maintenant)
    avec, sans = destinataires(db, ag, relance=False)
    envoyes, erreurs = _envoyer_a(db, ag, copro, avec, emailer.sondage_invitation_sujet(copro, ag),
                                  emailer.sondage_invitation_texte(copro, ag, syndic_nom),
                                  "sondage_invitation_envoyee", user=user, request=request,
                                  champ_date="invitation_envoyee_le", maintenant=maintenant)
    return InvitationsResult(envoyes=envoyes, sans_email=len(sans), erreurs=erreurs)


def envoyer_relance(db: Session, ag: AG, copro, syndic_nom: str, user=None, request=None) -> InvitationsResult:
    """Relance par e-mail les copropriétaires sans aucune disponibilité saisie."""
    sondage = _sondage(ag)
    maintenant = datetime.now()
    exiger_envoi_autorise(sondage, maintenant)
    avec, sans = destinataires(db, ag, relance=True)
    envoyes, erreurs = _envoyer_a(db, ag, copro, avec, emailer.sondage_invitation_sujet(copro, ag, relance=True),
                                  emailer.sondage_invitation_texte(copro, ag, syndic_nom, relance=True),
                                  "sondage_relance_envoyee", user=user, request=request,
                                  champ_date="relance_envoyee_le", maintenant=maintenant)
    return InvitationsResult(envoyes=envoyes, sans_email=len(sans), erreurs=erreurs)


def meilleur_debut(db: Session, ag: AG) -> SondageDebutOut | None:
    """Meilleur début toutes propositions confondues (personnes, tantièmes, puis le plus tôt).

    None si aucune disponibilité n'est saisie : aucun début ne se dégage.
    """
    sondage = _sondage(ag)
    tantiemes: dict[int, int] = {}
    for lot in db.query(Lot).filter(Lot.copropriete_id == ag.copropriete_id).all():
        if lot.proprietaire_id:
            tantiemes[lot.proprietaire_id] = tantiemes.get(lot.proprietaire_id, 0) + (lot.tantiemes or 0)
    candidats = []
    for p in sondage.propositions:
        candidats.extend(d for d in debuts_possibles(p, sondage.duree_minutes, tantiemes) if d.nb_disponibles)
    if not candidats:
        return None
    candidats.sort(key=lambda d: (-d.nb_disponibles, -d.tantiemes_disponibles, d.debut))
    return candidats[0]
