"""Règles du fonds de travaux applicables à un exercice donné.

Deux réglages, dans cet ordre de priorité :

- « Cotisation votée » (exercices.fonds_travaux_montant) : montant annuel global voté par l'AG pour cet
  exercice, réparti aux tantièmes généraux. Il prime sur le taux pour l'exercice où il est saisi (tâche 129) :
  une année passée garde donc son propre montant même si celui des années suivantes change.
- À défaut, « Taux » (coproprietes.fonds_travaux_taux_pct) : pourcentage du budget voté de l'exercice, ou à
  défaut des charges réelles.

« Fonds de travaux depuis l'exercice » (coproprietes.fonds_travaux_depuis) : année de mise en place du fonds.
Vide (NULL) = comportement historique, toutes les années. Pour un exercice antérieur, aucune cotisation n'est
due ni manquante ; les appels déjà émis et les encaissements existants ne sont jamais modifiés (ils restent
comptés comme appelés).
"""
from decimal import Decimal

from app.core.money import D, arrondi


def taux_fonds_travaux(copro, annee: int) -> Decimal:
    """Taux de cotisation au fonds de travaux pour l'exercice `annee` (0 avant l'année de mise en place)."""
    if copro is None or not copro.fonds_travaux_actif:
        return D(0)
    depuis = getattr(copro, "fonds_travaux_depuis", None)
    if depuis is not None and annee < depuis:
        return D(0)
    return D(copro.fonds_travaux_taux_pct or 0)


def cotisation_fonds_travaux(copro, exercice, base=None) -> Decimal:
    """Cotisation au fonds de travaux de l'exercice : montant voté s'il est saisi, sinon taux × base.

    `base` est l'assiette du taux (budget voté de l'exercice, ou à défaut charges réelles) ; elle n'est lue
    que si l'exercice ne porte pas de montant voté. Nulle avant l'année de mise en place et si le fonds est
    inactif.
    """
    if copro is None or exercice is None or not copro.fonds_travaux_actif:
        return D(0)
    depuis = getattr(copro, "fonds_travaux_depuis", None)
    if depuis is not None and exercice.annee < depuis:
        return D(0)
    montant = getattr(exercice, "fonds_travaux_montant", None)
    if montant is not None:
        return arrondi(D(montant))
    return arrondi(D(base or 0) * taux_fonds_travaux(copro, exercice.annee) / D(100))


def parts_par_appel(cotisation, nb_appels: int) -> list[Decimal]:
    """Cotisation annuelle partagée entre `nb_appels` appels, au centime : le dernier reçoit le reste.

    La somme des parts vaut exactement `cotisation` (arrondis compris) ; parts nulles hors cotisation.
    """
    total = arrondi(D(cotisation or 0))
    nb = max(int(nb_appels or 1), 1)
    if total == 0:
        return [D(0)] * nb
    part = arrondi(total / D(nb))
    return [part] * (nb - 1) + [arrondi(total - part * D(nb - 1))]
