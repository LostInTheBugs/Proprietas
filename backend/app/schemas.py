import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, List, Literal, Optional, Union
from pydantic import (AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field,
                      field_validator, model_validator)

from app.core.money import LIMITE_MONTANT, LIMITE_TAUX, decimal_saisi
from app.services.country_rules import NATURES_RESOLUTION, TYPES_AG, TYPES_LOT

# Types des champs SAISIS (schémas d'entrée uniquement) : Decimal arrondi dès la validation,
# 422 si non fini / hors limites. Les schémas de SORTIE restent en float (nombres JSON).
# Décret n° 67-223 du 17 mars 1967, art. 9 : convocation notifiée au moins 21 jours avant l'AG.
DELAI_CONVOCATION_JOURS = 21
# Texte détaillé d'une résolution : un tableau de 50 × 12 compte 600 cellules ; 100 000 caractères
# laissent plus de 160 caractères par cellule, balises et paragraphes compris.
MAX_TEXTE_RESOLUTION = 100_000

# Alias de type : dans `date: Optional[date] = None`, la valeur par défaut est affectée AVANT l'évaluation
# de l'annotation dans le corps de la classe — `date` vaudrait alors None. L'alias garde le vrai type.
DateType = date

Montant = Annotated[Decimal, BeforeValidator(lambda v: decimal_saisi(v, Decimal("0.01"), LIMITE_MONTANT))]
Taux = Annotated[Decimal, BeforeValidator(lambda v: decimal_saisi(v, Decimal("0.0001"), LIMITE_TAUX))]

SURFACE_MAX_M2 = 100_000.0


def _surface_saisie(v):
    """Surface SAISIE (m²) : None accepté ; refus des booléens, du texte, de NaN/Infinity,
    des valeurs négatives ou ≥ 100 000 m² ; arrondi à 0,01 m²."""
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError("Surface invalide")
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError("Surface invalide") from None
    if not math.isfinite(f) or f < 0 or f >= SURFACE_MAX_M2:
        raise ValueError("Surface invalide (0 à 100 000 m²)")
    return round(f, 2)


def _surface_lue(v):
    """Surface LUE en base : une valeur non finie héritée du passé sort en null au lieu
    de faire planter l'encodage JSON (500)."""
    return v if v is None or not isinstance(v, float) or math.isfinite(v) else None


Surface = Annotated[float, BeforeValidator(_surface_saisie)]


# ---------- Auth / Users ----------
class RegisterRequest(BaseModel):
    email: str
    password: str
    nom: str
    prenom: str = ""


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


def _valider_email(v) -> str:
    v = (v or "").strip()
    if "@" not in v or v.startswith("@") or v.endswith("@") or " " in v:
        raise ValueError("email invalide")
    return v


def _valider_role(v) -> str:
    if v not in ("syndic", "membre"):
        raise ValueError("rôle invalide (syndic | membre)")
    return v


class SortieToleree(BaseModel):
    """Base des schémas de lecture (`*Out`) : une colonne NULL en base ne fait plus échouer la
    sérialisation (ResponseValidationError → 500 sur toute la route, tâche 162).

    Un champ dont l'annotation est `str`, `bool`, `int`, `float` ou `Decimal` reçoit sa valeur
    neutre (`""`, `False`, `0`, `0.0`, `Decimal("0")`) quand la base rend NULL ; un champ
    `Optional[...]` garde son None (l'absence y a un sens métier) et un champ d'un autre type
    (date, datetime) n'est pas touché : sa colonne est non nullable ou porte un server_default.
    """

    @field_validator("*", mode="before")
    @classmethod
    def _valeur_neutre_si_null(cls, v, info):
        if v is not None:
            return v
        champ = cls.model_fields.get(info.field_name)
        if champ is None:
            return v
        annotation = champ.annotation
        if annotation is str:
            return ""
        if annotation is bool:
            return False
        if annotation is int:
            return 0
        if annotation is float:
            return 0.0
        if annotation is Decimal:
            return Decimal("0")
        return v


class UserOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    nom: str
    prenom: str = ""
    role: str
    adresse: str = ""  # coordonnées du copropriétaire (Réglages → Mes informations)
    telephone: str = ""
    two_factor_enabled: bool = False  # propriété du modèle User (totp_enabled)
    theme: str = "system"  # light | dark | system
    # Notifications officielles par voie postale (LRAR), à la demande du copropriétaire (art. 42-1).
    notification_postale: bool = False
    notification_postale_depuis: Optional[date] = None
    # Connexions (Réglages → Sécurité) : dernière connexion, dernier échec, blocage en cours.
    last_login_at: Optional[datetime] = None
    dernier_echec_at: Optional[datetime] = None
    bloque: str = ""                       # "" | temporaire | definitif (propriété du modèle User)
    bloque_jusqua: Optional[datetime] = None
    # Invitation d'accès (services/invitations_acces.py) : jamais connecté, dernière invitation.
    jamais_connecte: bool = False
    derniere_invitation: Optional[datetime] = None

    @field_validator("prenom", "adresse", "telephone", mode="before")
    @classmethod
    def _colonnes_none(cls, v):
        """Colonnes ajoutées par ALTER TABLE : NULL sur les lignes existantes."""
        return "" if v is None else v

    @field_validator("theme", mode="before")
    @classmethod
    def _theme_none(cls, v):
        """Colonne ajoutée par ALTER TABLE : NULL sur les lignes existantes."""
        return "system" if v is None else v


class ThemeIn(BaseModel):
    theme: str

    @field_validator("theme")
    @classmethod
    def _theme_valide(cls, v):
        if v not in ("light", "dark", "system"):
            raise ValueError("thème invalide (light | dark | system)")
        return v


class UserCreate(BaseModel):
    email: str
    # Facultatif : sans mot de passe, le compte s'active par une invitation d'accès (services/invitations_acces.py).
    password: Optional[str] = None
    nom: str
    prenom: str = ""
    role: str = "membre"
    adresse: str = ""
    telephone: str = ""

    @field_validator("email")
    @classmethod
    def _email_ok(cls, v):
        return _valider_email(v)

    @field_validator("role")
    @classmethod
    def _role_ok(cls, v):
        return _valider_role(v)

    @field_validator("nom")
    @classmethod
    def _nom_ok(cls, v):
        v = (v or "").strip()
        if not v:
            raise ValueError("le nom est requis")
        return v

    @field_validator("password")
    @classmethod
    def _mdp_ok(cls, v):
        if v in (None, ""):
            return None
        if len(v) < 6:
            raise ValueError("mot de passe trop court (6 caractères minimum)")
        return v


class ActivationIn(BaseModel):
    """Activation d'un compte invité : le jeton du lien et le mot de passe choisi."""
    jeton: str
    mot_de_passe: str

    @field_validator("mot_de_passe")
    @classmethod
    def _mdp_ok(cls, v):
        if len(v or "") < 8:
            raise ValueError("Choisissez un mot de passe d'au moins 8 caractères")
        return v


class UserUpdate(BaseModel):
    """Édition d'une fiche de compte (Réglages → Comptes utilisateurs)."""
    email: str
    nom: str
    prenom: str = ""
    role: str = "membre"
    adresse: str = ""
    telephone: str = ""
    # Nouveau mot de passe facultatif : absent/vide = mot de passe conservé.
    password: Optional[str] = None

    @field_validator("email")
    @classmethod
    def _email_ok(cls, v):
        return _valider_email(v)

    @field_validator("role")
    @classmethod
    def _role_ok(cls, v):
        return _valider_role(v)

    @field_validator("nom")
    @classmethod
    def _nom_ok(cls, v):
        v = (v or "").strip()
        if not v:
            raise ValueError("le nom est requis")
        return v

    @field_validator("password")
    @classmethod
    def _mdp_ok(cls, v):
        if v is None or not v.strip():
            return None  # laisser vide = conserver le mot de passe actuel
        if len(v) < 6:
            raise ValueError("mot de passe trop court (6 caractères minimum)")
        return v


# ---------- Copropriete ----------
class CoproOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    nom: str
    adresse: str = ""
    ville: str = ""
    code_postal: str = ""
    annee_construction: Optional[int] = None
    regles_pays: str = "FR"
    devise: str = "EUR"
    fonds_travaux_actif: bool = True
    fonds_travaux_taux_pct: float = 5.0
    fonds_travaux_depuis: Optional[int] = None
    fonds_travaux_compte: str = ""
    compte_bancaire_separe: str = ""
    # Comptes bancaires (tâche 153) : titulaire, banque, BIC et compte du fonds de travaux.
    compte_syndicat_titulaire: str = ""
    compte_syndicat_banque: str = ""
    compte_syndicat_bic: str = ""
    fonds_travaux_titulaire: str = ""
    fonds_travaux_banque: str = ""
    fonds_travaux_iban: str = ""
    fonds_travaux_bic: str = ""
    fonds_travaux_type: str = ""
    fonds_travaux_versement: str = ""
    compte_bancaire_modifie_le: Optional[datetime] = None
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    # smtp_password volontairement absent : le secret ne sort jamais du backend
    # (chiffré en base : core.crypto.TexteChiffre)
    email_expediteur: str = ""
    frontend_url: str = ""
    jitsi_url: str = ""
    relance_auto: bool = False
    relance_frequence: str = "hebdo"
    relance_jour: int = 1
    relance_heure: str = "09:00"
    relance_minimum: float = 0.0
    taux_legal_retard: float = 0.0  # intérêts de retard de recouvrement (%)
    transparence_comptes: str = "prive"   # "prive" (défaut) | "partage" (tâche 150)
    # Appels de provisions (tâche 151) : échéance le jour réglé du mois (1-28), émission le 1er du
    # mois `appel_mois_avance` mois avant le début de période (0-3, défaut 1), nombre d'appels par an.
    appel_jour_echeance: int = 5
    appel_mois_avance: int = 1
    appel_nb_defaut: int = 4

    @field_validator("appel_jour_echeance", "appel_mois_avance", "appel_nb_defaut", mode="before")
    @classmethod
    def _appels_defauts(cls, v, info):
        """Colonnes ajoutées par ALTER TABLE : NULL sur les lignes existantes."""
        if v is None:
            return {"appel_jour_echeance": 5, "appel_mois_avance": 1,
                    "appel_nb_defaut": 4}[info.field_name]
        return v

    @field_validator("transparence_comptes", mode="before")
    @classmethod
    def _transparence_jamais_none(cls, v):
        return v or "prive"

    @field_validator("taux_legal_retard", mode="before")
    @classmethod
    def _taux_none(cls, v):
        """Colonne ajoutée par ALTER TABLE : NULL sur les lignes existantes."""
        return 0.0 if v is None else v

    @field_validator("*", mode="before")
    @classmethod
    def _textes_jamais_none(cls, v, info):
        """Tous les champs TEXTE de la lecture : un NULL en base est lu comme chaîne vide
        (validateur générique : tout champ dont l'annotation est `str`, jamais une liste à tenir
        à jour). Sans lui, un seul NULL (colonne ajoutée par migration, PUT avec null) faisait
        échouer la sérialisation (ResponseValidationError → 500 sur /api/copro et toute la page
        Réglages). Lecture tolérante uniquement : l'écriture reste stricte (PUT /api/copro :
        IBAN clé mod 97, BIC, 422)."""
        if v is None:
            champ = cls.model_fields.get(info.field_name)
            if champ is not None and champ.annotation is str:
                return ""
        return v
    totp_policy: str = "off"  # double authentification : off | syndic | all

    @field_validator("totp_policy", mode="before")
    @classmethod
    def _totp_policy_jamais_none(cls, v):
        # Copropriétés créées avant la 2FA : NULL en base (NULL ≡ « off ») —
        # ne jamais renvoyer None (ResponseValidationError → 500 sur /api/copro).
        return v or "off"

    # Connexions : historique complet, blocage après des échecs d'affilée (services/connexions.py).
    connexions_historique: bool = False
    verrouillage_actif: bool = False
    verrouillage_seuil: int = 5
    verrouillage_minutes: int = 15
    verrouillage_seuil_definitif: int = 10
    verrouillage_avec_2fa: bool = False

    notes: str = ""


class CoproCreate(BaseModel):
    """Création d'une nouvelle copropriété (multi-copro)."""
    nom: str
    adresse: str = ""
    ville: str = ""
    code_postal: str = ""
    annee_construction: Optional[int] = None


class CoproUpdate(BaseModel):
    nom: Optional[str] = None
    adresse: Optional[str] = None
    ville: Optional[str] = None
    code_postal: Optional[str] = None
    annee_construction: Optional[int] = None
    fonds_travaux_actif: Optional[bool] = None
    fonds_travaux_taux_pct: Optional[Taux] = None
    fonds_travaux_depuis: Optional[int] = None
    fonds_travaux_compte: Optional[str] = None
    compte_bancaire_separe: Optional[str] = None
    compte_syndicat_titulaire: Optional[str] = None
    compte_syndicat_banque: Optional[str] = None
    compte_syndicat_bic: Optional[str] = None
    fonds_travaux_titulaire: Optional[str] = None
    fonds_travaux_banque: Optional[str] = None
    fonds_travaux_iban: Optional[str] = None
    fonds_travaux_bic: Optional[str] = None
    fonds_travaux_type: Optional[str] = None
    fonds_travaux_versement: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    email_expediteur: Optional[str] = None
    frontend_url: Optional[str] = None
    relance_auto: Optional[bool] = None
    relance_frequence: Optional[str] = None
    relance_jour: Optional[int] = None
    relance_heure: Optional[str] = None
    relance_minimum: Optional[Montant] = None
    taux_legal_retard: Optional[Taux] = None
    totp_policy: Optional[str] = None
    connexions_historique: Optional[bool] = None
    verrouillage_actif: Optional[bool] = None
    verrouillage_seuil: Optional[int] = Field(None, ge=1, le=100)
    verrouillage_minutes: Optional[int] = Field(None, ge=1, le=1440)
    verrouillage_seuil_definitif: Optional[int] = Field(None, ge=0, le=1000)   # 0 : jamais
    verrouillage_avec_2fa: Optional[bool] = None
    transparence_comptes: Optional[str] = None
    appel_jour_echeance: Optional[int] = Field(None, ge=1, le=28)
    appel_mois_avance: Optional[int] = Field(None, ge=0, le=3)
    appel_nb_defaut: Optional[int] = None   # 1, 2, 4 ou 12 (validé ci-dessous)
    notes: Optional[str] = None
    # Serveur Jitsi des réunions en ligne : https://…, ou vide (serveur de l'instance).
    jitsi_url: Optional[str] = None

    @field_validator("jitsi_url")
    @classmethod
    def _jitsi_ok(cls, v):
        if v is None:
            return v
        v = v.strip().rstrip("/")
        if v and (not v.startswith("https://") or len(v) > 200 or any(c.isspace() for c in v) or v == "https:/"):
            raise ValueError("Serveur Jitsi : une adresse https:// (200 caractères au plus), ou rien")
        return v

    @field_validator("totp_policy")
    @classmethod
    def _valider_totp_policy(cls, v):
        if v is not None and v not in ("off", "syndic", "all"):
            raise ValueError("politique 2FA invalide (off | syndic | all)")
        return v

    @field_validator("appel_nb_defaut")
    @classmethod
    def _valider_nb_appels_defaut(cls, v):
        if v is not None and v not in (1, 2, 4, 12):
            raise ValueError("Nombre d'appels par an par défaut : 1, 2, 4 ou 12.")
        return v


class TresorerieOut(BaseModel):
    """Comptes de la copropriété — lecture seule (Réglages → Trésorerie).

    Le copropriétaire VOIT le compte bancaire séparé du syndicat et le compte
    dédié du fonds de travaux, avec les montants portés au crédit selon la
    comptabilité (encaissements − dépenses). La modification reste au syndic
    (PUT /api/copro)."""
    compte_bancaire_separe: str = ""
    solde_compte: float = 0.0  # encaissements − dépenses (hors fonds de travaux)
    fonds_travaux_actif: bool = True
    fonds_travaux_compte: str = ""
    fonds_travaux_taux_pct: float = 5.0
    fonds_travaux_solde: float = 0.0  # encaissements − dépenses du fonds de travaux
    # Comptes bancaires (tâche 153) : visibles des copropriétaires (ils doivent payer), modifiables
    # par le syndic seulement (PUT /api/copro). `fonds_travaux_versement` = mode effectif.
    compte_syndicat_titulaire: str = ""
    compte_syndicat_banque: str = ""
    compte_syndicat_bic: str = ""
    fonds_travaux_titulaire: str = ""
    fonds_travaux_banque: str = ""
    fonds_travaux_iban: str = ""
    fonds_travaux_bic: str = ""
    fonds_travaux_type: str = ""
    fonds_travaux_type_label: str = ""
    fonds_travaux_versement: str = ""
    compte_bancaire_modifie_le: Optional[datetime] = None

    @field_validator("compte_bancaire_separe", "compte_syndicat_titulaire", "compte_syndicat_banque",
                     "compte_syndicat_bic", "fonds_travaux_titulaire", "fonds_travaux_banque",
                     "fonds_travaux_iban", "fonds_travaux_bic", "fonds_travaux_type",
                     "fonds_travaux_type_label", "fonds_travaux_versement", "fonds_travaux_compte",
                     mode="before")
    @classmethod
    def _textes_bancaires_jamais_none(cls, v):
        """Même garde que CoproOut : une valeur NULL ne doit jamais produire un 500 de lecture."""
        return "" if v is None else v


# ---------- Profil (auto-édition du copropriétaire) ----------
class ProfilIn(BaseModel):
    """Réglages → « Mes informations » : chacun modifie ses propres
    coordonnées (prénom, nom, email de connexion, adresse, téléphone)."""
    prenom: str = ""
    nom: str
    email: str
    adresse: str = ""
    telephone: str = ""

    @field_validator("email")
    @classmethod
    def _email_ok(cls, v):
        return _valider_email(v)

    @field_validator("nom")
    @classmethod
    def _nom_ok(cls, v):
        v = (v or "").strip()
        if not v:
            raise ValueError("le nom est requis")
        return v

    @field_validator("adresse", "telephone", mode="before")
    @classmethod
    def _none_vide(cls, v):
        return "" if v is None else v


# ---------- Lots ----------
def _type_lot(v: str) -> str:
    # Le type décide du régime « petite copropriété » (art. 41-8) : liste fermée à la saisie.
    if v not in TYPES_LOT:
        raise ValueError("type de lot invalide (" + " | ".join(TYPES_LOT) + ")")
    return v


TypeLot = Annotated[str, AfterValidator(_type_lot)]


class LotIn(BaseModel):
    numero: str
    designation: str = ""
    type: TypeLot = "appartement"
    tantiemes: int = 0
    surface_m2: Optional[Surface] = None
    # Propriétaire = un COMPTE UTILISATEUR de la copropriété (modèle « zéro fiche »).
    proprietaire_id: Optional[int] = None
    # "" = non renseigné | "occupant" (le propriétaire occupe son logement)
    # | "loue" | "vacant" — jamais de nom de locataire (RGPD).
    statut_occupation: str = ""
    notes: str = ""
    # Lot non séparable : rattaché à ce lot principal (cave, garage…). None = lot séparé.
    lot_principal_id: Optional[int] = None

    @field_validator("statut_occupation")
    @classmethod
    def _statut_ok(cls, v):
        if v not in ("", "occupant", "loue", "vacant"):
            raise ValueError("statut d'occupation invalide ('' | occupant | loue | vacant)")
        return v


class LotOut(LotIn, SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    # Sortie : un type saisi avant le contrôle reste lisible.
    type: str = "appartement"
    # Sortie : pas les contrôles de saisie (une donnée ancienne ne doit pas bloquer la lecture).
    surface_m2: Annotated[Optional[float], BeforeValidator(_surface_lue)] = None
    # Enrichissements (GET/POST/PUT renseignés par _lots_out) :
    proprietaire_nom: str = ""  # « Prénom Nom » du compte propriétaire
    proprietaire_occupant: bool = False  # DÉRIVÉ : statut_occupation == "occupant"


class ProprietaireOut(SortieToleree):
    """Compte propriétaire (vue publique : nom pour les états de soldes)."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    prenom: str = ""
    nom: str = ""


class OccupationIn(BaseModel):
    """Occupation d'un lot déclarée par son propriétaire (ou le syndic)."""
    statut_occupation: str = ""

    @field_validator("statut_occupation")
    @classmethod
    def _statut_ok(cls, v):
        if v not in ("", "occupant", "loue", "vacant"):
            raise ValueError("statut d'occupation invalide ('' | occupant | loue | vacant)")
        return v


class LotSolde(BaseModel):
    lot: LotOut
    proprietaire: Optional[ProprietaireOut] = None
    total_appels: float = 0.0
    total_appels_fonds: float = 0.0
    total_encaisse: float = 0.0
    solde: float = 0.0


# ---------- Exercices / budget ----------
class ExerciceIn(BaseModel):
    annee: int
    cloture: bool = False
    # Date de l'AG qui a approuvé les comptes (None = non approuvés). Contrôles dans la route.
    comptes_approuves_le: Optional[date] = None
    # Cotisation au fonds de travaux votée pour cet exercice (€/an) ; NULL : taux × budget voté.
    fonds_travaux_montant: Optional[Montant] = None


class BudgetLineIn(BaseModel):
    libelle: str
    montant: Montant = Decimal("0.00")
    type_repartition: str = "generale"
    cle_id: Optional[int] = None          # clé de répartition (charges spéciales) ; None : charges générales
    categorie: str = "charges"            # groupe de charges (annexes comptables) : energie | entretien | assurance | charges | autre


class BudgetLineOut(BudgetLineIn, SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    montant: float = 0.0          # sortie : nombre JSON (un Decimal sortirait en texte)


class ExerciceOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    annee: int
    cloture: bool = False
    comptes_approuves_le: Optional[date] = None
    fonds_travaux_montant: Optional[float] = None   # cotisation votée pour l'exercice (€/an) ; None : taux
    approbation_ag: bool = False      # approbation issue d'une résolution adoptée (sinon : date saisie à la main)
    budget_total: float = 0.0


# ---------- Appels de fonds ----------
class GenerationAppelsIn(BaseModel):
    # None : le nombre réglé pour la copropriété (appel_nb_defaut : 1, 2, 4 ou 12, défaut 4).
    nb_appels: Optional[int] = None


class AppelIn(BaseModel):
    libelle: str
    date_emission: date
    date_echeance: Optional[date] = None
    montant_total: Montant = Decimal("0.00")
    inclut_fonds_travaux: bool = False
    cle_id: Optional[int] = None          # appel sur une seule clé ; None : réparti comme le budget
    # « provisions » (budget) ou « travaux » (hors budget : tantièmes généraux ou clé, sans fonds de travaux).
    nature: Literal["provisions", "travaux"] = "provisions"


class AppelPartModifIn(BaseModel):
    lot_id: int
    montant_charges: Montant = Decimal("0.00")
    montant_fonds_travaux: Montant = Decimal("0.00")


class AppelModifIn(BaseModel):
    libelle: str
    date_emission: date
    date_echeance: Optional[date] = None
    montant_total: Montant
    # Ajustement manuel : répartition complète par lot ; la somme des parts doit égaler le total
    # et celle du fonds de travaux la part proportionnelle attendue.
    parts: Optional[List[AppelPartModifIn]] = None


class AppelLotOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    lot_id: int
    lot_numero: str = ""
    # Ensemble (lot principal + annexes, services/ensembles.py) : lot principal de rattachement
    # (null si le lot est lui-même le principal ou un lot seul), son numéro, et le nom du
    # propriétaire de l'ensemble (celui du lot principal).
    lot_principal_id: Optional[int] = None
    lot_principal_numero: str = ""
    proprietaire_nom: str = ""
    montant_charges: float = 0.0
    montant_fonds_travaux: float = 0.0


class AppelOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    exercice_id: int
    libelle: str
    date_emission: date
    date_echeance: Optional[date] = None
    montant_total: Optional[float] = None
    inclut_fonds_travaux: bool = False
    fonds_travaux_montant: Optional[float] = None
    cle_id: Optional[int] = None
    nature: str = "provisions"
    paye: bool = False
    nb_mouvements: int = 0
    parts: List[AppelLotOut] = []
    avertissement: Optional[str] = None   # appel manuel au libellé « budget » : ne remplace pas le budget


# ---------- Régularisation des charges (décret n° 67-223, art. 6-2, 3°) ----------
class RegularisationIn(BaseModel):
    date_echeance: date


class RegularisationLigne(BaseModel):
    """Une ligne par ensemble (lot principal + annexes non séparables), ou par lot seul."""
    lot_id: int
    lot_numero: str
    libelle: str = ""                  # « Lot 1 » ou « Lot 1 (avec lot 12) »
    annexes: List[str] = []
    provisions: float
    charges_reelles: float
    ecart: float          # > 0 : complément dû ; < 0 : trop-perçu crédité


class RegularisationOut(BaseModel):
    exercice_id: int
    annee: int
    approuve: bool
    comptes_approuves_le: Optional[date] = None
    appel_id: Optional[int] = None
    lignes: List[RegularisationLigne] = []
    total_provisions: float = 0.0
    total_charges_reelles: float = 0.0
    total_ecart: float = 0.0


# ---------- Reprise de l'historique (états au 31/12) ----------
class EtatRepriseLigneIn(BaseModel):
    lot_id: int
    proprietaire_id: Optional[int] = None     # défaut : propriétaire actuel du lot
    exercice_origine: int
    montant_charges: Montant = Decimal("0.00")        # négatif = crédit
    montant_fonds_travaux: Montant = Decimal("0.00")


class EtatRepriseIn(BaseModel):
    date: date
    commentaire: str = ""
    lignes: List[EtatRepriseLigneIn] = []
    # Soldes bancaires à cette date (facultatifs) : compte du syndicat, compte du fonds de travaux.
    solde_banque: Optional[Montant] = None
    solde_banque_fonds: Optional[Montant] = None


class EtatRepriseLigneOut(BaseModel):
    id: int
    lot_id: int
    lot_numero: str
    proprietaire_id: Optional[int] = None
    exercice_origine: int
    montant_charges: float
    montant_fonds_travaux: float


class ControleLigne(BaseModel):
    """Une ligne par ensemble (lot principal + annexes non séparables), ou par lot seul."""
    lot_id: int
    lot_numero: str
    libelle: str = ""                  # « Lot 1 » ou « Lot 1 (avec lot 12) »
    annexes: List[str] = []            # numéros des lots annexes rattachés
    attendu: float
    calcule: float
    ecart: float


class ControleOut(BaseModel):
    date: date
    depart: date
    ok: bool
    ecart_total: float
    lignes: List[ControleLigne] = []


class SoldesBanqueIn(BaseModel):
    """Soldes bancaires d'un état, modifiables même validé (ils ne touchent pas aux soldes des lots)."""
    solde_banque: Optional[Montant] = None
    solde_banque_fonds: Optional[Montant] = None


class SoldeBancaireIn(SoldesBanqueIn):
    """Relevé bancaire au 31 décembre, saisi depuis le tableau des soldes au 1er janvier."""
    date: date


class ControleBanque(BaseModel):
    """Solde de départ + encaissements − dépenses saisis entre deux états, comparé à la banque."""
    compte: str                     # syndicat | fonds_travaux
    depart: date
    date: date
    solde_depart: float
    encaissements: float
    depenses: float
    calcule: float
    saisi: float
    ecart: float                    # saisi − calculé (négatif : opération de sortie oubliée ?)
    ok: bool


class EtatRepriseOut(BaseModel):
    id: int
    date: date
    valide: bool
    valide_le: Optional[datetime] = None
    role: str                       # brouillon | base | point_de_controle
    commentaire: str = ""
    total_charges: float = 0.0
    total_fonds_travaux: float = 0.0
    nb_lignes: int = 0
    controle_ok: Optional[bool] = None   # None : aucun contrôle (base seule, ou premier état)
    solde_banque: Optional[float] = None
    solde_banque_fonds: Optional[float] = None
    banque_ok: Optional[bool] = None     # écart bancaire : avertissement, ne bloque pas la validation


class EtatRepriseDetail(EtatRepriseOut):
    lignes: List[EtatRepriseLigneOut] = []
    controles: List[ControleOut] = []
    controles_banque: List[ControleBanque] = []


_Date = date   # le champ « date » ci-dessous masquerait le type dans la classe


class ImportRepriseIn(BaseModel):
    type: str                      # etat | appels | paiements
    contenu: str                   # texte du fichier CSV
    simuler: bool = True
    date: Optional[_Date] = None   # état : 31 décembre

    @field_validator("contenu")
    @classmethod
    def _taille(cls, v: str) -> str:
        if len(v) > 2_000_000:
            raise ValueError("Fichier trop volumineux (2 Mo au plus).")
        return v


class ImportErreur(BaseModel):
    ligne: int
    message: str


class ImportRepriseOut(BaseModel):
    simulation: bool
    type: str
    resume: dict
    erreurs: List[ImportErreur] = []
    etat_id: Optional[int] = None


# ---------- Paiement d'un copropriétaire pour tous ses lots ----------
class PaiementPart(BaseModel):
    lot_id: int
    montant: Montant = Decimal("0.00")            # part charges
    montant_travaux: Montant = Decimal("0.00")    # part fonds de travaux


class PaiementIn(BaseModel):
    proprietaire_id: int
    date: _Date
    montant: Montant
    libelle: str = "Virement"
    repartition: List[PaiementPart]
    # Lettrage facultatif : appel sur lequel imputer le paiement en priorité.
    appel_id: Optional[int] = None


class RepartitionLot(BaseModel):
    lot_id: int
    lot_numero: str
    du: float
    du_charges: float = 0.0
    du_travaux: float = 0.0
    propose: float
    propose_charges: float = 0.0
    propose_travaux: float = 0.0


class RepartitionOut(BaseModel):
    proprietaire_id: int
    montant: float
    excedent: float
    lots: List[RepartitionLot]


# ---------- Mouvements ----------
class MouvementIn(BaseModel):
    date: date
    libelle: str
    type: str  # encaissement | depense
    categorie: str = "autre"
    montant: Montant = Decimal("0.00")
    lot_id: Optional[int] = None
    appel_id: Optional[int] = None
    # Modification seulement : déplacer le mouvement vers un autre exercice (None = inchangé).
    exercice_id: Optional[int] = None
    contrat_id: Optional[int] = None     # contrat rattaché
    document_id: Optional[int] = None    # facture (document) rattachée
    # Avances (services/avances.py) : dépense payée par cette personne, remboursement (catégorie « avance »)
    # ou déduction de ses charges (encaissement sur son lot).
    avance_par_id: Optional[int] = None
    # Facture à payer (services/factures.py) : pas encore réglée, échéance facultative.
    a_payer: bool = False
    echeance: Optional[date] = None
    cle_id: Optional[int] = None          # dépense commune : clé de répartition ; None : charges générales
    # Part récupérable sur le locataire (0 à 100 %) ; None : taux de la catégorie (services/charges_recuperables.py).
    recuperable_pct: Optional[float] = None

    @field_validator("recuperable_pct")
    @classmethod
    def _pct(cls, v):
        if v is not None and not 0 <= v <= 100:
            raise ValueError("La part récupérable est un pourcentage entre 0 et 100")
        return v


class TransfertFondsTravauxIn(BaseModel):
    """Virement interne : compte du syndicat → compte du fonds de travaux (choix b, tâche 153)."""
    date: date
    montant: Montant
    exercice_id: Optional[int] = None   # None : exercice de l'année de la date, sinon le dernier
    libelle: Optional[str] = None


class ReclasserIn(BaseModel):
    simuler: bool = True


class SauvegardeExportIn(BaseModel):
    """Options de la sauvegarde. Données personnelles et fichiers : seulement avec un mot de passe."""
    mot_de_passe: str = ""
    donnees_personnelles: bool = False
    fichiers: bool = False


class CompteACompleterIn(BaseModel):
    """Informations personnelles d'un compte « Compte N » (sauvegarde importée sans elles)."""
    email: str
    nom: str
    prenom: str = ""
    telephone: str = ""
    adresse: str = ""
    password: Optional[str] = None      # facultatif : sinon à définir plus tard (Utilisateurs)

    @field_validator("email")
    @classmethod
    def _email_ok(cls, v):
        return _valider_email(v)

    @field_validator("nom")
    @classmethod
    def _nom_ok(cls, v):
        v = (v or "").strip()
        if not v:
            raise ValueError("le nom est requis")
        return v

    @field_validator("password")
    @classmethod
    def _mdp_ok(cls, v):
        if v and len(v) < 6:
            raise ValueError("mot de passe trop court (6 caractères minimum)")
        return v or None


class MouvementsGroupeIn(BaseModel):
    """Modification groupée : seuls les champs présents dans la requête changent (contrat_id null = délier)."""
    ids: List[int]
    exercice_id: Optional[int] = None
    type: Optional[str] = None
    categorie: Optional[str] = None
    contrat_id: Optional[int] = None


class MouvementOut(MouvementIn, SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    montant: float = 0.0          # sortie : nombre JSON
    piece_path: Optional[str] = None
    hors_banque: bool = False     # n'est pas passé par le compte de la copropriété (avance, déduction)
    paye_le: Optional[date] = None   # facture réglée après sa date : date du paiement
    cle_nom: str = ""                # nom de la clé de répartition (« » : charges générales)
    avance_par_nom: str = ""
    appel_libelle: str = ""          # libellé de l'appel sur lequel le paiement est lettré


# ---------- Etat daté / récap ----------
class EtatDateLot(BaseModel):
    lot: LotOut
    appels_charges: float = 0.0
    appels_fonds: float = 0.0
    encaisse: float = 0.0
    solde: float = 0.0


class EnsembleSolde(BaseModel):
    """Lots non séparables : lot principal + annexes, totaux additionnés."""
    lot: LotOut
    annexes: List[LotOut] = []
    appels_charges: float = 0.0
    appels_fonds: float = 0.0
    encaisse: float = 0.0
    solde: float = 0.0
    # Sommes pas encore appelées (services/regularisation.en_attente) : estimation.
    estime_charges: float = 0.0          # charges et travaux non appelés
    estime_fonds_travaux: float = 0.0    # cotisations au fonds de travaux non appelées
    solde_estime: float = 0.0            # solde + les deux


class ExerciceARegulariser(BaseModel):
    """Exercice dont des sommes (charges, travaux, fonds de travaux) ne sont pas encore appelées aux lots."""
    exercice_id: int
    annee: int
    cloture: bool
    approuve: bool
    regularise: bool = False
    charges_reelles: float
    travaux: float = 0.0
    provisions: float                    # parts « charges » appelées (régularisation comprise)
    ecart: float                         # charges réelles + travaux − provisions
    fonds_travaux_du: float = 0.0
    fonds_travaux_appele: float = 0.0
    fonds_travaux_manquant: float = 0.0


class ChargeCategorie(BaseModel):
    categorie: str
    libelle: str
    total: float = 0.0
    recuperable: float = 0.0
    non_recuperable: float = 0.0


class ChargeDepense(BaseModel):
    date: date
    libelle: str
    categorie: str
    taux: float = 0.0
    total_depense: float = 0.0
    quote_part: float = 0.0
    recuperable: float = 0.0


class ChargesCoproprietaire(BaseModel):
    personne_id: Optional[int] = None
    nom: str
    lots: List[str] = []
    categories: List[ChargeCategorie] = []
    depenses: List[ChargeDepense] = []
    total: float = 0.0
    recuperable: float = 0.0
    non_recuperable: float = 0.0


class ChargesRecuperablesOut(BaseModel):
    """Charges récupérables sur le locataire, par copropriétaire, pour un exercice (décret n° 87-713)."""
    annee: int
    annees: List[int] = []
    lignes: List[ChargesCoproprietaire] = []


class CompteAnnee(BaseModel):
    """Compte d'un copropriétaire sur un exercice (services/comptes_par_annee.py)."""
    annee: int
    appele: float = 0.0        # débit
    paye: float = 0.0          # crédit
    solde: float = 0.0         # appelé − payé : > 0 dette, < 0 crédit
    non_appele: float = 0.0    # charges, travaux et fonds de travaux pas encore appelés (estimation)
    estime: float = 0.0        # solde + non appelé


class CompteCoproprietaire(BaseModel):
    personne_id: Optional[int] = None
    nom: str
    lots: List[str] = []
    annees: List[CompteAnnee] = []


class ComptesParAnneeOut(BaseModel):
    annees: List[int] = []
    lignes: List[CompteCoproprietaire] = []


class RecapOut(BaseModel):
    exercice_id: int
    annee: int
    budget_previsionnel: float = 0.0
    encaisse: Optional[float] = 0.0      # None pour un copropriétaire : total des paiements de tous les lots
    depense: float = 0.0
    solde_caisse: float = 0.0
    # Trésorerie actuelle (solde de la base de l'historique + mouvements depuis), par compte.
    tresorerie_syndicat: float = 0.0
    tresorerie_fonds_travaux: float = 0.0
    tresorerie_depuis: Optional[date] = None   # solde bancaire de départ (base de l'historique)
    fonds_travaux_encaisse: Optional[float] = 0.0   # None pour un copropriétaire, comme `encaisse`
    appels_en_cours: int = 0
    lots: List[EtatDateLot] = []
    ensembles: List[EnsembleSolde] = []   # une entrée par ensemble (lot séparé ou lot principal + annexes)
    nb_lots: int = 0
    # Art. 41-8 : ≤ 5 lots de logements, bureaux ou commerces, OU budget prévisionnel moyen
    # < 15 000 € sur 3 exercices consécutifs (None = moins de 3 exercices consécutifs budgétés).
    regime_petite_copro: bool = False
    nb_lots_principaux: int = 0
    budget_moyen_3_exercices: Optional[float] = None
    # Exercices pas encore régularisés : les soldes ci-dessus ne comptent pas leurs charges réelles.
    a_regulariser: List[ExerciceARegulariser] = []


# ---------- AG / résolutions ----------
def _minutes(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return h * 60 + m


class PropositionIn(BaseModel):
    """Plage proposée par le syndic : bornes libres à la minute (16h30 accepté)."""
    date: date
    heure_debut: str
    heure_fin: str

    @field_validator("heure_debut", "heure_fin")
    @classmethod
    def _heure_ok(cls, v):
        v = (v or "").strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("Heure attendue au format HH:MM")
        return v

    @model_validator(mode="after")
    def _plage_ok(self):
        debut, fin = _minutes(self.heure_debut), _minutes(self.heure_fin)
        if fin <= debut:
            raise ValueError("La fin de la plage doit être après son début")
        return self


DUREE_ESTIMEE_POSITIVE = "La durée estimée de l'AG doit être positive (en minutes)"


class SondageIn(BaseModel):
    date_limite: datetime
    duree_minutes: int = 60
    propositions: List[PropositionIn]

    @field_validator("propositions")
    @classmethod
    def _au_moins_une(cls, v):
        if not v:
            raise ValueError("Proposez au moins une plage horaire")
        return v

    @field_validator("duree_minutes")
    @classmethod
    def _duree_positive(cls, v):
        if v <= 0:
            raise ValueError(DUREE_ESTIMEE_POSITIVE)
        return v

    @model_validator(mode="after")
    def _plages_assez_longues(self):
        for p in self.propositions:
            if _minutes(p.heure_fin) - _minutes(p.heure_debut) < self.duree_minutes:
                raise ValueError("La plage doit être au moins aussi longue que la durée estimée de l'AG")
        return self


class SondageResumeOut(BaseModel):
    id: int
    date_limite: datetime
    statut: str = "ouvert"
    duree_minutes: int = 60
    debut_retenu: Optional[datetime] = None
    hors_sondage: bool = False     # date fixée hors sondage (tâche 125)


class SondageDebutOut(BaseModel):
    """Début d'AG possible : personnes et tantièmes disponibles pour la durée estimée."""
    debut: datetime
    fin: datetime
    nb_disponibles: int = 0
    tantiemes_disponibles: int = 0
    meilleur: bool = False


class IntervalleOut(BaseModel):
    debut: datetime
    fin: datetime


class SondagePropositionOut(BaseModel):
    id: int
    date: date
    heure_debut: str
    heure_fin: str
    debuts: List[SondageDebutOut] = []
    mes_intervalles: List[IntervalleOut] = []


class SondageOut(BaseModel):
    id: int
    ag_id: int
    date_limite: datetime
    statut: str = "ouvert"
    duree_minutes: int = 60
    debut_retenu: Optional[datetime] = None
    hors_sondage: bool = False     # date fixée hors sondage (tâche 125)
    propositions: List[SondagePropositionOut] = []


class SondageEmailsOut(BaseModel):
    """Aperçu des e-mails du sondage : destinataires, sans adresse, cibles de la relance, derniers envois."""
    destinataires: int = 0
    sans_email: List[str] = []
    relance_cibles: int = 0
    dernier_envoi: Optional[datetime] = None
    derniere_relance: Optional[datetime] = None
    relance_auto_prevue: Optional[datetime] = None     # date limite − 48 h (None : déjà partie, ou plus possible)
    relance_auto_envoyee: Optional[datetime] = None


class IntervalleIn(BaseModel):
    debut: str
    fin: str

    @field_validator("debut", "fin")
    @classmethod
    def _heure_ok(cls, v):
        v = (v or "").strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("Heure attendue au format HH:MM")
        return v


class PropositionDispoIn(BaseModel):
    proposition_id: int
    intervalles: List[IntervalleIn] = []


class DisposIn(BaseModel):
    propositions: List[PropositionDispoIn] = []


class ValidationDebutIn(BaseModel):
    proposition_id: int
    debut: datetime


class DateLimiteIn(BaseModel):
    date_limite: datetime


class DateFixeIn(BaseModel):
    """Date et heure de l'AG fixées hors sondage (tâche 125)."""
    debut: datetime


class DureeIn(BaseModel):
    duree_minutes: int

    @field_validator("duree_minutes")
    @classmethod
    def _duree_positive(cls, v):
        if v <= 0:
            raise ValueError(DUREE_ESTIMEE_POSITIVE)
        return v


class _AgChamps(BaseModel):
    """Champs communs à la création et à la modification d'une AG."""
    heure: str = ""
    type_ag: str = "annuelle"
    statut: str = "projet"
    lieu: str = ""
    notes: str = ""
    # Envoi automatique de l'E-MAIL D'INFORMATION N jours avant l'AG (0 = désactivé).
    # 0 ou au moins 21 : délai de convocation de l'art. 9 du décret n° 67-223.
    rappel_jours: int = DELAI_CONVOCATION_JOURS
    # Réunion en ligne : lien https de la visioconférence, ou vide.
    lien_visio: str = ""

    @field_validator("lien_visio")
    @classmethod
    def _lien_visio_ok(cls, v):
        v = (v or "").strip()
        if v and (not v.startswith("https://") or len(v) > 500 or any(c.isspace() for c in v)):
            raise ValueError("Lien de visioconférence : une adresse https:// (500 caractères au plus), ou rien")
        return v

    @field_validator("type_ag")
    @classmethod
    def _type_ag_ok(cls, v):
        if v not in TYPES_AG:
            raise ValueError("type d'assemblée invalide (" + " | ".join(TYPES_AG) + ")")
        return v

    @field_validator("rappel_jours")
    @classmethod
    def _rappel_legal(cls, v):
        if v != 0 and not DELAI_CONVOCATION_JOURS <= v <= 90:
            raise ValueError("Envoi automatique : 0 (désactivé) ou de 21 jours (délai légal de convocation, "
                             "art. 9 du décret n° 67-223) à 90 jours avant l'assemblée")
        return v


class AGIn(_AgChamps):
    date: Optional[DateType] = None
    mode_date: Literal["fixe", "sondage"] = "fixe"
    sondage: Optional[SondageIn] = None

    @model_validator(mode="after")
    def _mode_date_coherent(self):
        if self.mode_date == "fixe":
            if self.date is None:
                raise ValueError("Date obligatoire pour une AG à date fixe")
            if self.sondage is not None:
                raise ValueError("Un sondage de dates se crée avec le mode « sondage »")
        else:
            if self.date is not None:
                raise ValueError("AG en sondage : la date n'est pas encore fixée (validez un début ensuite)")
            if self.sondage is None:
                raise ValueError("Sondage de dates : indiquez la date limite et au moins une plage horaire")
        return self


class AGUpdateIn(_AgChamps):
    """Modification d'une AG : ni le mode de date ni le sondage ne se réécrivent par un PUT."""
    date: Optional[DateType] = None


class VoteIn(BaseModel):
    lot_id: int
    voix: str  # pour | contre | abstention | null


class ResolutionIn(BaseModel):
    numero: int = 1
    libelle: str
    texte: str = Field("", max_length=MAX_TEXTE_RESOLUTION)
    majorite: str = "art24"
    # autre | budget | approbation_comptes (budget et comptes : jamais en consultation écrite)
    nature: str = "autre"
    # Exercice approuvé : obligatoire pour « approbation_comptes », ignoré sinon.
    exercice_id: Optional[int] = None
    # Clé de répartition : seuls les copropriétaires concernés votent, avec ses millièmes (art. 24, dernier alinéa).
    cle_id: Optional[int] = None
    # Désignation du syndic / élection du conseil syndical : durée (36 mois au plus) et comptes désignés ;
    # adoptée, la résolution enregistre le mandat (services/mandats.py).
    mandat_mois: Optional[int] = None
    mandat_personnes: Optional[List[int]] = None

    @field_validator("texte", mode="before")
    @classmethod
    def _texte_longueur(cls, v):
        if isinstance(v, str) and len(v) > MAX_TEXTE_RESOLUTION:
            maximum = f"{MAX_TEXTE_RESOLUTION:,}".replace(",", " ")
            raise ValueError(f"Le texte détaillé est trop long : {len(v)} caractères, {maximum} au maximum.")
        return v

    @field_validator("nature")
    @classmethod
    def _nature_ok(cls, v):
        if v not in NATURES_RESOLUTION:
            raise ValueError("nature de résolution invalide (" + " | ".join(NATURES_RESOLUTION) + ")")
        return v


class ResolutionResult(BaseModel):
    statut: str
    pour: float = 0.0
    contre: float = 0.0
    abstention: float = 0.0
    total: float = 0.0
    quorum: float = 0.0
    regime_deux: bool = False
    detail: str = ""
    nb_membres: int = 0
    membres_pour: int = 0
    reduction_art22: Optional[Union[int, str]] = None
    second_vote_possible: Optional[str] = None


class VoteOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    lot_id: int
    voix: str


class ResolutionOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ag_id: int
    numero: int
    libelle: str
    texte: str = ""
    majorite: str = "art24"
    nature: str = "autre"
    exercice_id: Optional[int] = None
    statut: str = "a_voter"
    second_vote_de_id: Optional[int] = None
    amendee: bool = False
    cle_id: Optional[int] = None
    cle_nom: str = ""
    mandat_mois: Optional[int] = None
    mandat_personnes: Optional[List[int]] = None
    vote_en_ligne: str = ""               # "" | ouvert | clos (vote en direct pendant l'AG)
    votes: List[VoteOut] = []
    resultat: Optional[ResolutionResult] = None


class AGOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    date: Optional[DateType] = None      # NULL : date pas encore fixée (sondage en cours)
    heure: Optional[str] = ""
    type_ag: str = "annuelle"
    statut: str = "projet"
    mode_date: str = "fixe"              # fixe | sondage
    lieu: str = ""
    notes: str = ""
    rappel_jours: int = DELAI_CONVOCATION_JOURS
    convocation_envoyee: bool = False
    lien_visio: str = ""
    sondage: Optional[SondageResumeOut] = None
    resolutions: List[ResolutionOut] = []


# ---------- Invitations ----------
class InvitationOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    personne_nom: str = ""
    personne_email: str = ""
    date_envoi: datetime
    statut: str = "envoye"
    message: str = ""
    confirme_le: Optional[datetime] = None


class InvitationsResult(BaseModel):
    envoyes: int
    sans_email: int
    erreurs: List[str] = []


class InvitationsIn(BaseModel):
    """Corps facultatif du renvoi de l'information : les seuls destinataires visés."""
    personne_ids: List[int] | None = None


class DestinataireOut(BaseModel):
    """Copropriétaire destinataire possible de l'information (adresse actuelle)."""
    id: int
    nom: str
    email: str


# ---------- Relances d'impayés ----------
class RelanceLotOut(BaseModel):
    lot_id: int
    lot_numero: str = ""
    personne_id: Optional[int] = None
    personne_nom: str = ""
    personne_email: str = ""
    appels_charges: float = 0.0
    appels_fonds: float = 0.0
    encaisse: float = 0.0
    solde: float = 0.0


class RelanceEnvoiIn(BaseModel):
    lot_ids: List[int] = []


class RelanceOut(BaseModel):
    id: int
    lot_id: int
    lot_numero: str = ""
    personne_nom: str = ""
    personne_email: str = ""
    date_envoi: datetime
    statut: str = "envoye"
    montant_du: float = 0.0
    message: str = ""


# ---------- Contacts ----------
class ContactIn(BaseModel):
    nom: str
    type: str = "entreprise"
    categorie: str = "autres"
    telephone: str = ""
    email: str = ""
    adresse: str = ""
    site_web: str = ""
    notes: str = ""


class ContactOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    nom: str
    type: str = "entreprise"
    categorie: str = "autres"
    telephone: str = ""
    email: str = ""
    adresse: str = ""
    site_web: str = ""
    notes: str = ""


# ---------- Contrats ----------
class ContratIn(BaseModel):
    libelle: str
    type: str = "autres"
    reference: str = ""
    contact_id: Optional[int] = None
    date_debut: str = ""
    date_fin: str = ""
    montant: Montant = Decimal("0.00")
    periode: str = "annuel"
    renouvellement_auto: bool = False
    notes: str = ""


class ContratOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    libelle: str
    type: str = "autres"
    reference: str = ""
    contact_id: Optional[int] = None
    contact_nom: str = ""
    date_debut: str = ""
    date_fin: Optional[str] = ""
    montant: float = 0.0
    periode: str = "annuel"
    renouvellement_auto: bool = False
    notes: str = ""
    statut: str = "actif"  # actif, expire_bientot, expire
    jours_restants: Optional[int] = None
    nb_mouvements: int = 0          # mouvements rattachés (toutes années)
    depenses_annee: float = 0.0     # total des dépenses rattachées de l'année en cours


# ---------- Plan pluriannuel de travaux ----------
class TravauxIn(BaseModel):
    libelle: str
    categorie: str = "autres"
    annee: int
    montant: Montant = Decimal("0.00")
    statut: str = "planifie"
    notes: str = ""


class TravauxOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    libelle: str
    categorie: str = "autres"
    annee: int
    montant: float = 0.0
    statut: str = "planifie"
    notes: str = ""


# ---------- SMTP ----------
class SmtpConfigIn(BaseModel):
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    email_expediteur: Optional[str] = None
    frontend_url: Optional[str] = None


class SmtpTestIn(SmtpConfigIn):
    """Réglages testés + destinataire du message de test (« Envoyer le test à »)."""
    destinataire: Optional[str] = None


class SmtpTestResult(BaseModel):
    ok: bool
    detail: str = ""


# ---------- Documents ----------
class DocumentOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    categorie: str = "autre"
    libelle: str
    fichier: str = ""
    emplacement: str = ""      # "" : sur le serveur ; "drive" : sur le drive ; "attente" : sur le serveur, en attente du drive
    taille: Optional[int] = None
    date_ajout: date
    dossier_id: Optional[int] = None    # dossier de rangement (dossiers_documents) ; null : non classé


class DossierOut(BaseModel):
    id: int
    nom: str
    parent_id: Optional[int] = None
    ordre: int = 0
    nb_documents: int = 0              # documents rangés directement dans ce dossier


class DossiersOut(BaseModel):
    dossiers: List[DossierOut] = []
    sans_dossier: int = 0              # documents sans dossier (racine)
    total: int = 0                     # tous les documents de la copropriété


class DossierIn(BaseModel):
    nom: str
    parent_id: Optional[int] = None
    ordre: Optional[int] = None


class DossierPatch(BaseModel):
    nom: Optional[str] = None
    parent_id: Optional[int] = None
    ordre: Optional[int] = None


class DeplacerDocumentsIn(BaseModel):
    document_ids: List[int]
    dossier_id: Optional[int] = None   # null : enlève les documents de leur dossier (non classés)


# ---------- Carnet d'entretien ----------
class EntretienIn(BaseModel):
    date: date
    type_intervention: str = ""
    prestataire: str = ""
    cout: Montant = Decimal("0.00")
    lot_id: Optional[int] = None
    description: str = ""


class EntretienOut(EntretienIn, SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    cout: float = 0.0             # sortie : nombre JSON


# ---------- Sécurité : 2FA + journal d'audit ----------
class LoginResponse(BaseModel):
    """Réponse du login : soit un jeton complet, soit une étape 2FA à poursuivre."""
    access_token: Optional[str] = None
    token_type: str = "bearer"
    two_factor_required: bool = False  # saisir un code (TOTP ou code de secours)
    must_enroll_2fa: bool = False      # la politique exige l'activation de la 2FA
    challenge_token: Optional[str] = None


class TwoFactorSetupOut(BaseModel):
    secret: str
    otpauth_uri: str
    qr_svg: str  # data:image/svg+xml;base64,...


class TwoFactorVerifyIn(BaseModel):
    code: str


class TwoFactorVerifyOut(BaseModel):
    ok: bool = True
    recovery_codes: List[str] = []
    access_token: Optional[str] = None
    token_type: str = "bearer"


class TwoFactorRecoveryOut(BaseModel):
    recovery_codes: List[str] = []


class TwoFactorVerifyLoginIn(BaseModel):
    challenge_token: str
    code: str


class TwoFactorDisableIn(BaseModel):
    password: str
    code: str


class TwoFactorRecoveryIn(BaseModel):
    password: str
    code: str


class TwoFactorStatusOut(BaseModel):
    enabled: bool
    recovery_codes_left: int = 0
    policy: str = "off"
    required: bool = False


class AuditOut(SortieToleree):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    user_email: str = ""
    user_nom: str = ""
    action: str = ""
    detail: str = ""
    ip: str = ""


# ---------- Instance (profil d'exposition) ----------
class DiagnosticItem(BaseModel):
    id: str
    label: str
    statut: str = "ignore"  # ok | attention | echec | ignore
    detail: str = ""


class DiagnosticOut(BaseModel):
    checked_at: datetime
    results: List[DiagnosticItem] = []


class InstanceOut(BaseModel):
    mode: str = "local"  # local | vps | maison
    public_url: str = ""
    first_external_at: Optional[datetime] = None
    last_check_at: Optional[datetime] = None
    last_check: List[DiagnosticItem] = []
    exposed_unprotected: bool = False
    https_active: bool = False
    version: str = ""


class InstanceUpdate(BaseModel):
    mode: str = "local"
    public_url: str = ""

    @field_validator("mode")
    @classmethod
    def _valider_mode(cls, v):
        if v not in ("local", "vps", "maison"):
            raise ValueError("mode invalide (local | vps | maison)")
        return v

    @field_validator("public_url")
    @classmethod
    def _valider_url(cls, v):
        v = (v or "").strip()
        if v and not (v.startswith("http://") or v.startswith("https://")):
            raise ValueError("l'URL publique doit commencer par http:// ou https://")
        return v


# ---------- Recouvrement ----------
class AnnexeOut(BaseModel):
    lot_id: int
    numero: str
    designation: str = ""


class RecouvrementLotOut(BaseModel):
    lot_id: int
    lot_numero: str
    annexes: List[AnnexeOut] = []   # lots non séparables rattachés (suivis avec ce lot)
    personne_id: Optional[int] = None
    personne_nom: str = ""
    personne_email: str = ""
    solde: float = 0.0
    retard_depuis: Optional[date] = None
    statut: str = "a_jour"
    statut_label: str = ""
    md_date: Optional[date] = None
    md_reception: Optional[date] = None
    activable_le: Optional[date] = None
    md_jours: Optional[int] = None
    jours_restants: Optional[int] = None
    frais_total: float = 0.0
    interets: float = 0.0
    total_reclame: float = 0.0


class DecompteLigne(BaseModel):
    lot_numero: str = ""
    exercice: Optional[int] = None
    libelle: str = ""
    echeance: Optional[date] = None
    charges: float = 0.0
    fonds: float = 0.0
    montant: float = 0.0
    restant_du: float = 0.0
    restant_du_charges: float = 0.0
    restant_du_fonds: float = 0.0
    echu: bool = False
    lettre: bool = False


class RecouvrementActeOut(BaseModel):
    id: int
    type: str
    date_acte: datetime
    date_envoi: Optional[date] = None
    date_reception: Optional[date] = None
    mode_envoi: str = ""
    reference: str = ""
    montant: float = 0.0
    libelle: str = ""
    auteur: str = ""


class RecouvrementActeIn(BaseModel):
    type: str
    date_envoi: Optional[date] = None
    # Première présentation (LRAR) / avis électronique (LRE) / date de la signification.
    date_reception: Optional[date] = None
    mode_envoi: str = ""
    reference: str = ""
    montant: Montant = Decimal("0.00")
    libelle: str = ""


class ReceptionIn(BaseModel):
    date_reception: date
    reference: Optional[str] = None


class RecouvrementDossierOut(BaseModel):
    lot_id: int
    lot_numero: str
    annexes: List[AnnexeOut] = []
    personne_nom: str = ""
    personne_email: str = ""
    personne_adresse: str = ""
    solde: float = 0.0
    arriere_echu: float = 0.0
    retard_depuis: Optional[date] = None
    statut: str = "a_jour"
    statut_label: str = ""
    md_date: Optional[date] = None
    md_reception: Optional[date] = None
    activable_le: Optional[date] = None
    md_jours: Optional[int] = None
    jours_restants: Optional[int] = None
    frais_total: float = 0.0
    interets: float = 0.0
    taux_legal: float = 0.0
    total_reclame: float = 0.0
    du_charges: float = 0.0
    du_travaux: float = 0.0
    avance_charges: float = 0.0       # paiements généraux non encore utilisés
    avance_travaux: float = 0.0       # paiements « fonds de travaux » non encore utilisés
    decompte: List[DecompteLigne] = []
    actes: List[RecouvrementActeOut] = []
    relances: List[RelanceOut] = []


class Mise19_2Out(BaseModel):
    lignes: List[DecompteLigne] = []
    total: float = 0.0
    arriere_echu: float = 0.0
    exercice: Optional[int] = None
    # Exercices précédents avec un reste dû mais des comptes NON approuvés : exclus du 19-2.
    exercices_non_approuves: List[int] = []
    # Ventilation disjointe (somme = solde) : a_echoir + precedents_approuves = total 19-2 ;
    # echu_courant et precedents_non_approuves restent dus hors 19-2.
    a_echoir: float = 0.0
    precedents_approuves: float = 0.0
    echu_courant: float = 0.0
    precedents_non_approuves: float = 0.0


# ---------- Voie postale et notification du PV (loi 1965, art. 42 al. 2 et 42-1) ----------
class VoiePostaleIn(BaseModel):
    postale: bool
    # Syndic seulement : date de réception de la demande (défaut : aujourd'hui) et demande
    # formulée en assemblée générale (effet immédiat). Décret n° 67-223, art. 64-4.
    recue_le: Optional[date] = None
    en_assemblee: bool = False


class NotificationPVIn(BaseModel):
    mode: str = "lre"                      # lre | lrar
    date_envoi: Optional[date] = None
    date_presentation: Optional[date] = None
    reference: str = ""


class NotificationPVOut(BaseModel):
    id: int
    user_id: Optional[int] = None
    nom: str
    qualite: str
    resolutions: str
    mode: str
    date_envoi: Optional[date] = None
    date_presentation: Optional[date] = None
    reference: str = ""
    fin_contestation: Optional[date] = None   # indicatif
    en_retard: bool = False
    voie_postale_demandee: bool = False       # art. 42-1
    modes_admis: list[str] = []               # décret, art. 64, 64-1 et 64-4, à la date du jour


class NotificationsPVOut(BaseModel):
    limite_envoi: date                        # AG + 1 mois (art. 42 al. 2)
    sans_proprietaire: List[str] = []         # lots concernés sans propriétaire : non notifiables
    items: List[NotificationPVOut] = []


# ---------- Drive de la copropriété ----------
class DriveIn(BaseModel):
    type: str = "webdav"                 # "webdav" ou "" (débrancher)
    url: str = ""
    utilisateur: str = ""
    mot_de_passe: str = ""               # vide : garder celui qui est enregistré
    dossier: str = ""


class DriveRelierIn(BaseModel):
    document_id: int
    chemin: str


class DriveSauvegardeIn(BaseModel):
    auto: bool = False                   # une sauvegarde par semaine sur le drive
    mot_de_passe: str = ""               # vide : garder celui qui est enregistré


class DriveGoogleIn(BaseModel):
    dossier: str = ""                    # dossier du Google Drive, ex. « Proprietas/Ma copropriété »
    # Application Google de la copropriété (vide : celle déjà enregistrée, ou celle de l'instance) ;
    # code secret vide : garder celui qui est enregistré.
    client_id: str = Field("", max_length=200)
    client_secret: str = Field("", max_length=200)


# ---------- Connexions (historique, blocage) ----------
class ConnexionEntree(BaseModel):
    date: datetime
    action: str          # login | login_failed | login_blocked | account_locked | account_unlocked
    detail: str = ""
    ip: str = ""
    navigateur: str = ""


class ConnexionsOut(BaseModel):
    historique: bool = False             # historique complet activé (sinon : dernière connexion seulement)
    derniere_connexion: Optional[datetime] = None
    derniere_ip: str = ""
    dernier_echec: Optional[datetime] = None
    echecs_d_affilee: int = 0
    bloque: str = ""                     # "" | temporaire | definitif
    bloque_jusqua: Optional[datetime] = None
    entrees: List[ConnexionEntree] = []


class CompteBloqueOut(BaseModel):
    id: int
    email: str
    nom: str = ""
    prenom: str = ""
    bloque: str
    bloque_jusqua: Optional[datetime] = None
    bloque_definitif_le: Optional[datetime] = None
    coproprietes: List[str] = []


# ---------- Avances (services/avances.py) ----------
class AvanceLotOut(BaseModel):
    id: int
    numero: str


class AvanceMouvementOut(BaseModel):
    id: int
    date: date
    libelle: str
    montant: float
    nature: str                      # avance | remboursement | deduction
    exercice_id: int
    document_id: Optional[int] = None


class AvancePersonneOut(BaseModel):
    personne_id: int
    nom: str
    avance: float = 0.0              # payé de sa poche pour la copropriété
    rembourse: float = 0.0           # remboursé par virement
    deduit: float = 0.0              # déduit de ses charges
    reste: float = 0.0               # ce que la copropriété lui doit encore
    lots: List[AvanceLotOut] = []    # ses lots (déduction)
    mouvements: List[AvanceMouvementOut] = []


# ---------- AG : présence et pouvoirs (services/presences.py) ----------
class ReponseAgIn(BaseModel):
    reponse: str                          # present | visio | pouvoir | absent | incertain
    mandataire_id: Optional[int] = None   # pouvoir : copropriétaire qui représente


class PresenceIn(ReponseAgIn):
    pouvoir_recu: Optional[bool] = None   # syndic : pouvoir signé reçu (None : inchangé)


class PresenceLigneOut(BaseModel):
    personne_id: int
    nom: str
    lots: List[str] = []
    voix: float = 0.0                     # en millièmes des voix du syndicat
    reponse: str = ""                     # "" : pas de réponse
    repondu_le: Optional[datetime] = None
    source: str = ""                      # lien | compte | syndic
    mandataire_id: Optional[int] = None
    mandataire_nom: str = ""
    mandataire_absent: bool = False       # le mandataire a dit qu'il serait absent (ou a lui-même donné pouvoir)
    pouvoir_recu_le: Optional[datetime] = None
    correspondance_recue_le: Optional[date] = None   # vote par correspondance : date de réception du formulaire
    mandats: int = 0                      # pouvoirs reçus par ce copropriétaire
    peut_recevoir_pouvoir: bool = True    # False : syndic (art. 22)


class PresenceTotauxOut(BaseModel):
    presents: int = 0
    representes: int = 0
    absents: int = 0
    incertains: int = 0
    sans_reponse: int = 0
    voix_presentes_ou_representees: float = 0.0
    correspondances: int = 0
    voix_correspondance: float = 0.0
    visio: int = 0                        # présents par visioconférence (comptés dans `presents`)


class PresencesOut(BaseModel):
    ouvert: bool                          # les copropriétaires peuvent encore répondre
    lignes: List[PresenceLigneOut] = []
    totaux: PresenceTotauxOut


class PersonneCourteOut(BaseModel):
    id: int
    nom: str


class MaReponseOut(BaseModel):
    ouvert: bool
    coproprietaire: bool                  # le compte possède un lot : il peut répondre
    reponse: str = ""
    mandataire_id: Optional[int] = None
    mandataire_nom: str = ""
    repondu_le: Optional[datetime] = None
    mandataires: List[PersonneCourteOut] = []   # à qui il peut donner pouvoir
    mandats: List[PersonneCourteOut] = []       # qui lui a donné pouvoir


# ---------- Factures à payer (services/factures.py) ----------
class FactureAPayerOut(BaseModel):
    id: int
    date: date
    libelle: str
    categorie: str
    montant: float
    echeance: Optional[date] = None
    en_retard: bool = False
    exercice_id: int
    document_id: Optional[int] = None
    contrat_id: Optional[int] = None


class PayerIn(BaseModel):
    date: date                            # date du paiement (virement de la copropriété)
    avance_par_id: Optional[int] = None   # payée de sa poche par cette personne : elle devient une avance


# ---------- Clés de répartition (services/cles.py) ----------
class CleLotIn(BaseModel):
    lot_id: int
    tantiemes: int = Field(0, ge=0, le=1_000_000)


class CleIn(BaseModel):
    nom: str = Field(..., max_length=80)
    lots: List[CleLotIn] = []


class CleLotOut(CleLotIn):
    lot_numero: str = ""


class CleOut(BaseModel):
    id: int
    nom: str
    total: int = 0
    lots: List[CleLotOut] = []
    utilisations: dict = {}


# ---------- Résolutions types d'une AG annuelle (services/modele_ag.py) ----------
class ModeleResolutionOut(BaseModel):
    code: str
    libelle: str
    texte: str = ""
    majorite: str
    nature: str
    coche: bool                          # pré-cochée
    exercice_id: Optional[int] = None    # approbation des comptes : exercice approuvé
    remarque: str = ""


class ResolutionsTypesIn(BaseModel):
    codes: List[str] = []


# ---------- Plans de règlement : sommes dues décidées en AG (tâche 143) ----------
class PlanReglementLigneIn(BaseModel):
    lot_id: int
    montant_du: Decimal
    echeance: Optional[date] = None
    rappel_actif: bool = True

    @field_validator("montant_du")
    @classmethod
    def _montant_valide(cls, v: Decimal) -> Decimal:
        if not v.is_finite() or abs(v) > LIMITE_MONTANT:
            raise ValueError("Montant invalide.")
        return v


class PlanReglementIn(BaseModel):
    libelle: str = Field(..., min_length=1, max_length=200)
    resolution_id: Optional[int] = None
    date_constat: date
    echeance: date
    rappel_periodicite_mois: int = 0
    rappel_destinataires: str = "tous"
    rappel_j30: bool = True
    rappel_lendemain: bool = True
    lignes: List[PlanReglementLigneIn] = []


class PlanReglementMajIn(BaseModel):
    libelle: Optional[str] = Field(None, max_length=200)
    echeance: Optional[date] = None
    statut: Optional[str] = None
    rappel_periodicite_mois: Optional[int] = None
    rappel_destinataires: Optional[str] = None
    rappel_j30: Optional[bool] = None
    rappel_lendemain: Optional[bool] = None
    lignes: Optional[List[PlanReglementLigneIn]] = None


class PlanReglementLigneOut(BaseModel):
    id: int
    lot_id: int
    lot_numero: str = ""
    libelle_ensemble: str = ""
    personne_id: Optional[int] = None
    personne_nom: str = ""
    personne_email: str = ""
    adresse: str = ""
    notification_postale: bool = False
    montant_du: Decimal = Decimal("0")
    verse: Decimal = Decimal("0")
    reste: Decimal = Decimal("0")
    echeance: Optional[date] = None
    rappel_actif: bool = True
    statut: str = "en_cours"
    statut_label: str = ""
    # Appel d'arriérés créé depuis cette ligne (tâche 146) : NULL tant que la ligne n'est pas appelée.
    appel_id: Optional[int] = None
    appel_libelle: str = ""
    appel_exercice_id: Optional[int] = None
    appel_exercice_annee: Optional[int] = None
    appele: bool = False
    credit_impute: bool = False


class PlanReglementCreditIn(BaseModel):
    exercice_annee: int


class AppelLettrageOut(BaseModel):
    id: int
    libelle: str = ""
    nature: str = "provisions"
    exercice_annee: int
    date_echeance: Optional[date] = None
    restant_du: Decimal = Decimal("0")


class PlanReglementArrieresIn(BaseModel):
    date_emission: Optional[date] = None


class PlanReglementArrieresLigneOut(BaseModel):
    ligne_id: int
    lot_id: int
    lot_numero: str = ""
    personne_nom: str = ""
    montant: Decimal = Decimal("0")
    echeance: Optional[date] = None
    action: str = "creer"             # creer | deja_appele | credit | nul
    motif: str = ""
    appel_id: Optional[int] = None


class PlanReglementArrieresOut(BaseModel):
    exercice_id: Optional[int] = None
    exercice_annee: Optional[int] = None
    date_emission: date
    lignes: List[PlanReglementArrieresLigneOut] = []
    nb_crees: int = 0
    total: Decimal = Decimal("0")
    appels_crees: int = 0


class PlanReglementOut(BaseModel):
    id: int
    libelle: str
    resolution_id: Optional[int] = None
    ag_date: Optional[date] = None
    date_constat: date
    echeance: date
    statut: str = "actif"
    rappel_periodicite_mois: int = 0
    rappel_destinataires: str = "tous"
    rappel_j30: bool = True
    rappel_lendemain: bool = True
    lignes: List[PlanReglementLigneOut] = []
    total_du: Decimal = Decimal("0")
    total_verse: Decimal = Decimal("0")
    total_reste: Decimal = Decimal("0")
    cree_le: Optional[datetime] = None


class PlanReglementEnsembleOut(BaseModel):
    lot_id: int
    lot_numero: str = ""
    libelle: str = ""
    personne_id: Optional[int] = None
    personne_nom: str = ""
    personne_email: str = ""
    adresse: str = ""
    notification_postale: bool = False


class PlanReglementRappelIn(BaseModel):
    ligne_id: Optional[int] = None


class PlanReglementRappelOut(BaseModel):
    id: int
    plan_id: int
    ligne_id: Optional[int] = None
    lot_numero: str = ""
    personne_nom: str = ""
    email: str = ""
    type: str = "manuel"
    jour: Optional[date] = None
    date_envoi: datetime
    statut: str = "envoye"
    reste: Decimal = Decimal("0")
    message: str = ""


class PlanReglementApercuOut(BaseModel):
    destinataires: List[dict] = []
    sans_email: List[dict] = []


class PlanReglementEnvoiOut(BaseModel):
    envoyes: int = 0
    sans_email: int = 0
    deja_envoyes: int = 0
    erreurs: List[str] = []


class PlanReglementLigneTableauOut(BaseModel):
    plan_id: int
    plan_libelle: str = ""
    plan_statut: str = "actif"
    ligne_id: int
    montant_du: Decimal = Decimal("0")
    verse: Decimal = Decimal("0")
    reste: Decimal = Decimal("0")
    echeance: Optional[date] = None
    statut: str = "en_cours"
    statut_label: str = ""
    date_constat: Optional[date] = None
    appele: bool = False


class PlanReglementTableauBordOut(BaseModel):
    role: str
    total_restant_du: Optional[Decimal] = None
    nb_en_retard: Optional[int] = None
    prochaine_echeance: Optional[date] = None
    nb_plans_actifs: Optional[int] = None
    mes_lignes: List[PlanReglementLigneTableauOut] = []
