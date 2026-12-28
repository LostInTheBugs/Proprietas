from sqlalchemy import Column, DateTime, Integer, Numeric, String, Boolean, text
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.core.crypto import TexteChiffre


class Copropriete(Base):
    __tablename__ = "coproprietes"
    id = Column(Integer, primary_key=True)
    nom = Column(String, nullable=False)
    adresse = Column(String, default="")
    ville = Column(String, default="")
    code_postal = Column(String, default="")
    annee_construction = Column(Integer, nullable=True)
    regles_pays = Column(String, default="FR")
    devise = Column(String, default="EUR")
    # Fonds de travaux (obligatoire en France depuis la loi ALUR,
    # plus d'exemption < 10 lots : taux minimum 5 % du budget prévisionnel)
    fonds_travaux_actif = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    fonds_travaux_taux_pct = Column(Numeric(7, 4), nullable=False, default=5.0, server_default="5")
    fonds_travaux_depuis = Column(Integer, nullable=True)
    fonds_travaux_compte = Column(String, default="")
    compte_bancaire_separe = Column(String, default="")
    # Comptes bancaires (tâche 153). compte_bancaire_separe = IBAN du compte du syndicat (l'IBAN
    # unique existant reste en place, sans perte) ; le compte séparé du fonds de travaux (loi
    # 65-557, art. 14-2-1 : versé sur un compte bancaire séparé, rémunéré) a ses propres champs.
    compte_syndicat_titulaire = Column(String, default="")
    compte_syndicat_banque = Column(String, default="")
    compte_syndicat_bic = Column(String, default="")
    fonds_travaux_titulaire = Column(String, default="")
    fonds_travaux_banque = Column(String, default="")
    fonds_travaux_iban = Column(String, default="")
    fonds_travaux_bic = Column(String, default="")
    # "" | courant | livret_a | livret_autre | terme | autre
    fonds_travaux_type = Column(String, default="")
    # "" (défaut : « syndicat » si le type est un livret, sinon « direct ») | direct | syndicat
    fonds_travaux_versement = Column(String, default="")
    # Dernière modification d'un IBAN ou d'un BIC (rappel dans les e-mails suivants).
    compte_bancaire_modifie_le = Column(DateTime, nullable=True)
    # Envoi des convocations par email
    smtp_host = Column(String, default="")
    smtp_port = Column(Integer, nullable=False, default=587, server_default="587")
    smtp_user = Column(String, default="")
    # Chiffré en base (core.crypto.TexteChiffre) ; le code lit et écrit du clair.
    smtp_password = Column(TexteChiffre, default="")
    email_expediteur = Column(String, default="")
    frontend_url = Column(String, default="")
    # Réunion en ligne : serveur Jitsi de la copropriété (vide : celui de l'instance, COPRO_JITSI_URL).
    jitsi_url = Column(String, nullable=False, default="", server_default="")
    # Drive de la copropriété (core/drive.py) : ses fichiers sur un serveur WebDAV. "" = pas de drive.
    drive_type = Column(String, default="")          # "" | webdav | google (drive_password = jeton OAuth)
    drive_url = Column(String, default="")
    drive_user = Column(String, default="")
    drive_password = Column(TexteChiffre, default="")   # chiffré en base, comme le mot de passe SMTP
    drive_dossier = Column(String, default="")       # ex. « Proprietas/Résidence Les Tilleuls »
    # Sauvegarde automatique de la copropriété sur son drive (services/drive_sauvegarde.py).
    drive_sauvegarde_auto = Column(Boolean, default=False)
    drive_sauvegarde_password = Column(TexteChiffre, default="")   # mot de passe des archives, chiffré en base
    drive_sauvegarde_derniere = Column(DateTime, nullable=True)     # dernière sauvegarde réussie
    drive_sauvegarde_tentative = Column(DateTime, nullable=True)    # dernier essai automatique
    drive_sauvegarde_erreur = Column(String, default="")            # raison du dernier échec ("" : aucun)
    # Application Google (OAuth « Web ») de la copropriété, saisie dans Réglages → Drive. Vide : celle de
    # l'instance (COPRO_GOOGLE_CLIENT_ID / _SECRET dans le .env), si elle existe (core/drive.py).
    google_client_id = Column(String, nullable=False, default="", server_default="")
    google_client_secret = Column(TexteChiffre, default="")         # chiffré en base, ne ressort jamais
    # Relances automatiques (cron)
    relance_auto = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    relance_frequence = Column(String, default="hebdo")  # hebdo | mensuel
    relance_jour = Column(Integer, nullable=False, default=1, server_default="1")  # 1-7 (hebdo, lundi=1) ou 1-28 (mensuel)
    relance_heure = Column(String, default="09:00")  # "HH:00" ou "HH:30"
    relance_minimum = Column(Numeric(12, 2), nullable=False, default=0.0, server_default="0")  # seuil : ne relancer que les soldes > ce montant
    # Double authentification exigée des comptes : off | syndic | all.
    # Défini à la création de la copropriété (COPRO_TOTP_DEFAULT_POLICY) ;
    # les bases existantes restent en « off » après migration.
    totp_policy = Column(String, default="off")
    # Connexions (Réglages → Sécurité, services/connexions.py). Par défaut, seule la dernière
    # connexion est gardée ; l'historique garde toutes les connexions réussies et ratées.
    connexions_historique = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    # Blocage après des échecs d'affilée : temporaire au seuil (et à chaque multiple), définitif
    # (jusqu'au déblocage) au seuil définitif (0 : jamais). Les comptes avec double authentification
    # n'y sont soumis que si verrouillage_avec_2fa.
    verrouillage_actif = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    verrouillage_seuil = Column(Integer, nullable=False, default=5, server_default=text("5"))
    verrouillage_minutes = Column(Integer, nullable=False, default=15, server_default=text("15"))
    verrouillage_seuil_definitif = Column(Integer, nullable=False, default=10, server_default=text("10"))
    verrouillage_avec_2fa = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    # Taux de l'intérêt légal (%) pour les intérêts de retard de recouvrement —
    # arrêté semestriel, saisi par le syndic (jamais deviné par l'app).
    taux_legal_retard = Column(Numeric(7, 4), default=0.0)
    # Transparence des comptes (tâche 150) : « prive » (défaut : chacun ne voit que ses propres
    # comptes) ou « partage » (un tableau « Situation de tous les copropriétaires », montants seuls).
    transparence_comptes = Column(String, nullable=False, default="prive", server_default="prive")
    # Appels de provisions (tâche 151) : jour d'échéance dans le mois (1 à 28, défaut 5), émission
    # le 1er du mois N mois avant le début de période (0 à 3, défaut 1 : janvier émis le 01/12/N−1),
    # nombre d'appels par an proposé par défaut (1, 2, 4 ou 12).
    appel_jour_echeance = Column(Integer, nullable=False, default=5, server_default=text("5"))
    appel_mois_avance = Column(Integer, nullable=False, default=1, server_default=text("1"))
    appel_nb_defaut = Column(Integer, nullable=False, default=4, server_default=text("4"))
    notes = Column(String, default="")

    users = relationship("User", back_populates="copropriete")
    lots = relationship("Lot", back_populates="copropriete", cascade="all, delete-orphan")
    exercices = relationship("Exercice", back_populates="copropriete", cascade="all, delete-orphan")
    ags = relationship("AG", back_populates="copropriete", cascade="all, delete-orphan")
    documents = relationship("Document", back_populates="copropriete", cascade="all, delete-orphan")
    dossiers_documents = relationship("DossierDocument", back_populates="copropriete", cascade="all, delete-orphan")
    entreteins = relationship("Entretien", back_populates="copropriete", cascade="all, delete-orphan")
