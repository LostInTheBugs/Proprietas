// Types alignés sur l'API backend

export interface User {
  id: number;
  email: string;
  nom: string;
  prenom: string;
  role: string;
  adresse: string; // coordonnées du copropriétaire (Réglages → Mes informations)
  telephone: string;
  two_factor_enabled?: boolean;
  theme?: string;
  // Notifications officielles par lettre recommandée papier (demande du copropriétaire, art. 42-1)
  notification_postale?: boolean;
  notification_postale_depuis?: string | null;
  // Connexions (Réglages → Sécurité)
  last_login_at?: string | null;
  dernier_echec_at?: string | null;
  bloque?: "" | "temporaire" | "definitif";
  bloque_jusqua?: string | null;
  jamais_connecte?: boolean;           // invitation d'accès possible
  derniere_invitation?: string | null;
}

export interface Copro {
  id: number;
  nom: string;
  adresse: string;
  ville: string;
  code_postal: string;
  annee_construction: number | null;
  regles_pays: string;
  devise: string;
  fonds_travaux_actif: boolean;
  fonds_travaux_taux_pct: number;
  fonds_travaux_depuis: number | null;
  fonds_travaux_compte: string;
  compte_bancaire_separe: string;
  // Comptes bancaires (tâche 153) : compte du syndicat et compte séparé du fonds de travaux.
  compte_syndicat_titulaire?: string;
  compte_syndicat_banque?: string;
  compte_syndicat_bic?: string;
  fonds_travaux_titulaire?: string;
  fonds_travaux_banque?: string;
  fonds_travaux_iban?: string;
  fonds_travaux_bic?: string;
  fonds_travaux_type?: string;
  fonds_travaux_versement?: string;
  compte_bancaire_modifie_le?: string | null;
  smtp_host: string;
  smtp_port: number;
  smtp_user: string;
  // smtp_password absent : le backend ne renvoie jamais le secret
  email_expediteur: string;
  frontend_url: string;
  jitsi_url?: string; // réunion en ligne : serveur Jitsi de la copropriété (vide : celui de l'instance)
  relance_auto: boolean;
  relance_frequence: string;
  relance_jour: number;
  relance_heure: string;
  relance_minimum: number;
  totp_policy: string;
  // Connexions : historique complet, blocage après des échecs d'affilée
  connexions_historique?: boolean;
  verrouillage_actif?: boolean;
  verrouillage_seuil?: number;
  verrouillage_minutes?: number;
  verrouillage_seuil_definitif?: number; // 0 : jamais
  verrouillage_avec_2fa?: boolean;
  // Transparence des comptes (tâche 150) : « prive » (défaut) ou « partage »
  transparence_comptes?: string;
  // Appels de provisions (tâche 151) : jour d'échéance (1-28), émission le 1er du mois N mois
  // avant la période (0-3, défaut 1), nombre d'appels par an par défaut (1, 2, 4 ou 12).
  appel_jour_echeance?: number;
  appel_mois_avance?: number;
  appel_nb_defaut?: number;
  notes: string;
}

export interface LoginResponse {
  access_token?: string | null;
  token_type?: string;
  two_factor_required?: boolean;
  must_enroll_2fa?: boolean;
  challenge_token?: string | null;
}

export interface TwoFactorStatus {
  enabled: boolean;
  recovery_codes_left: number;
  policy: string;
  required: boolean;
}

export interface AuditEntry {
  id: number;
  created_at: string;
  user_email: string;
  user_nom: string;
  action: string;
  detail: string;
  ip: string;
}

export interface DiagnosticItem {
  id: string;
  label: string;
  statut: string; // ok | attention | echec | ignore
  detail: string;
}

export interface InstanceOut {
  mode: string; // local | vps | maison
  public_url: string;
  first_external_at: string | null;
  last_check_at: string | null;
  last_check: DiagnosticItem[];
  exposed_unprotected: boolean;
  https_active: boolean;
  version: string;
}

export interface Tresorerie {
  compte_bancaire_separe: string;
  solde_compte: number; // encaissements − dépenses (hors fonds de travaux)
  fonds_travaux_actif: boolean;
  fonds_travaux_compte: string;
  fonds_travaux_taux_pct: number;
  fonds_travaux_solde: number; // encaissements − dépenses du fonds de travaux
  // Comptes bancaires (tâche 153) — visibles des copropriétaires, lecture seule.
  compte_syndicat_titulaire?: string;
  compte_syndicat_banque?: string;
  compte_syndicat_bic?: string;
  fonds_travaux_titulaire?: string;
  fonds_travaux_banque?: string;
  fonds_travaux_iban?: string;
  fonds_travaux_bic?: string;
  fonds_travaux_type?: string;
  fonds_travaux_type_label?: string;
  fonds_travaux_versement?: string; // mode effectif : "direct" | "syndicat"
  compte_bancaire_modifie_le?: string | null;
}

export interface Lot {
  id: number;
  numero: string;
  designation: string;
  type: string;
  tantiemes: number;
  surface_m2: number | null;
  proprietaire_id: number | null; // compte utilisateur propriétaire (« zéro fiche »)
  proprietaire_nom?: string; // « Prénom Nom » du compte propriétaire (enrichi)
  statut_occupation: string; // "" | "occupant" | "loue" | "vacant" (jamais de nom de locataire — RGPD)
  lot_principal_id?: number | null; // lot non séparable : rattaché à ce lot principal
  proprietaire_occupant?: boolean; // dérivé : statut_occupation == "occupant"
  notes: string;
}

export interface LotSolde {
  lot: Lot;
  proprietaire: { id: number; prenom: string; nom: string } | null;
  total_appels: number;
  total_appels_fonds: number;
  total_encaisse: number;
  solde: number;
}

export interface Exercice {
  id: number;
  annee: number;
  cloture: boolean;
  comptes_approuves_le: string | null; // date de l'AG qui a approuvé les comptes (art. 19-2)
  fonds_travaux_montant: number | null; // cotisation votée pour l'exercice (€/an) ; null : taux de la copropriété
  approbation_ag?: boolean; // approbation issue d'une résolution adoptée (sinon : date saisie à la main)
  budget_total: number;
}

export interface BudgetLine {
  id: number;
  libelle: string;
  montant: number;
  type_repartition: string;
  cle_id?: number | null;       // clé de répartition (charges spéciales) ; null : charges générales
  categorie?: string; // groupe de charges des annexes comptables
}

export interface AppelLot {
  id: number;
  lot_id: number;
  lot_numero: string;
  lot_principal_id?: number | null;   // lot principal de rattachement (null : lot seul ou principal)
  lot_principal_numero?: string;      // numéro du lot principal quand le lot est une annexe
  proprietaire_nom?: string;          // propriétaire de l'ensemble (celui du lot principal)
  montant_charges: number;
  montant_fonds_travaux: number;
}

export interface Appel {
  id: number;
  exercice_id: number;
  libelle: string;
  date_emission: string;
  date_echeance: string | null;
  montant_total: number | null;
  inclut_fonds_travaux: boolean;
  fonds_travaux_montant: number | null;
  cle_id?: number | null;       // appel sur une seule clé ; null : réparti comme le budget
  nature?: "provisions" | "travaux" | "arrieres";   // travaux : hors budget, hors régularisation ; arrieres : constatés en AG
  paye?: boolean;               // au moins un encaissement est imputé sur cet appel
  nb_mouvements?: number;       // mouvements rattachés (tous types)
  // Appel manuel au libellé « budget » : ne compte pas comme budget de l'exercice
  avertissement?: string | null;
  parts: AppelLot[];
}

// Échéancier par copropriétaire (tâche 150)
export interface EcheancierDestinataire {
  lot_id: number; ensemble: string; nom: string; email: string; adresse: string;
  voie_postale: boolean; appele: number; reste: number; arrieres: number;
}

export interface EcheancierLigne {
  appel_id: number; libelle: string; nature: string; echeance: string;
  charges: number; fonds: number; appele: number; regle: number; reste: number;
  statut: string; statut_label: string;
}

export interface EcheancierApercu {
  sujet: string; corps: string; nom_pdf: string;
  echeancier: {
    exercice: number; lignes: EcheancierLigne[]; provisions: EcheancierLigne[];
    arrieres: EcheancierLigne[]; travaux: EcheancierLigne[];
    avoirs: { date: string; libelle: string; montant: number }[];
    total_avoirs: number; reste_arrieres: number;
    totaux: { appele: number; regle: number; reste: number };
  };
}

export interface EcheancierResultat {
  nb_envoyes: number; nb_erreurs: number;
  erreurs: { destinataire: string; message: string }[];
  postaux: { nom: string; lot_id: number; motif: string }[];
  sans_email: { nom: string; motif: string }[];
  pdf_groupe: string;
  deja_envoyes?: { nom: string; lot_id: number }[];
  nb_deja_envoyes?: number;
}

export interface EcheancierEnvoi {
  id: number; date: string; nom: string; destinataire: string; voie: string; statut: string;
  message: string; exercice: number; avec_situation: boolean;
}

export interface SituationLigne {
  nom: string; lots: string[]; appele: number; regle: number; reste: number; arrieres: number;
  statut: string; statut_label: string;
}

export interface SituationGenerale {
  exercice: number; exercice_id: number; mode: string;
  lignes: SituationLigne[];
  totaux: { appele: number; regle: number; reste: number; arrieres: number };
}

export interface Mouvement {
  id: number;
  date: string;
  libelle: string;
  type: string;
  categorie: string;
  montant: number;
  lot_id: number | null;
  appel_id: number | null;
  appel_libelle?: string;
  piece_path: string | null;
  exercice_id?: number;
  contrat_id?: number | null;   // contrat rattaché
  document_id?: number | null;  // facture (document) rattachée
  // Avances : dépense payée par une personne, remboursement (catégorie « avance ») ou déduction de ses charges
  avance_par_id?: number | null;
  avance_par_nom?: string;
  hors_banque?: boolean;        // n'est pas passé par le compte bancaire de la copropriété
  // Facture à payer : pas encore réglée (échéance facultative) ; réglée plus tard : date du paiement
  cle_id?: number | null;       // dépense commune : clé de répartition
  recuperable_pct?: number | null;   // part récupérable sur le locataire (%) ; null : taux de la catégorie
  cle_nom?: string;
  a_payer?: boolean;
  echeance?: string | null;
  paye_le?: string | null;
}

export interface FactureAPayer {
  id: number;
  date: string;
  libelle: string;
  categorie: string;
  montant: number;
  echeance: string | null;
  en_retard: boolean;
  exercice_id: number;
  document_id: number | null;
  contrat_id: number | null;
}

export interface AvancePersonne {
  personne_id: number;
  nom: string;
  avance: number;
  rembourse: number;
  deduit: number;
  reste: number;               // ce que la copropriété lui doit encore
  lots: { id: number; numero: string }[];
  mouvements: { id: number; date: string; libelle: string; montant: number; nature: "avance" | "remboursement" | "deduction";
    exercice_id: number; document_id: number | null }[];
}

export interface EtatDateLot {
  lot: Lot;
  appels_charges: number;
  appels_fonds: number;
  encaisse: number;
  solde: number;
}

export interface Recap {
  exercice_id: number;
  annee: number;
  budget_previsionnel: number;
  encaisse: number | null;             // null pour un copropriétaire (total de tous les lots, masqué)
  depense: number;
  solde_caisse: number;
  tresorerie_syndicat: number;        // solde de la base de l'historique + mouvements depuis
  tresorerie_fonds_travaux: number;
  tresorerie_depuis: string | null;   // date du solde bancaire de départ (null : la trésorerie part de 0)
  fonds_travaux_encaisse: number | null;
  appels_en_cours: number;
  nb_lots: number;
  regime_petite_copro: boolean;
  nb_lots_principaux: number;              // logements, bureaux, commerces (art. 41-8)
  budget_moyen_3_exercices: number | null; // null = moins de 3 exercices consécutifs budgétés
  lots: EtatDateLot[];
  ensembles?: EnsembleSolde[];
  a_regulariser?: ExerciceARegulariser[];
}

export interface EnsembleSolde {
  lot: Lot;
  annexes: Lot[];
  appels_charges: number;
  appels_fonds: number;
  encaisse: number;
  solde: number;
  estime_charges?: number;        // charges et travaux pas encore appelés
  estime_fonds_travaux?: number;  // cotisations au fonds de travaux pas encore appelées
  solde_estime?: number;          // solde + les deux (estimation)
}

/** Exercice dont des sommes (charges, travaux, fonds de travaux) ne sont pas encore appelées aux lots. */
export interface ExerciceARegulariser {
  exercice_id: number;
  annee: number;
  cloture: boolean;
  approuve: boolean;
  regularise: boolean;
  charges_reelles: number;
  travaux: number;
  provisions: number;              // parts « charges » appelées, régularisation comprise
  ecart: number;                   // charges réelles + travaux − provisions
  fonds_travaux_du: number;
  fonds_travaux_appele: number;
  fonds_travaux_manquant: number;
}

export interface Vote {
  id: number;
  lot_id: number;
  voix: string;
}

export interface ResolutionResult {
  statut: string;
  pour: number;
  contre: number;
  abstention: number;
  total: number;
  quorum: number;
  regime_deux: boolean;
  detail: string;
  nb_membres: number;
  membres_pour: number;
  reduction_art22: number | string | null;
  second_vote_possible: string | null;
}

export interface Resolution {
  id: number;
  ag_id: number;
  numero: number;
  libelle: string;
  texte: string;
  majorite: string;
  nature: string; // autre | budget | approbation_comptes | syndic | conseil
  exercice_id: number | null; // exercice approuvé (nature « approbation_comptes »)
  statut: string;
  second_vote_de_id: number | null;
  amendee?: boolean; // amendée en séance : les votes « pour » par correspondance deviennent défaillants
  cle_id?: number | null; // seuls les lots de cette clé votent (art. 24, dernier alinéa)
  cle_nom?: string;
  mandat_mois?: number | null; // désignation du syndic / élection du conseil : durée (36 mois au plus)
  mandat_personnes?: number[] | null; // comptes désignés ; adoptée, la résolution enregistre le mandat
  vote_en_ligne?: string; // "" | ouvert | clos : vote en direct pendant l'AG
  votes: Vote[];
  resultat: ResolutionResult | null;
}

export interface AG {
  id: number;
  date: string | null; // null : date pas encore fixée (sondage de dates en cours)
  heure: string;
  type_ag: string;
  statut: string;
  mode_date: "fixe" | "sondage";
  lieu: string;
  notes: string;
  rappel_jours: number;
  convocation_envoyee: boolean;
  lien_visio: string; // réunion en ligne : lien https de la visioconférence (vide : aucune)
  sondage?: SondageResume | null;
  resolutions: Resolution[];
}

export interface SondageResume {
  id: number;
  date_limite: string;
  statut: string; // ouvert | clos
  duree_minutes: number; // durée estimée de l'AG, pour tout le sondage
  debut_retenu: string | null; // début retenu par le syndic (sondage clos)
  hors_sondage: boolean; // date fixée hors sondage (tâche 125)
}

export interface SondageDebut {
  debut: string;
  fin: string;
  nb_disponibles: number;
  tantiemes_disponibles: number;
  meilleur: boolean;
}

export interface SondageIntervalle {
  debut: string;
  fin: string;
}

export interface SondageProposition {
  id: number;
  date: string;
  heure_debut: string;
  heure_fin: string;
  debuts: SondageDebut[]; // débuts candidats, triés (personnes, tantièmes, plus tôt)
  mes_intervalles: SondageIntervalle[];
}

export interface Sondage {
  id: number;
  ag_id: number;
  date_limite: string;
  statut: string; // ouvert | clos
  duree_minutes: number;
  debut_retenu: string | null;
  hors_sondage: boolean; // date fixée hors sondage (tâche 125)
  propositions: SondageProposition[];
}

export interface Invitation {
  id: number;
  personne_nom: string;
  personne_email: string;
  date_envoi: string;
  statut: string;
  message: string;
  confirme_le: string | null;   // clic sur « J'ai bien reçu ce message » (pas un accusé de réception légal)
}

/** Copropriétaire destinataire possible de l'information sur l'AG, avec son adresse actuelle. */
export interface Destinataire {
  id: number;
  nom: string;
  email: string;
}

export interface InvitationsResult {
  envoyes: number;
  sans_email: number;
  erreurs: string[];
}

export interface SondageEmails {
  destinataires: number;
  sans_email: string[];
  relance_cibles: number;
  dernier_envoi: string | null;
  derniere_relance: string | null;
  relance_auto_prevue?: string | null;    // date limite − 48 h (null : déjà partie ou plus possible)
  relance_auto_envoyee?: string | null;
}

export interface RelanceLot {
  lot_id: number;
  lot_numero: string;
  personne_id: number | null;
  personne_nom: string;
  personne_email: string;
  appels_charges: number;
  appels_fonds: number;
  encaisse: number;
  solde: number;
}

export interface Relance {
  id: number;
  lot_id: number;
  lot_numero: string;
  personne_nom: string;
  personne_email: string;
  date_envoi: string;
  statut: string;
  montant_du: number;
  message: string;
}

export interface Travaux {
  id: number;
  libelle: string;
  categorie: string;
  annee: number;
  montant: number;
  statut: string;
  notes: string;
}

export interface Contact {
  id: number;
  nom: string;
  type: string;
  categorie: string;
  telephone: string;
  email: string;
  adresse: string;
  site_web: string;
  notes: string;
}

export interface Contrat {
  id: number;
  libelle: string;
  type: string;
  reference: string;
  contact_id: number | null;
  contact_nom: string;
  date_debut: string;
  date_fin: string | null;
  montant: number;
  periode: string;
  renouvellement_auto: boolean;
  notes: string;
  statut: string; // actif, expire_bientot, expire
  jours_restants: number | null;
  nb_mouvements?: number;     // mouvements rattachés
  depenses_annee?: number;    // dépenses rattachées de l'année en cours
}

export interface Document {
  id: number;
  categorie: string;
  libelle: string;
  fichier: string;
  emplacement?: "" | "drive" | "attente";   // "drive" : rangé sur le drive ; "attente" : sur le serveur, en attente du drive
  taille?: number | null;
  date_ajout: string;
  dossier_id?: number | null;   // dossier de rangement (dossiers_documents) ; null : non classé
}

export interface Dossier {
  id: number;
  nom: string;
  parent_id: number | null;
  ordre: number;
  nb_documents: number;
}

export interface DossiersArbre {
  dossiers: Dossier[];
  sans_dossier: number;
  total: number;
}

/** Chemin lisible d'un dossier dans l'arbre (« Contrats / Assurances »). */
export function cheminDossier(d: Dossier, tous: Dossier[]): string {
  const parId = new Map(tous.map((x) => [x.id, x]));
  const morceaux: string[] = [d.nom];
  let parent = d.parent_id;
  while (parent != null) {
    const p = parId.get(parent);
    if (!p) break;
    morceaux.unshift(p.nom);
    parent = p.parent_id;
  }
  return morceaux.join(" / ");
}

export interface Entretien {
  id: number;
  date: string;
  type_intervention: string;
  prestataire: string;
  cout: number;
  lot_id: number | null;
  description: string;
}

export interface Majorite {
  label: string;
  description: string;
}

export const fmtEUR = (n: number) =>
  new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" }).format(n || 0);

export const fmtDateOuDefinir = (d: string | null) => (d ? fmtDate(d) : "Date à définir");

export const fmtDate = (d: string) =>
  new Date(d + (d.length === 10 ? "T00:00:00" : "")).toLocaleDateString("fr-FR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });

export const fmtDateTime = (d: string) =>
  new Date(d).toLocaleDateString("fr-FR", {
    weekday: "short",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

export const toLocalInput = (d: Date) => {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

// ---------- Recouvrement ----------
export interface Annexe {
  lot_id: number;
  numero: string;
  designation: string;
}

/** « Lot 1 » ou « Lot 1 + 12 (Cave), 25 (Garage) » (lots non séparables). */
export const libelleEnsemble = (numero: string, annexes?: { numero: string; designation?: string }[]) =>
  `Lot ${numero}` + (annexes && annexes.length
    ? " + " + annexes.map((a) => a.numero + (a.designation ? ` (${a.designation})` : "")).join(", ")
    : "");

export interface RecouvrementLot {
  lot_id: number;
  lot_numero: string;
  annexes?: Annexe[];
  personne_id: number | null;
  personne_nom: string;
  personne_email: string;
  solde: number;
  retard_depuis: string | null;
  statut: string;
  statut_label: string;
  md_date: string | null;
  md_reception: string | null;
  activable_le: string | null;
  md_jours: number | null;
  jours_restants: number | null;
  frais_total: number;
  interets: number;
  total_reclame: number;
}

export interface DecompteLigne {
  exercice: number | null;
  libelle: string;
  echeance: string | null;
  charges: number;
  fonds: number;
  montant: number;
  restant_du: number;
  restant_du_charges?: number;
  restant_du_fonds?: number;
  echu: boolean;
  lettre?: boolean;
}

export interface RecouvrementActe {
  id: number;
  type: string;
  date_acte: string;
  date_envoi: string | null;
  date_reception: string | null;
  mode_envoi: string;
  reference: string;
  montant: number;
  libelle: string;
  auteur: string;
}

export interface RecouvrementDossier {
  lot_id: number;
  lot_numero: string;
  annexes?: Annexe[];
  personne_nom: string;
  personne_email: string;
  personne_adresse: string;
  solde: number;
  arriere_echu: number;
  retard_depuis: string | null;
  statut: string;
  statut_label: string;
  md_date: string | null;
  md_reception: string | null;
  activable_le: string | null;
  md_jours: number | null;
  jours_restants: number | null;
  frais_total: number;
  interets: number;
  taux_legal: number;
  total_reclame: number;
  du_charges: number;
  du_travaux: number;
  avance_charges: number;
  avance_travaux: number;
  decompte: DecompteLigne[];
  actes: RecouvrementActe[];
  relances: Relance[];
}

export interface Mise19_2 {
  lignes: DecompteLigne[];
  total: number;
  arriere_echu: number;
  exercice: number | null;
  exercices_non_approuves: number[]; // restes dus exclus : comptes non approuvés
  // Ventilation disjointe (somme = solde du lot)
  a_echoir: number;                 // provisions non échues de l'exercice en cours (19-2)
  precedents_approuves: number;     // restes des exercices précédents approuvés (19-2)
  echu_courant: number;             // arriéré échu de l'exercice en cours (déjà dû, hors 19-2)
  precedents_non_approuves: number; // exercices précédents non approuvés (déjà dus, hors 19-2)
}


// Notification du PV aux opposants et défaillants (loi 1965, art. 42 al. 2)
export interface NotificationPV {
  id: number;
  user_id: number | null;
  nom: string;
  qualite: string;
  resolutions: string;
  mode: string; // lre | lrar
  date_envoi: string | null;
  date_presentation: string | null;
  reference: string;
  fin_contestation: string | null; // indicatif
  en_retard: boolean;
  voie_postale_demandee: boolean; // art. 42-1
  modes_admis: string[]; // décret, art. 64, 64-1 et 64-4, à la date du jour
}

export interface NotificationsPV {
  limite_envoi: string;
  sans_proprietaire: string[];
  items: NotificationPV[];
}

// Régularisation des charges après approbation des comptes (décret n° 67-223, art. 6-2, 3°)
export interface RegularisationLigne {
  lot_id: number;
  lot_numero: string;
  libelle?: string;     // « Lot 1 (avec lot 12) » : lots non séparables regroupés
  annexes?: string[];
  provisions: number;
  charges_reelles: number;
  ecart: number; // > 0 : complément dû ; < 0 : trop-perçu crédité
}

export interface Regularisation {
  exercice_id: number;
  annee: number;
  approuve: boolean;
  comptes_approuves_le: string | null;
  appel_id: number | null;
  lignes: RegularisationLigne[];
  total_provisions: number;
  total_charges_reelles: number;
  total_ecart: number;
}

// Reprise de l'historique : états de fin d'exercice (31/12), base et points de contrôle
export interface EtatRepriseLigne {
  id: number;
  lot_id: number;
  lot_numero: string;
  proprietaire_id: number | null;
  exercice_origine: number;
  montant_charges: number; // négatif = crédit
  montant_fonds_travaux: number;
}

export interface ControleLigne {
  lot_id: number;
  lot_numero: string;
  libelle?: string;     // « Lot 1 (avec lot 12) » : lots non séparables contrôlés ensemble
  annexes?: string[];
  attendu: number;
  calcule: number;
  ecart: number;
}

export interface Controle {
  date: string;
  depart: string;
  ok: boolean;
  ecart_total: number;
  lignes: ControleLigne[];
}

export interface EtatReprise {
  id: number;
  date: string;
  valide: boolean;
  valide_le: string | null;
  role: "brouillon" | "base" | "point_de_controle";
  commentaire: string;
  total_charges: number;
  total_fonds_travaux: number;
  nb_lignes: number;
  controle_ok: boolean | null;
  solde_banque: number | null;        // compte du syndicat au 31/12 (null = non saisi)
  solde_banque_fonds: number | null;  // compte du fonds de travaux
  banque_ok: boolean | null;          // écart bancaire : avertissement seulement
}

export interface ControleBanque {
  compte: "syndicat" | "fonds_travaux";
  depart: string;
  date: string;
  solde_depart: number;
  encaissements: number;
  depenses: number;
  calcule: number;
  saisi: number;
  ecart: number;
  ok: boolean;
}

export interface EtatRepriseDetail extends EtatReprise {
  lignes: EtatRepriseLigne[];
  controles: Controle[];
  controles_banque: ControleBanque[];
}

export interface ImportReprise {
  simulation: boolean;
  type: "etat" | "appels" | "paiements";
  resume: { lignes: number; total: number; appels?: number; paiements?: number; couverts_par_la_base?: number };
  erreurs: { ligne: number; message: string }[];
  etat_id: number | null;
}

// Paiement d'un copropriétaire réparti entre ses lots
export interface Repartition {
  proprietaire_id: number;
  montant: number;
  excedent: number;
  lots: {
    lot_id: number; lot_numero: string; du: number; du_charges: number; du_travaux: number;
    propose: number; propose_charges: number; propose_travaux: number;
  }[];
}

// Soldes au 1er janvier (Historique) : relevé saisi au 31/12, calcul, écarts.
export interface SoldeAnnuelCompte {
  releve: number | null;
  encaissements: number;     // opérations de l'année écoulée
  depenses: number;
  calcule: number;
  ecart: number | null;      // relevé − calculé
  ecart_annee: number | null; // (relevé − relevé de l'année d'avant) − (encaissements − dépenses de l'année)
}
export interface SoldeAnnuel {
  annee: number;             // au 1er janvier de cette année
  date: string;              // 31/12 de l'année précédente
  syndicat: SoldeAnnuelCompte;
  fonds_travaux: SoldeAnnuelCompte;
}
export interface SoldesAnnuels {
  ancre: { date: string | null; source: "base" | "releve" | "zero" };
  lignes: SoldeAnnuel[];
}

export interface ConnexionEntree {
  date: string;
  action: string; // login | login_failed | login_blocked | account_locked | account_unlocked
  detail: string;
  ip: string;
  navigateur: string;
}

export interface Connexions {
  historique: boolean;
  derniere_connexion: string | null;
  derniere_ip: string;
  dernier_echec: string | null;
  echecs_d_affilee: number;
  bloque: "" | "temporaire" | "definitif";
  bloque_jusqua: string | null;
  entrees: ConnexionEntree[];
}

export interface CompteBloque {
  id: number;
  email: string;
  nom: string;
  prenom: string;
  bloque: "temporaire" | "definitif";
  bloque_jusqua: string | null;
  bloque_definitif_le: string | null;
  coproprietes: string[];
}

// ---------- Plans de règlement : sommes dues décidées en AG (tâche 143) ----------
export interface PlanReglementLigne {
  id: number;
  lot_id: number;
  lot_numero: string;
  libelle_ensemble: string;
  personne_id: number | null;
  personne_nom: string;
  personne_email: string;
  adresse: string;
  notification_postale: boolean;
  montant_du: number;
  verse: number;
  reste: number;
  echeance: string | null;
  rappel_actif: boolean;
  statut: string;
  statut_label: string;
  appel_id: number | null;
  appel_libelle: string;
  appel_exercice_id: number | null;
  appel_exercice_annee: number | null;
  appele: boolean;
  credit_impute: boolean;
}

export interface PlanReglementCreditResult {
  ligne_id: number;
  exercice_id: number;
  exercice_annee: number;
  credit: number;
  impute: number;
  avoirs: { id: number; appel_id: number; montant: number; libelle: string }[];
}

export interface AppelLettrage {
  id: number;
  libelle: string;
  nature: string;
  exercice_annee: number;
  date_echeance: string | null;
  restant_du: number;
}

export interface PlanReglement {
  id: number;
  libelle: string;
  resolution_id: number | null;
  ag_date: string | null;
  date_constat: string;
  echeance: string;
  statut: string;
  rappel_periodicite_mois: number;
  rappel_destinataires: string;
  rappel_j30: boolean;
  rappel_lendemain: boolean;
  lignes: PlanReglementLigne[];
  total_du: number;
  total_verse: number;
  total_reste: number;
  cree_le: string | null;
}

export interface PlanReglementEnsemble {
  lot_id: number;
  lot_numero: string;
  libelle: string;
  personne_id: number | null;
  personne_nom: string;
  personne_email: string;
  adresse: string;
  notification_postale: boolean;
}

export interface PlanReglementRappel {
  id: number;
  plan_id: number;
  ligne_id: number | null;
  lot_numero: string;
  personne_nom: string;
  email: string;
  type: string;
  jour: string | null;
  date_envoi: string;
  statut: string;
  reste: number;
  message: string;
}

export interface PlanReglementLigneTableau {
  plan_id: number;
  plan_libelle: string;
  plan_statut: string;
  ligne_id: number;
  montant_du: number;
  verse: number;
  reste: number;
  echeance: string | null;
  statut: string;
  statut_label: string;
  date_constat: string | null;
  appele: boolean;
}

export interface PlanReglementTableauBord {
  role: string;
  total_restant_du: number | null;
  nb_en_retard: number | null;
  prochaine_echeance: string | null;
  nb_plans_actifs: number | null;
  mes_lignes: PlanReglementLigneTableau[];
}

export interface PlanReglementApercu {
  destinataires: {
    ligne_id: number; nom: string; email: string; sujet: string; corps: string;
    reste: number; notification_postale: boolean;
  }[];
  sans_email: { ligne_id: number; nom: string }[];
}

export interface PlanReglementEnvoi {
  envoyes: number;
  sans_email: number;
  deja_envoyes: number;
  erreurs: string[];
}

export interface PlanReglementArrieresLigne {
  ligne_id: number;
  lot_id: number;
  lot_numero: string;
  personne_nom: string;
  montant: number;
  echeance: string | null;
  action: "creer" | "deja_appele" | "credit" | "nul";
  motif: string;
  appel_id: number | null;
}

export interface PlanReglementArrieres {
  exercice_id: number | null;
  exercice_annee: number | null;
  date_emission: string;
  lignes: PlanReglementArrieresLigne[];
  nb_crees: number;
  total: number;
  appels_crees: number;
}
