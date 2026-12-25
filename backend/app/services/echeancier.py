"""Échéancier annuel d'un ensemble (lot principal + annexes), pour un exercice (tâche 150).

Un seul calcul par ensemble : tous les appels de l'exercice (provisions, arriérés, travaux), leur
montant appelé, déjà réglé (paiements imputés et avoirs — même calcul que le recouvrement,
`recouvrement.ventilation_lot`, lettrage compris), reste et statut. Montants en Decimal arrondis
au centime ; les parts d'un même appel portées par les lots de l'ensemble sont additionnées.
"""
from datetime import date

from sqlalchemy.orm import Session

from app.core.money import D, arrondi, somme
from app.models.appel import AppelFonds
from app.models.mouvement import Mouvement
from app.models.user import User
from app.services import comptes_bancaires, ensembles, recouvrement
from app.services.emailer import adresse_publique
from app.services.pdf_base import fmt_eur

SEUIL = D("0.005")
STATUTS = {"paye": "Payé", "partiel": "Partiel", "a_venir": "À venir", "en_retard": "En retard"}
RAPPEL = "Vous pouvez régler par avance plusieurs mois ; le minimum est l'appel du mois."


def _statut(montant, reste, echu) -> str:
    """Payé (rien ne reste), en retard (échéance dépassée), partiel (déjà réglé en partie), à venir."""
    if reste <= SEUIL:
        return "paye"
    if echu:
        return "en_retard"
    if montant - reste > SEUIL:
        return "partiel"
    return "a_venir"


def _totaux(lignes) -> dict:
    return {"appele": arrondi(somme(l["appele"] for l in lignes)),
            "regle": arrondi(somme(l["regle"] for l in lignes)),
            "reste": arrondi(somme(l["reste"] for l in lignes))}


def montants_paiement(e: dict) -> tuple:
    """Charges et fonds de travaux de l'appel à venir (à défaut, total appelé de l'exercice).

    L'appel à venir porte sa ventilation charges / fonds de travaux ; sans appel à venir, on retombe
    sur les totaux de l'exercice."""
    p = e.get("prochaine")
    if p:
        return p.get("charges", 0), p.get("fonds", 0)
    lignes = e.get("lignes") or []
    return (arrondi(somme(l.get("charges", 0) for l in lignes)),
            arrondi(somme(l.get("fonds", 0) for l in lignes)))


def _avoirs(db: Session, ids: set[int], exercice, appels: dict) -> list[dict]:
    """Avoirs du compte de l'ensemble (crédit constaté en AG) rattachés à l'exercice ou à ses appels."""
    q = (db.query(Mouvement)
         .filter(Mouvement.lot_id.in_(ids), Mouvement.type == "encaissement", Mouvement.categorie == "avoir")
         .order_by(Mouvement.date, Mouvement.id))
    out = []
    for m in q.all():
        if m.exercice_id != exercice.id and m.appel_id not in appels:
            continue
        out.append({"date": m.date, "libelle": m.libelle or "Avoir",
                    "montant": arrondi(D(m.montant or 0))})
    return out


def echeancier(db: Session, copro, exercice, lot, aujourd_hui: date | None = None) -> dict:
    """Échéancier de l'ensemble de `lot` pour `exercice`.

    `aujourd_hui` permet aux tests de simuler une date ; par défaut, la date du jour.
    """
    jour = aujourd_hui or date.today()
    lot = ensembles.principal(db, lot)
    membres = ensembles.membres(db, lot)
    ids = {l.id for l in membres}
    appels = {a.id: a for a in db.query(AppelFonds).filter(AppelFonds.exercice_id == exercice.id).all()}
    v = recouvrement.ventilation_lot(db, copro, lot)

    groupes: dict[int, dict] = {}
    for l in v["lignes"]:
        if l["exercice_id"] != exercice.id or l["appel_id"] not in appels:
            continue
        appel = appels[l["appel_id"]]
        g = groupes.setdefault(appel.id, {
            "appel_id": appel.id, "libelle": appel.libelle or "", "nature": appel.nature or "provisions",
            "emission": appel.date_emission,
            "echeance": appel.date_echeance or appel.date_emission,
            "charges": D(0), "fonds": D(0), "montant": D(0), "reste": D(0), "echu": False,
        })
        g["charges"] = arrondi(g["charges"] + D(l["charges"] or 0))
        g["fonds"] = arrondi(g["fonds"] + D(l["fonds"] or 0))
        g["montant"] = arrondi(g["montant"] + D(l["montant"] or 0))
        g["reste"] = arrondi(g["reste"] + D(l["restant_du"] or 0))
        g["echu"] = bool(g["echeance"] and g["echeance"] <= jour)

    lignes = []
    for g in groupes.values():
        if g["montant"] < 0:
            continue                      # part négative (trop-perçu de régularisation) : ce n'est pas un appel
        regle = arrondi(g["montant"] - g["reste"])
        statut = _statut(g["montant"], g["reste"], g["echu"])
        lignes.append({
            "appel_id": g["appel_id"], "libelle": g["libelle"], "nature": g["nature"],
            "emission": g["emission"], "echeance": g["echeance"],
            "charges": g["charges"], "fonds": g["fonds"],
            "appele": g["montant"], "regle": regle, "reste": g["reste"],
            "statut": statut, "statut_label": STATUTS[statut],
        })
    lignes.sort(key=lambda x: (x["echeance"] or date.min, x["appel_id"]))

    avoirs = _avoirs(db, ids, exercice, appels)
    prop = db.get(User, lot.proprietaire_id) if lot.proprietaire_id else None
    prochaine = next((l for l in lignes if l["reste"] > SEUIL), None)
    arrieres = [l for l in lignes if l["nature"] == "arrieres"]
    provisions = [l for l in lignes if l["nature"] not in ("arrieres", "travaux")]
    travaux = [l for l in lignes if l["nature"] == "travaux"]
    return {
        "exercice": exercice.annee,
        "exercice_id": exercice.id,
        "lot_id": lot.id,
        "ensemble": {
            "libelle": ensembles.libelle(membres),
            "lots": [{"id": l.id, "numero": l.numero, "designation": l.designation or ""} for l in membres],
            "proprietaire": ({
                "id": prop.id, "nom": prop.nom or "", "prenom": prop.prenom or "",
                "nom_complet": prop.nom_complet, "email": prop.email or "",
                "adresse": prop.adresse or "", "voie_postale": bool(prop.notification_postale),
            } if prop is not None else None),
        },
        "lignes": lignes,
        "provisions": provisions,
        "arrieres": arrieres,
        "travaux": travaux,
        "avoirs": avoirs,
        "total_avoirs": arrondi(somme(a["montant"] for a in avoirs)),
        "totaux": _totaux(lignes),
        "reste_arrieres": arrondi(somme(l["reste"] for l in arrieres)),
        "prochaine": prochaine,
    }


def statut_ensemble(e: dict) -> tuple[str, str]:
    """Statut de synthèse : « En retard » seulement si un appel dont l'échéance est passée
    garde un reste dû ; sans reste « À jour », sinon « À venir »."""
    if any(l["statut"] == "en_retard" for l in e["lignes"]):
        return "en_retard", "En retard"
    if e["totaux"]["reste"] <= SEUIL:
        return "a_jour", "À jour"
    return "a_venir", "À venir"


def nom_pdf(exercice, e: dict) -> str:
    numero = e["ensemble"]["lots"][0]["numero"] if e["ensemble"]["lots"] else "0"
    propre = "".join(c if (c.isalnum() or c in "-_") else "-" for c in str(numero))
    return f"echeancier-{exercice.annee}-lot-{propre}.pdf"


def date_fr(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def texte_email(copro, e: dict) -> tuple[str, str]:
    """Objet et corps de l'e-mail personnalisé : montant du mois, reste à payer, arriérés."""
    annee = e["exercice"]
    prop = e["ensemble"]["proprietaire"] or {}
    prenom = (prop.get("prenom") or "").strip()
    tot = e["totaux"]
    sujet = f"Votre échéancier {annee} — {copro.nom}"
    lignes = [f"Bonjour {prenom}," if prenom else "Bonjour,", "",
              f"Vous trouverez ci-joint votre échéancier des appels de fonds {annee} pour "
              f"{e['ensemble']['libelle']} — {copro.nom}.", ""]
    prochaine = e.get("prochaine")
    if prochaine:
        lignes.append(f"Montant du mois — appel émis le {date_fr(prochaine.get('emission'))}, "
                      f"échéance du {date_fr(prochaine['echeance'])} : "
                      f"{fmt_eur(prochaine['appele'])} (reste dû sur cet appel : {fmt_eur(prochaine['reste'])})")
        lignes.append("Échéancier des appels de l'exercice (émission → échéance) :")
        for l in e["lignes"]:
            lignes.append(f"  {date_fr(l.get('emission'))} → {date_fr(l['echeance'])} : "
                          f"{l['libelle']} — {fmt_eur(l['appele'])}")
    lignes += [f"Total appelé pour {annee} : {fmt_eur(tot['appele'])}",
               f"Déjà réglé : {fmt_eur(tot['regle'])}",
               f"Reste à payer : {fmt_eur(tot['reste'])}",
               f"Situation : {statut_ensemble(e)[1]}"]
    if e["reste_arrieres"] > SEUIL:
        echeances = ", ".join(sorted({date_fr(l["echeance"]) for l in e["arrieres"]}))
        if any(l["statut"] == "en_retard" for l in e["arrieres"]):
            lignes.append(f"Dont arriérés échus (échéance du {echeances}) : {fmt_eur(e['reste_arrieres'])}")
        else:
            lignes.append(f"Dont arriérés à échoir (échéance du {echeances}) : {fmt_eur(e['reste_arrieres'])}")
    if e["total_avoirs"] > SEUIL:
        lignes.append(f"Avoirs (crédit constaté en AG) : {fmt_eur(e['total_avoirs'])}")
    lignes.append("")
    charges, fonds = montants_paiement(e)
    bloc = comptes_bancaires.lignes_paiement_complet(copro, charges, fonds)
    if bloc:
        lignes += bloc + [""]
    lignes += [RAPPEL, ""]
    url = adresse_publique(copro)
    if url:
        lignes.append(f"Votre échéancier est aussi disponible dans l'application : {url.rstrip('/')}/comptes")
    lignes += ["", "Cordialement,", copro.nom or ""]
    return sujet, "\n".join(lignes)
