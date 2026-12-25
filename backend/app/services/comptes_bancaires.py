"""Comptes bancaires de la copropriété (tâche 153) : compte du syndicat et compte du fonds de travaux.

Loi 65-557, art. 14-2-1 : les cotisations au fonds de travaux sont versées sur un compte bancaire
séparé, rémunéré, au nom du syndicat. Un livret d'épargne (Livret A, autre livret) n'accepte en
général pas les virements de tiers : les copropriétaires versent alors sur le compte du syndicat et
le syndic transfère ensuite sur le compte du fonds de travaux (`mode_versement`). Un livret A ne
peut donc pas être le compte de versement direct : le défaut du mode suit le type de compte.
"""
import re
from datetime import date, datetime

from app.core.money import D

TYPES_FONDS_TRAVAUX = {
    "courant": "Compte courant séparé",
    "livret_a": "Livret A",
    "livret_autre": "Autre livret d'épargne",
    "terme": "Compte à terme",
    "autre": "Autre",
}
TYPES_LIVRET = ("livret_a", "livret_autre")
VERSEMENT_DIRECT = "direct"
VERSEMENT_SYNDICAT = "syndicat"
MODES_VERSEMENT = {
    VERSEMENT_DIRECT: "Les copropriétaires versent directement sur le compte du fonds de travaux",
    VERSEMENT_SYNDICAT: "Les copropriétaires versent sur le compte du syndicat, qui transfère ensuite",
}
# Délai pendant lequel les documents rappellent que les coordonnées bancaires ont changé.
JOURS_AVERTISSEMENT_IBAN = 30

# Mouvement de virement interne compte du syndicat → compte du fonds de travaux (tâche 153).
# `type` hors encaissement/dépense : ignoré par les soldes des copropriétaires, le compte de gestion
# et la régularisation ; `reprise._flux` le compte explicitement (débit syndicat, crédit FT).
TYPE_TRANSFERT = "transfert"
CATEGORIE_TRANSFERT = "transfert_fonds_travaux"
LIBELLE_TRANSFERT = "Transfert vers le compte du fonds de travaux"

_RE_IBAN = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$")
_RE_BIC = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")


def normaliser_iban(valeur) -> str:
    return "".join(str(valeur or "").split()).upper()


def formater_iban(valeur) -> str:
    """IBAN en groupes de 4 caractères pour l'affichage (« FR76 3000 … »)."""
    iban = normaliser_iban(valeur)
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def iban_valide(valeur) -> bool:
    """Format et clé de contrôle (modulo 97) d'un IBAN (norme ISO 13616)."""
    iban = normaliser_iban(valeur)
    if not _RE_IBAN.match(iban) or not 15 <= len(iban) <= 34:
        return False
    rearrange = iban[4:] + iban[:4]
    chiffres = "".join(str(ord(c) - 55) if c.isalpha() else c for c in rearrange)
    return int(chiffres) % 97 == 1


def valider_iban(valeur, libelle: str = "IBAN") -> str:
    """IBAN normalisé ; vide accepté ; ValueError (message affichable) sinon."""
    iban = normaliser_iban(valeur)
    if not iban:
        return ""
    if not _RE_IBAN.match(iban) or not 15 <= len(iban) <= 34:
        raise ValueError(f"{libelle} : format invalide (code pays, clé et numéro de compte, 15 à 34 caractères).")
    if not iban_valide(iban):
        raise ValueError(f"{libelle} : clé de contrôle invalide (modulo 97). Vérifiez la saisie.")
    return iban


def normaliser_bic(valeur) -> str:
    return "".join(str(valeur or "").split()).upper()


def valider_bic(valeur, libelle: str = "BIC") -> str:
    """BIC normalisé (majuscules, sans espaces) ; vide accepté ; ValueError sinon."""
    bic = normaliser_bic(valeur)
    if not bic:
        return ""
    if not _RE_BIC.match(bic):
        raise ValueError(f"{libelle} : format invalide (8 ou 11 caractères, ex. BNPAFRPP).")
    return bic


def type_fonds_travaux_label(copro) -> str:
    return TYPES_FONDS_TRAVAUX.get((getattr(copro, "fonds_travaux_type", "") or "").strip(), "")


def _label_affiche(copro) -> str:
    """Le type n'est affiché que s'il apporte une information (« Livret A », « Compte à terme ») :
    « Compte courant séparé » est le cas ordinaire et reste implicite."""
    type_ = (getattr(copro, "fonds_travaux_type", "") or "").strip()
    return "" if type_ in ("", "courant") else TYPES_FONDS_TRAVAUX.get(type_, "")


def mode_versement(copro) -> str:
    """Mode effectif de versement du fonds de travaux : « direct » (a) ou « syndicat » (b).

    Défaut quand rien n'est choisi : (b) si le compte du fonds de travaux est un livret d'épargne
    (un livret n'accepte pas les virements de tiers), (a) sinon.
    """
    explicite = (getattr(copro, "fonds_travaux_versement", "") or "").strip()
    if explicite in (VERSEMENT_DIRECT, VERSEMENT_SYNDICAT):
        return explicite
    if (getattr(copro, "fonds_travaux_type", "") or "").strip() in TYPES_LIVRET:
        return VERSEMENT_SYNDICAT
    return VERSEMENT_DIRECT


def iban_syndicat(copro) -> str:
    return normaliser_iban(getattr(copro, "compte_bancaire_separe", ""))


def iban_fonds_travaux(copro) -> str:
    return normaliser_iban(getattr(copro, "fonds_travaux_iban", ""))


def avertissement_iban(copro, aujourd_hui: date | None = None) -> str:
    """Rappel du changement récent des coordonnées bancaires (fraude au changement d'IBAN)."""
    modifie = getattr(copro, "compte_bancaire_modifie_le", None)
    if modifie is None:
        return ""
    jour = aujourd_hui or date.today()
    d = modifie.date() if isinstance(modifie, datetime) else modifie
    if d > jour or (jour - d).days > JOURS_AVERTISSEMENT_IBAN:
        return ""
    return (f"Les coordonnées bancaires ont changé le {d:%d/%m} : vérifiez auprès du syndic avant de virer.")


def _fmt(montant) -> str:
    from app.services.pdf_base import fmt_eur
    return fmt_eur(montant)


def lignes_paiement(copro, charges=0, fonds=0, libelle_charges: str = "Charges") -> list[str]:
    """Lignes « où verser » des documents envoyés aux copropriétaires (tâche 153).

    (a) versement direct : deux montants et deux comptes — charges sur le compte du syndicat, fonds
    de travaux sur le compte séparé du fonds ; (b) versement sur le compte du syndicat : un seul
    compte, avec la mention « dont X € de fonds de travaux, reversés par le syndic sur le compte
    dédié (livret A) ». Sans IBAN du fonds de travaux, repli sur le compte du syndicat.
    """
    charges, fonds = D(charges or 0), D(fonds or 0)
    synd, ft = iban_syndicat(copro), iban_fonds_travaux(copro)
    label = _label_affiche(copro)
    lignes: list[str] = []
    if mode_versement(copro) == VERSEMENT_DIRECT and ft and fonds > 0:
        if charges > 0 or synd:
            lignes.append(f"{libelle_charges} : {_fmt(charges)} → compte du syndicat"
                          + (f" — IBAN : {formater_iban(synd)}" if synd else " (IBAN non renseigné)"))
        lignes.append(f"Fonds de travaux : {_fmt(fonds)} → compte du fonds de travaux"
                      + (f" ({label})" if label else "") + f" — IBAN : {formater_iban(ft)}")
        return lignes
    if synd:
        lignes += ["Règlement par virement à l'ordre du syndicat des copropriétaires :",
                   f"  IBAN : {formater_iban(synd)}"]
        if fonds > 0:
            lignes.append(f"  dont {_fmt(fonds)} de fonds de travaux, reversés par le syndic sur le compte "
                          f"dédié" + (f" ({label})" if label else "") + ".")
    elif ft and fonds > 0:
        lignes.append(f"Fonds de travaux : {_fmt(fonds)} → compte du fonds de travaux"
                      + (f" ({label})" if label else "") + f" — IBAN : {formater_iban(ft)}")
    return lignes


def lignes_paiement_complet(copro, charges=0, fonds=0, libelle_charges: str = "Charges",
                            aujourd_hui: date | None = None) -> list[str]:
    """Lignes de paiement, suivies du rappel si les coordonnées bancaires ont changé récemment."""
    lignes = lignes_paiement(copro, charges, fonds, libelle_charges)
    avert = avertissement_iban(copro, aujourd_hui)
    if lignes and avert:
        lignes.append(avert)
    return lignes
