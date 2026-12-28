"""Test d'upgrade (CI) — données de départ, écrites avec la version TAGUÉE (ancienne).

Lancé depuis le `backend/` de l'arbre de l'ancienne version, avec son venv
(`PYTHONPATH=. python <ce fichier>`). N'utilise que les modèles stables du cœur
(copropriété, comptes, lot, exercice, appel, mouvement) : ajouter ici un champ récent
casserait le test sur une version antérieure.
"""
import sys
from datetime import date
from decimal import Decimal

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.appel import AppelFonds, AppelLot
from app.models.copropriete import Copropriete
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.models.user import User, UserCopro


def main() -> int:
    with SessionLocal() as db:
        if db.query(Copropriete).count():
            print("données déjà présentes : rien à faire")
            return 0
        copro = Copropriete(nom="Résidence Upgrade", ville="Paris")
        db.add(copro)
        db.commit()
        db.refresh(copro)
        syndic = User(email="syndic-upgrade@example.com", password_hash=hash_password("test1234"),
                      nom="Syndic Upgrade", role="syndic", copropriete_id=copro.id)
        membre = User(email="membre-upgrade@example.com", password_hash=hash_password("test1234"),
                      nom="Membre Upgrade", role="membre", copropriete_id=copro.id)
        db.add_all([syndic, membre])
        db.commit()
        db.refresh(syndic)
        db.refresh(membre)
        db.add_all([UserCopro(user_id=syndic.id, copropriete_id=copro.id, principale=True),
                    UserCopro(user_id=membre.id, copropriete_id=copro.id, principale=True)])
        ex = Exercice(copropriete_id=copro.id, annee=2025, cloture=False)
        lot = Lot(copropriete_id=copro.id, numero="1", tantiemes=100, proprietaire_id=membre.id)
        db.add_all([ex, lot])
        db.commit()
        db.refresh(ex)
        db.refresh(lot)
        appel = AppelFonds(exercice_id=ex.id, libelle="Provisions 2025", date_emission=date(2025, 1, 15),
                           date_echeance=date(2025, 2, 15), montant_total=Decimal("100.00"),
                           nature="provisions")
        db.add(appel)
        db.commit()
        db.refresh(appel)
        db.add(AppelLot(appel_id=appel.id, lot_id=lot.id, montant_charges=Decimal("100.00"),
                        montant_fonds_travaux=Decimal("0.00")))
        db.add(Mouvement(copropriete_id=copro.id, exercice_id=ex.id, date=date(2025, 2, 1),
                         libelle="Paiement", type="encaissement", categorie="appel",
                         montant=Decimal("100.00"), lot_id=lot.id, appel_id=appel.id))
        db.commit()
        print(f"données : copro #{copro.id}, syndic #{syndic.id}, exercice #{ex.id}, "
              f"lot #{lot.id}, appel #{appel.id}, 1 mouvement")
    return 0


if __name__ == "__main__":
    sys.exit(main())
