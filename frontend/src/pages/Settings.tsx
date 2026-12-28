import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api";
import { useUser } from "../auth";
import type { Copro, Lot, Tresorerie, User } from "../types";
import { fmtDate, fmtEUR } from "../types";
import { ibanNonConforme } from "../iban";
import { Button, Card, Input, Modal, Select, Badge } from "../components/ui";
import { applyTheme, getStoredTheme, normalizeTheme, type Theme } from "../theme";
import { InstanceAdminsCard, UpdatesCard } from "../components/Updates";
import { ComptesBloquesCard } from "../components/Connexions";
import { ComptesACompleterCard, SauvegardeCard } from "../components/Sauvegarde";
import { EspaceStockageCard } from "../components/EspaceStockage";
import { RessourcesCard } from "../components/Ressources";
import { SupervisionCard } from "../components/Supervision";
import { DriveCard } from "../components/Drive";
import { nouvelleCle, useEnvoi } from "../useEnvoi";
import { signalerErreur } from "../erreurs";
import { CoherenceCard } from "../components/Coherence";

// Champs texte/booléens/nombreux du bloc « Copropriété » (bouton Enregistrer commun aux cartes
// Copropriété, Comptes bancaires et Fonds de travaux) : seuls ceux qui ont changé sont envoyés.
const CHAMPS_COPRO_BLOC: (keyof Copro)[] = [
  "nom", "adresse", "ville", "code_postal", "annee_construction",
  "fonds_travaux_actif", "fonds_travaux_taux_pct", "fonds_travaux_depuis", "fonds_travaux_compte",
  "compte_bancaire_separe", "compte_syndicat_titulaire", "compte_syndicat_banque",
  "compte_syndicat_bic", "fonds_travaux_titulaire", "fonds_travaux_banque", "fonds_travaux_iban",
  "fonds_travaux_bic", "fonds_travaux_type", "fonds_travaux_versement", "notes",
];

// null et "" sont la même chose pour un champ texte : rien à envoyer s'ils sont équivalents.
function valeurComparable(v: unknown): unknown {
  return v === null || v === undefined ? "" : v;
}

function champsModifies<T extends object>(actuel: T, reference: T | null, cles: (keyof T)[]): Partial<T> {
  const sortie: Partial<T> = {};
  for (const cle of cles) {
    if (valeurComparable(actuel[cle]) !== valeurComparable(reference ? reference[cle] : undefined)) {
      sortie[cle] = actuel[cle];
    }
  }
  return sortie;
}

// Erreur de chargement d'un onglet, avec son bouton « Réessayer » (tâche 158, point 6).
function ErreurChargement({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="space-y-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
      <p>{message}</p>
      <Button variant="secondary" onClick={onRetry}>Réessayer</Button>
    </div>
  );
}

export default function Settings() {
  const { user: me, refresh } = useUser();
  const isSyndic = me?.role === "syndic";
  const [copro, setCopro] = useState<Copro | null>(null);
  // Dernier état connu du serveur : sert au diff sale (n'envoyer que les champs modifiés, tâche 158).
  const [refCopro, setRefCopro] = useState<Copro | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  // Mes coordonnées (Réglages → Mes informations) — auto-édition PUT /auth/me.
  const [moi, setMoi] = useState({ prenom: "", nom: "", email: "", adresse: "", telephone: "" });
  const [moiSaved, setMoiSaved] = useState(false);
  // Mes lots : lots dont JE suis propriétaire — j'en règle l'occupation.
  const [mesLots, setMesLots] = useState<Lot[]>([]);
  // Comptes bancaires de la copropriété (Réglages → Trésorerie) — lecture seule.
  const [tresorerie, setTresorerie] = useState<Tresorerie | null>(null);
  // null = fermé ; { } = création ; { user } = édition de la fiche
  const [modal, setModal] = useState<null | { user?: User }>(null);
  const [params, setParams] = useSearchParams();
  const [adminInstance, setAdminInstance] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  // Erreurs de chargement PAR ONGLET (tâche 158, point 6) : la page et ses onglets s'affichent
  // toujours ; chaque onglet montre sa propre erreur et un bouton « Réessayer ».
  const [erreurCopro, setErreurCopro] = useState("");
  const [erreurUsers, setErreurUsers] = useState("");
  const [erreurTresorerie, setErreurTresorerie] = useState("");
  const [erreurAdmin, setErreurAdmin] = useState("");
  // Transfert interne compte du syndicat → compte du fonds de travaux (tâche 153, choix b).
  const [transfert, setTransfert] = useState({ date: new Date().toISOString().slice(0, 10), montant: "" });
  const [transfertMsg, setTransfertMsg] = useState("");
  const transfertEnvoi = useEnvoi();
  const [confirmationTransfert, setConfirmationTransfert] = useState<
    { cle: string; montant: number; tresorerie: Tresorerie } | null>(null);
  const [transfertAnnee, setTransfertAnnee] = useState<number | null>(null);
  // Invitation d'accès (e-mail ou courrier PDF) : résultat affiché au-dessus de la liste des comptes.
  const [invitation, setInvitation] = useState("");
  async function inviterParEmail(u: User) {
    setError(""); setInvitation("");
    try {
      await api.post(`/auth/users/${u.id}/invitation`);
      setInvitation(`Invitation envoyée à ${u.email}.`);
      await loadComptes();
    } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
  }
  const [smtpTest, setSmtpTest] = useState<{ ok: boolean; detail: string } | null>(null);
  const [smtpBusy, setSmtpBusy] = useState(false);
  // Serveur d'envoi de l'instance (COPRO_SMTP_* dans le .env) : repli des copropriétés sans serveur.
  const [smtpInstance, setSmtpInstance] = useState<{ configure: boolean; serveur: string; port: number; expediteur: string; adresse_publique: string } | null>(null);
  useEffect(() => {
    if (me?.role !== "syndic") return;
    api.get<typeof smtpInstance>("/smtp/instance").then(setSmtpInstance).catch(() => signalerErreur("Impossible de charger la configuration SMTP de l'instance"));
  }, [me?.role]);
  // Nouveau mot de passe SMTP (le mot de passe actuel n'est jamais renvoyé par le backend)
  const [smtpPassword, setSmtpPassword] = useState("");
  // Destinataire du test SMTP : par défaut l'adresse du compte connecté (issue #124).
  const [smtpTestTo, setSmtpTestTo] = useState("");
  useEffect(() => {
    const adresse = me?.email;
    if (adresse) setSmtpTestTo((v) => v || adresse);
  }, [me?.email]);
  const [prochaineDate, setProchaineDate] = useState<string | null>(null);
  // Thème d'affichage (préférence personnelle, conservée sur le compte)
  const [choixTheme, setChoixTheme] = useState<Theme>(getStoredTheme());
  useEffect(() => {
    if (me?.theme) setChoixTheme(normalizeTheme(me.theme));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [me?.theme]);

  async function loadComptes() {
    setErreurUsers("");
    try {
      setUsers(await api.get<User[]>("/auth/users"));
    } catch (e) {
      setErreurUsers(e instanceof Error ? e.message : "Erreur");
    }
  }

  // Voie postale (art. 42-1) : enregistrée à chaque clic, indépendamment des coordonnées.
  const [postale, setPostale] = useState(false);
  useEffect(() => { setPostale(!!me?.notification_postale); }, [me?.notification_postale]);
  // Onglet « Serveur » (mises à jour, administrateurs) : administrateurs de l'instance seulement
  // pour ses cartes ; l'onglet lui-même est aussi ouvert au syndic (tâche 158, point 6).
  async function chargerAdmin() {
    setErreurAdmin("");
    try {
      const r = await api.get<{ instance_admin: boolean }>("/updates/me");
      setAdminInstance(r.instance_admin);
    } catch (e) {
      setErreurAdmin(e instanceof Error ? e.message : "Erreur");
    }
  }
  useEffect(() => { chargerAdmin(); }, []);
  async function changerVoiePostale(v: boolean) {
    setError("");
    try {
      await api.put("/auth/me/voie-postale", { postale: v });
      setPostale(v);
      refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
  }

  async function saveMoi() {
    setError("");
    setMoiSaved(false);
    try {
      await api.put("/auth/me", moi);
      setMoiSaved(true);
      refresh(); // met à jour le nom affiché dans la barre latérale
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function majOccupation(lot: Lot, statut: string) {
    setError("");
    try {
      const maj = await api.put<Lot>(`/lots/${lot.id}/occupation`, { statut_occupation: statut });
      setMesLots((prev) => prev.map((x) => (x.id === lot.id ? { ...x, ...maj } : x)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function supprimerCompte(u: User) {
    if (!confirm(`Supprimer le compte de ${u.email} ? (tracé dans le journal d'audit)`)) return;
    try {
      await api.del(`/auth/users/${u.id}`);
      await loadComptes();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  function changerTheme(t: Theme) {
    setChoixTheme(t);
    applyTheme(t);
    api.post("/auth/theme", { theme: t }).catch(() => { /* conservé : préférence d'affichage (thème) déjà appliquée localement, sans donnée métier */ });
  }

  // Chargement de la copropriété (GET /copro) : son échec n'empêche plus la page ni les onglets
  // de s'afficher (tâche 158, point 6) ; l'erreur et « Réessayer » vivent dans les onglets qui en
  // dépendent (Copropriété, E-mails et relances).
  async function chargerCopro() {
    setErreurCopro("");
    try {
      const c = await api.get<Copro>("/copro");
      setCopro(c);
      setRefCopro(c);
      if (c.relance_auto) {
        api.get<{ prochaine: string | null }>("/relances/prochaine").then((r) => setProchaineDate(r.prochaine ? new Date(r.prochaine).toLocaleString("fr-FR", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) : null)).catch(() => signalerErreur("Impossible de charger la prochaine relance"));
      }
    } catch (e) {
      setErreurCopro(e instanceof Error ? e.message : "erreur serveur");
    }
  }
  useEffect(() => { chargerCopro(); }, []);

  // Comptes utilisateurs : chargés seulement pour le syndic (l'API refuse les
  // copropriétaires — et l'effet attend que le rôle soit connu).
  useEffect(() => {
    if (!isSyndic) return;
    loadComptes().catch(() => signalerErreur("Impossible de charger les comptes utilisateurs"));
  }, [isSyndic]);

  // Préremplissage de « Mes informations » à partir du compte connecté.
  useEffect(() => {
    if (!me) return;
    setMoi({ prenom: me.prenom ?? "", nom: me.nom ?? "", email: me.email ?? "",
             adresse: me.adresse ?? "", telephone: me.telephone ?? "" });
  }, [me?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // « Mes lots » : uniquement les lots dont je suis propriétaire.
  useEffect(() => {
    if (!me) return;
    api.get<Lot[]>("/lots").then((l) => setMesLots(l.filter((x) => x.proprietaire_id === me.id))).catch(() => signalerErreur("Impossible de charger vos lots"));
  }, [me?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Comptes bancaires de la copropriété : visibles par le copropriétaire
  // (le syndic les consulte/modifie dans ses propres cartes).
  async function chargerTresorerie() {
    setErreurTresorerie("");
    try {
      setTresorerie(await api.get<Tresorerie>("/copro/tresorerie"));
    } catch (e) {
      setErreurTresorerie(e instanceof Error ? e.message : "Erreur");
    }
  }
  useEffect(() => {
    if (!me || isSyndic) return;
    chargerTresorerie();
  }, [me?.id, isSyndic]); // eslint-disable-line react-hooks/exhaustive-deps

  // Tâche 158 (point 5) : la réponse d'un bloc ne remplace QUE les champs de ce bloc — les
  // saisies en cours dans les autres blocs (ville tapée puis « Enregistrer » des appels de fonds)
  // ne sont plus écrasées par le `setCopro(updated)` global d'avant.
  function appliquerBloc(updated: Copro, cles: (keyof Copro)[]) {
    const fusion = (base: Copro): Copro => {
      const copie = { ...base } as Record<string, unknown>;
      for (const cle of cles) copie[cle as string] = updated[cle];
      return copie as unknown as Copro;
    };
    setCopro((prev) => (prev ? fusion(prev) : updated));
    setRefCopro((prev) => fusion(prev ?? updated));
  }

  async function saveCopro() {
    if (!copro) return;
    setSaved(false);
    setError("");
    // Tâche 158 (points 2 et 4) : n'envoyer QUE les champs MODIFIÉS du bloc. L'ancien code
    // renvoyait tout le formulaire, dont un ancien IBAN non conforme en base, ce qui bloquait
    // l'enregistrement de la ville.
    const payload = champsModifies(copro, refCopro, [...CHAMPS_COPRO_BLOC]);
    const cles = Object.keys(payload) as (keyof Copro)[];
    if (cles.length === 0) { setSaved(true); return; }
    try {
      const updated = await api.put<Copro>("/copro", payload);
      appliquerBloc(updated, cles);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function ouvrirConfirmationTransfert() {
    setError(""); setTransfertMsg(""); setTransfertAnnee(null);
    const montant = Number(transfert.montant.replace(",", "."));
    if (!(montant > 0)) { setError("Montant du transfert invalide."); return; }
    try {
      const t = await api.get<Tresorerie>("/copro/tresorerie");
      setConfirmationTransfert({ cle: nouvelleCle(), montant, tresorerie: t });
    } catch (e) {
      const message = e instanceof Error ? e.message : "Erreur";
      setError(message);
      const annee = message.match(/Créez l'exercice (\d{4})/);
      setTransfertAnnee(annee ? Number(annee[1]) : null);
    }
  }

  async function confirmerTransfert() {
    if (!confirmationTransfert) return;
    const { cle, montant } = confirmationTransfert;
    setError(""); setTransfertMsg("");
    await transfertEnvoi.lancer(async () => {
      try {
        const m = await api.post<{ montant: number }>("/copro/transfert-fonds-travaux",
          { date: transfert.date, montant }, { "Idempotency-Key": cle });
        setConfirmationTransfert(null);
        setTransfertMsg(`Transfert de ${fmtEUR(m.montant)} enregistré vers le compte du fonds de travaux.`);
        setTransfert({ date: new Date().toISOString().slice(0, 10), montant: "" });
      } catch (e) {
        const message = e instanceof Error ? e.message : "Erreur";
        setError(message);
        const annee = message.match(/Créez l'exercice (\d{4})/);
        setTransfertAnnee(annee ? Number(annee[1]) : null);
        setConfirmationTransfert(null);
      }
    });
  }

  async function saveTransparence() {
    if (!copro) return;
    setError("");
    try {
      const updated = await api.put<Copro>("/copro", { transparence_comptes: copro.transparence_comptes ?? "prive" });
      appliquerBloc(updated, ["transparence_comptes"]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function saveAppels() {
    if (!copro) return;
    setSaved(false);
    setError("");
    try {
      const updated = await api.put<Copro>("/copro", {
        appel_jour_echeance: copro.appel_jour_echeance ?? 5,
        appel_mois_avance: copro.appel_mois_avance ?? 1,
        appel_nb_defaut: copro.appel_nb_defaut ?? 4,
      });
      appliquerBloc(updated, ["appel_jour_echeance", "appel_mois_avance", "appel_nb_defaut"]);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function saveRelanceAuto() {
    if (!copro) return;
    setSaved(false);
    setError("");
    try {
      const updated = await api.put<Copro>("/copro", {
        relance_auto: copro.relance_auto,
        relance_frequence: copro.relance_frequence,
        relance_jour: copro.relance_jour,
        relance_heure: copro.relance_heure,
        relance_minimum: copro.relance_minimum,
      });
      appliquerBloc(updated, ["relance_auto", "relance_frequence", "relance_jour", "relance_heure",
        "relance_minimum"]);
      setSaved(true);
      const r = await api.get<{ prochaine: string | null }>("/relances/prochaine");
      setProchaineDate(r.prochaine ? new Date(r.prochaine).toLocaleString("fr-FR", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) : null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function saveSmtp() {
    if (!copro) return;
    setSaved(false);
    setError("");
    try {
      const payload: Record<string, unknown> = {
        smtp_host: copro.smtp_host, smtp_port: copro.smtp_port,
        smtp_user: copro.smtp_user,
        email_expediteur: copro.email_expediteur, frontend_url: copro.frontend_url,
      };
      // Le mot de passe n'est jamais renvoyé par le backend : champ « nouveau
      // mot de passe » — vide = conserver l'existant.
      if (smtpPassword.trim()) payload.smtp_password = smtpPassword.trim();
      await api.put("/smtp/config", payload);
      setSmtpPassword("");
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function saveJitsi() {
    if (!copro) return;
    setSaved(false);
    setError("");
    try {
      const r = await api.put<Copro>("/copro", { jitsi_url: copro.jitsi_url ?? "" });
      appliquerBloc(r, ["jitsi_url"]);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function testSmtp() {
    if (!copro) return;
    setSmtpBusy(true);
    setSmtpTest(null);
    try {
      const payload: Record<string, unknown> = {
        smtp_host: copro.smtp_host, smtp_port: copro.smtp_port,
        smtp_user: copro.smtp_user,
        email_expediteur: copro.email_expediteur, frontend_url: copro.frontend_url,
      };
      if (smtpPassword.trim()) payload.smtp_password = smtpPassword.trim();
      payload.destinataire = smtpTestTo.trim();
      const res = await api.post<{ ok: boolean; detail: string }>("/smtp/test", payload);
      setSmtpTest(res);
    } catch (e) {
      setSmtpTest({ ok: false, detail: e instanceof Error ? e.message : "Erreur" });
    } finally {
      setSmtpBusy(false);
    }
  }

  // Onglets : la page devenait trop longue. L'onglet choisi est dans l'adresse (?onglet=…).
  // Tâche 158 (point 6) : la coquille et les onglets ne dépendent plus de /api/copro ; l'onglet
  // Serveur (mises à jour) est toujours accessible au syndic ou à l'administrateur de l'instance.
  const onglets: [string, string][] = [
    ["compte", "Mon compte"],
    ...(isSyndic ? [["copropriete", "Copropriété"], ["utilisateurs", "Utilisateurs"],
      ["emails", "E-mails et relances"], ["sauvegarde", "Sauvegarde et stockage"]] as [string, string][] : []),
    ...(isSyndic || adminInstance ? [["serveur", "Serveur"]] as [string, string][] : []),
  ];
  const onglet = onglets.some(([k]) => k === params.get("onglet")) ? params.get("onglet")! : "compte";
  const choisir = (k: string) => setParams(k === "compte" ? {} : { onglet: k }, { replace: true });

  // Copropriété non chargée : l'erreur (et « Réessayer ») s'affiche DANS l'onglet qui en a besoin,
  // jamais à la place de la page (la page Réglages et l'onglet Serveur restent utilisables).
  const blocCoproIndisponible = !copro ? (
    <Card title="Réglages de la copropriété">
      {erreurCopro ? (
        <ErreurChargement message={`Impossible de charger les réglages de la copropriété : ${erreurCopro}`}
          onRetry={() => chargerCopro()} />
      ) : (
        <p className="text-sm text-slate-500">Chargement des réglages de la copropriété…</p>
      )}
    </Card>
  ) : null;

  return (
    <div className="max-w-2xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-800">Réglages</h1>
        <p className="text-sm text-slate-500">{isSyndic ? "Copropriété, fonds de travaux et comptes utilisateurs" : "Affichage et préférences de votre compte"}</p>
      </div>

      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {saved && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">Modifications enregistrées ✓</p>}

      {onglets.length > 1 && (
        <div role="tablist" aria-label="Rubriques des réglages"
          className="flex flex-wrap gap-x-1 border-b border-slate-200">
          {onglets.map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={onglet === k} onClick={() => choisir(k)}
              className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${onglet === k
                ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
              {label}
            </button>
          ))}
        </div>
      )}

      {onglet === "compte" && (<>
      <Card title="Apparence">
        <div className="flex flex-wrap gap-2">
          {[
            ["system", "Système"],
            ["light", "Clair"],
            ["dark", "Sombre"],
          ].map(([value, label]) => (
            <Button
              key={value}
              variant={choixTheme === value ? "primary" : "secondary"}
              onClick={() => changerTheme(value as Theme)}
            >
              {label}
            </Button>
          ))}
        </div>
        <p className="mt-2 text-xs text-slate-500">
          « Système » suit le réglage clair / sombre de l'appareil. La préférence est conservée sur votre compte.
        </p>
      </Card>

      <Card title="Mes informations">
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <Input label="Prénom" value={moi.prenom} onChange={(e) => setMoi({ ...moi, prenom: e.target.value })} />
            <Input label="Nom" value={moi.nom} onChange={(e) => setMoi({ ...moi, nom: e.target.value })} />
          </div>
          <Input label="Email (pour la connexion)" type="email" value={moi.email} onChange={(e) => setMoi({ ...moi, email: e.target.value })} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Téléphone" value={moi.telephone} onChange={(e) => setMoi({ ...moi, telephone: e.target.value })} />
            <Input label="Adresse postale (mises en demeure)" value={moi.adresse} onChange={(e) => setMoi({ ...moi, adresse: e.target.value })} />
          </div>
          <div className="flex items-center gap-3">
            <Button onClick={saveMoi}>Enregistrer</Button>
            {moiSaved && <span className="text-sm text-emerald-700">Coordonnées enregistrées ✓</span>}
          </div>
          <p className="text-xs text-slate-500">
            Ces informations sont celles de votre compte : votre nom et votre adresse servent au
            syndic pour les courriers officiels (mise en demeure).
          </p>
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-1" checked={postale}
              onChange={(e) => changerVoiePostale(e.target.checked)} />
            <span>
              Je souhaite recevoir les notifications officielles (convocations, procès-verbaux, mises en
              demeure) par <b>lettre recommandée papier</b> plutôt que par lettre recommandée électronique
              (loi du 10 juillet 1965, art. 42-1).
              {postale && me?.notification_postale_depuis && (
                <span className="block text-xs text-slate-500">
                  Prise en compte à partir du {fmtDate(me.notification_postale_depuis)} (le 9e jour suivant la
                  demande, décret du 17 mars 1967, art. 64-4) ; d'ici là, la voie électronique reste valable.
                </span>
              )}
            </span>
          </label>
          <p className="text-xs text-slate-500">
            <a href="/api/auth/me/export" className="font-medium text-indigo-600 hover:underline">
              Télécharger mes données
            </a>{" "}
            (fichier JSON : profil, lots, décomptes, votes, courriers reçus, journal de vos actions —
            droit d'accès, RGPD art. 15).
          </p>
        </div>
      </Card>

      {mesLots.length > 0 && (
        <Card title="Mes lots">
          <div className="space-y-2">
            {mesLots.map((l) => (
              <div key={l.id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-100 px-3 py-2">
                <div>
                  <p className="text-sm font-medium text-slate-800">
                    Lot {l.numero}{l.designation ? ` — ${l.designation}` : ""}
                  </p>
                  <p className="text-xs text-slate-500">{l.tantiemes} millièmes</p>
                </div>
                <Select
                  aria-label={`Occupation du lot ${l.numero}`}
                  value={l.statut_occupation}
                  onChange={(e) => majOccupation(l, e.target.value)}
                  className="max-w-xs"
                >
                  <option value="">Non renseigné</option>
                  <option value="occupant">Propriétaire occupant (j'y habite)</option>
                  <option value="loue">Loué</option>
                  <option value="vacant">Vacant</option>
                </Select>
              </div>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Déclarez l'occupation de chacun de vos lots (vous pouvez en louer une partie seulement).
            Les noms des locataires ne sont jamais enregistrés (RGPD).
          </p>
        </Card>
      )}

      {!isSyndic && tresorerie && (
        <Card title="Trésorerie de la copropriété">
          <div className="space-y-2">
            <div className="rounded-lg border border-slate-100 px-3 py-2">
              <p className="text-xs text-slate-500">Compte bancaire séparé du syndicat</p>
              {(tresorerie.compte_syndicat_titulaire || tresorerie.compte_syndicat_banque) && (
                <p className="text-xs text-slate-500">
                  {[tresorerie.compte_syndicat_titulaire, tresorerie.compte_syndicat_banque].filter(Boolean).join(" — ")}
                </p>
              )}
              <p className="text-sm font-medium text-slate-800">
                {tresorerie.compte_bancaire_separe || "Non renseigné par le syndic"}
              </p>
              {tresorerie.compte_syndicat_bic && (
                <p className="text-xs text-slate-500">BIC : {tresorerie.compte_syndicat_bic}</p>
              )}
              <p className="text-sm text-slate-600">
                Montant porté au crédit :{" "}
                <span className="font-semibold text-slate-800">{fmtEUR(tresorerie.solde_compte)}</span>
              </p>
            </div>
            {tresorerie.fonds_travaux_actif && (
              <div className="rounded-lg border border-slate-100 px-3 py-2">
                <p className="text-xs text-slate-500">
                  Fonds de travaux — compte dédié
                  {tresorerie.fonds_travaux_type_label ? ` (${tresorerie.fonds_travaux_type_label})` : ""}
                  {" "}({tresorerie.fonds_travaux_taux_pct} % du budget)
                </p>
                {(tresorerie.fonds_travaux_titulaire || tresorerie.fonds_travaux_banque) && (
                  <p className="text-xs text-slate-500">
                    {[tresorerie.fonds_travaux_titulaire, tresorerie.fonds_travaux_banque].filter(Boolean).join(" — ")}
                  </p>
                )}
                <p className="text-sm font-medium text-slate-800">
                  {tresorerie.fonds_travaux_iban || tresorerie.fonds_travaux_compte || "Non renseigné par le syndic"}
                </p>
                {tresorerie.fonds_travaux_bic && (
                  <p className="text-xs text-slate-500">BIC : {tresorerie.fonds_travaux_bic}</p>
                )}
                {tresorerie.fonds_travaux_iban && (
                  <p className="text-xs text-slate-600">
                    {tresorerie.fonds_travaux_versement === "syndicat"
                      ? "Les copropriétaires versent le fonds de travaux sur le compte du syndicat ; le syndic le transfère ensuite sur ce compte."
                      : "Les copropriétaires versent le fonds de travaux directement sur ce compte."}
                  </p>
                )}
                <p className="text-sm text-slate-600">
                  Montant cumulé :{" "}
                  <span className="font-semibold text-slate-800">{fmtEUR(tresorerie.fonds_travaux_solde)}</span>
                </p>
              </div>
            )}
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Consultation seule — montants selon la comptabilité (encaissements − dépenses), tenus à jour
            par le syndic. Toute modification des comptes ou des montants reste au syndic.
          </p>
        </Card>
      )}

      {!isSyndic && !tresorerie && erreurTresorerie && (
        <Card title="Trésorerie de la copropriété">
          <ErreurChargement message={`Impossible de charger la trésorerie : ${erreurTresorerie}`}
            onRetry={() => chargerTresorerie()} />
        </Card>
      )}

      </>)}

      {onglet === "copropriete" && (copro ? (<>
      {isSyndic && (<Card title="Copropriété">
        <div className="space-y-3">
          <Input label="Nom" value={copro.nom} onChange={(e) => setCopro({ ...copro, nom: e.target.value })} />
          <Input label="Adresse" value={copro.adresse} onChange={(e) => setCopro({ ...copro, adresse: e.target.value })} />
          <div className="grid grid-cols-3 gap-3">
            <Input label="Code postal" value={copro.code_postal} onChange={(e) => setCopro({ ...copro, code_postal: e.target.value })} />
            <Input label="Ville" className="col-span-2" value={copro.ville} onChange={(e) => setCopro({ ...copro, ville: e.target.value })} />
          </div>
          <Input
            label="Année de construction"
            type="number"
            value={copro.annee_construction ?? ""}
            onChange={(e) => setCopro({ ...copro, annee_construction: e.target.value ? Number(e.target.value) : null })}
          />
          {isSyndic && <Button onClick={saveCopro}>Enregistrer</Button>}
        </div>
      </Card>)}

      {isSyndic && copro && (<Card title="Comptes bancaires">
        <div className="space-y-4">
          <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">
            Loi 65-557, art. 14-2-1 : les cotisations au fonds de travaux sont versées sur un compte bancaire
            <b> séparé, rémunéré</b>, au nom du syndicat. Les IBAN et BIC sont visibles des copropriétaires
            (ils en ont besoin pour payer) ; leur modification est réservée au syndic et chaque changement est
            inscrit au journal d'audit (ancienne et nouvelle valeur).
          </p>
          <div className="space-y-3">
            <h4 className="text-sm font-semibold text-slate-700">Compte du syndicat</h4>
            <div className="grid grid-cols-2 gap-3">
              <Input label="Titulaire" value={copro.compte_syndicat_titulaire ?? ""} onChange={(e) => setCopro({ ...copro, compte_syndicat_titulaire: e.target.value })} placeholder="Syndicat des copropriétaires…" />
              <Input label="Banque" value={copro.compte_syndicat_banque ?? ""} onChange={(e) => setCopro({ ...copro, compte_syndicat_banque: e.target.value })} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input label="IBAN" value={copro.compte_bancaire_separe ?? ""} onChange={(e) => setCopro({ ...copro, compte_bancaire_separe: e.target.value })} placeholder="FR76 3000 …" />
              <Input label="BIC" value={copro.compte_syndicat_bic ?? ""} onChange={(e) => setCopro({ ...copro, compte_syndicat_bic: e.target.value })} placeholder="BNPAFRPP" />
            </div>
            {ibanNonConforme(copro.compte_bancaire_separe) && (
              <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                IBAN existant non conforme, à corriger.
              </p>
            )}
          </div>
          <div className="space-y-3 border-t border-slate-100 pt-3">
            <h4 className="text-sm font-semibold text-slate-700">Compte du fonds de travaux</h4>
            <div className="grid grid-cols-2 gap-3">
              <Input label="Titulaire" value={copro.fonds_travaux_titulaire ?? ""} onChange={(e) => setCopro({ ...copro, fonds_travaux_titulaire: e.target.value })} placeholder="Syndicat des copropriétaires…" />
              <Input label="Banque" value={copro.fonds_travaux_banque ?? ""} onChange={(e) => setCopro({ ...copro, fonds_travaux_banque: e.target.value })} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input label="IBAN" value={copro.fonds_travaux_iban ?? ""} onChange={(e) => setCopro({ ...copro, fonds_travaux_iban: e.target.value })} placeholder="FR76 3000 …" />
              <Input label="BIC" value={copro.fonds_travaux_bic ?? ""} onChange={(e) => setCopro({ ...copro, fonds_travaux_bic: e.target.value })} placeholder="BNPAFRPP" />
            </div>
            {ibanNonConforme(copro.fonds_travaux_iban) && (
              <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                IBAN existant non conforme, à corriger.
              </p>
            )}
            <div className="grid grid-cols-2 gap-3">
              <Select label="Type de compte" value={copro.fonds_travaux_type ?? ""} onChange={(e) => setCopro({ ...copro, fonds_travaux_type: e.target.value })}>
                <option value="">Non renseigné</option>
                <option value="courant">Compte courant séparé</option>
                <option value="livret_a">Livret A</option>
                <option value="livret_autre">Autre livret d'épargne</option>
                <option value="terme">Compte à terme</option>
                <option value="autre">Autre</option>
              </Select>
              <div />
            </div>
            <Select label="Où les copropriétaires versent-ils le fonds de travaux ?" value={copro.fonds_travaux_versement ?? ""} onChange={(e) => setCopro({ ...copro, fonds_travaux_versement: e.target.value })}>
              <option value="">Automatique — livret : sur le compte du syndicat ; sinon : directement sur le compte du fonds de travaux</option>
              <option value="direct">(a) Directement sur le compte du fonds de travaux</option>
              <option value="syndicat">(b) Sur le compte du syndicat, le syndic transfère ensuite</option>
            </Select>
            <p className="text-xs leading-relaxed text-slate-500">
              Un livret A (ou un autre livret d'épargne) n'accepte en général <b>pas les virements de tiers</b> :
              les copropriétaires versent alors sur le compte du syndicat (choix par défaut pour un livret), et le
              syndic transfère ensuite sur le compte du fonds de travaux. Choisissez (a) pour un compte courant
              séparé : les appels indiquent alors les deux montants et les deux comptes.
            </p>
            <p className="text-xs leading-relaxed text-slate-500">
              IBAN validé côté serveur (clé modulo 97) et BIC (8 ou 11 caractères) ; une erreur de saisie refuse
              l'enregistrement (422). Les deux IBAN et BIC sont contrôlés à chaque enregistrement.
            </p>
          </div>
          {copro.compte_bancaire_modifie_le && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800">
              Dernière modification des coordonnées bancaires : {fmtDate(copro.compte_bancaire_modifie_le)} — les
              e-mails et PDF envoyés dans les 30 jours qui suivent portent l'avertissement « Les coordonnées
              bancaires ont changé le … ».
            </p>
          )}
          <Button onClick={saveCopro}>Enregistrer</Button>
          {(
            <div className="space-y-2 border-t border-slate-100 pt-3">
              <h4 className="text-sm font-semibold text-slate-700">Transfert vers le compte du fonds de travaux</h4>
              <p className="text-xs leading-relaxed text-slate-500">
                Quand les copropriétaires versent le fonds de travaux sur le compte du syndicat (choix b),
                enregistrez ici le virement vers le compte du fonds de travaux : la trésorerie du syndicat diminue
                et celle du fonds de travaux augmente, sans toucher aux comptes des copropriétaires.
              </p>
              <div className="grid grid-cols-3 gap-3">
                <Input label="Date" type="date" value={transfert.date} onChange={(e) => setTransfert({ ...transfert, date: e.target.value })} />
                <Input label="Montant (€)" type="number" step="0.01" value={transfert.montant} onChange={(e) => setTransfert({ ...transfert, montant: e.target.value })} />
                <div className="flex items-end">
                  <Button onClick={ouvrirConfirmationTransfert} disabled={!transfert.montant}>Enregistrer le transfert</Button>
                </div>
              </div>
              {transfertMsg && <p className="text-xs text-emerald-700">{transfertMsg}</p>}
              {transfertAnnee !== null && (
                <p className="text-xs text-rose-700">
                  {error}{" "}
                  <Link className="font-medium underline" to={`/comptes?nouvel-exercice=${transfertAnnee}`}>
                    Créer l'exercice {transfertAnnee}
                  </Link>
                </p>
              )}
            </div>
          )}
        </div>
      </Card>)}

      {isSyndic && (<Card title="Transparence des comptes">
        <div className="space-y-3">
          <Select label="Ce que les copropriétaires voient des comptes des autres"
            value={copro.transparence_comptes ?? "prive"}
            onChange={(e) => setCopro({ ...copro, transparence_comptes: e.target.value })}>
            <option value="prive">Privé (par défaut) — chacun ne voit que ses propres comptes</option>
            <option value="partage">Partagé — chacun voit la situation de tous les copropriétaires (montants seuls)</option>
          </Select>
          <p className="text-xs leading-relaxed text-slate-500">
            <b>Privé</b> : un copropriétaire connecté ne voit que ses lots et ses comptes. <b>Partagé</b> : il voit en
            plus un tableau « Situation de tous les copropriétaires » (nom, lots, appelé, réglé, reste, arriérés), et le
            syndic peut joindre ce tableau à l'e-mail d'échéancier. Montants seulement : jamais d'e-mail, de téléphone ni
            d'adresse d'autrui.
          </p>
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800">
            <b>RGPD</b> : les sommes dues par un copropriétaire sont une donnée personnelle. Les montrer aux autres
            suppose une base légale (intérêt légitime du syndicat à la transparence des comptes) et une information claire
            des personnes concernées. Une <b>décision d'assemblée générale</b> est recommandée avant d'activer le partage.
            Chaque changement est inscrit au journal d'audit (qui, quand, ancienne et nouvelle valeur).
          </p>
          <Button onClick={saveTransparence}>Enregistrer</Button>
        </div>
      </Card>)}

      {isSyndic && (<Card title="Appels de fonds">
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <Input label="Jour d'échéance du mois (1 à 28)" type="number" min={1} max={28}
              value={copro.appel_jour_echeance ?? 5}
              onChange={(e) => setCopro({ ...copro, appel_jour_echeance: Number(e.target.value) })} />
            <Input label="Émission : le 1er du mois, N mois avant la période" type="number" min={0} max={3}
              value={copro.appel_mois_avance ?? 1}
              onChange={(e) => setCopro({ ...copro, appel_mois_avance: Number(e.target.value) })} />
          </div>
          <Select label="Nombre d'appels par an par défaut"
            value={String(copro.appel_nb_defaut ?? 4)}
            onChange={(e) => setCopro({ ...copro, appel_nb_defaut: Number(e.target.value) })}>
            <option value="1">1 appel par an</option>
            <option value="2">2 appels par an (semestriel)</option>
            <option value="4">4 appels par an (trimestriel)</option>
            <option value="12">12 appels par an (mensuel)</option>
          </Select>
          <p className="text-xs leading-relaxed text-slate-500">
            Une mensualité paie les charges DU mois : l'appel est émis le 1er du mois, N mois avant le
            début de la période (par défaut 1 mois avant — l'appel de janvier 2027 est donc émis le
            01/12/2026) et payable le jour d'échéance réglé du premier mois de la période (par défaut le 5).
            Le nombre d'appels pré-remplit la régénération des appels et sert de valeur par défaut à la
            génération ; les appels déjà générés gardent leurs dates.
          </p>
          <Button onClick={saveAppels}>Enregistrer</Button>
        </div>
      </Card>)}

      {isSyndic && (<Card title="Réunion en ligne">
        <div className="space-y-3">
          <Input label="Serveur Jitsi (facultatif)" value={copro.jitsi_url ?? ""} placeholder="https://meet.jit.si (par défaut)"
            onChange={(e) => setCopro({ ...copro, jitsi_url: e.target.value })} />
          <p className="text-xs text-slate-500">
            Serveur des salles créées par le bouton « Créer une salle Jitsi » d'une AG. Vide : meet.jit.si, le service public
            de Jitsi (ou le serveur réglé pour l'instance). Pour installer votre propre serveur, voir docs/jitsi.md (profil
            « jitsi » de docker-compose, éteint par défaut).
          </p>
          <Button onClick={saveJitsi}>Enregistrer</Button>
        </div>
      </Card>)}

      {isSyndic && (<Card title="Fonds de travaux">
        <div className="space-y-3">
          <p className="rounded-lg bg-indigo-50 px-3 py-2 text-xs leading-relaxed text-indigo-800">
            <b>Obligation légale (France)</b> : fonds de travaux obligatoire dans les immeubles à destination totale
            ou partielle d'habitation, quel que soit le nombre de lots, passé 10 ans après la réception des travaux de
            construction (loi du 10 juillet 1965, art. 14-2-1). Cotisation annuelle minimale : 5 % du budget
            prévisionnel ; si un plan pluriannuel de travaux est adopté, au moins 2,5 % du montant de ses travaux et au
            moins 5 % du budget (le plus élevé des deux, les taux ne s'additionnent pas). Versement sur compte séparé,
            montant voté chaque année en AG.
          </p>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={copro.fonds_travaux_actif}
              onChange={(e) => setCopro({ ...copro, fonds_travaux_actif: e.target.checked })}
            />
            Fonds de travaux actif (inclus dans les appels de fonds)
          </label>
          <div className="grid grid-cols-2 gap-3">
            <Input
              label="Taux (%)"
              type="number"
              step="0.5"
              value={copro.fonds_travaux_taux_pct}
              onChange={(e) => setCopro({ ...copro, fonds_travaux_taux_pct: Number(e.target.value) })}
            />
            <Input
              label="Fonds de travaux depuis l'exercice"
              type="number"
              step="1"
              placeholder="Vide : toutes les années"
              value={copro.fonds_travaux_depuis ?? ""}
              onChange={(e) => setCopro({ ...copro, fonds_travaux_depuis: e.target.value === "" ? null : Number(e.target.value) })}
            />
          </div>
          <p className="text-xs text-slate-500">
            Aucune cotisation au fonds de travaux n'est due pour un exercice antérieur à cette année (fond mis en
            place plus tard). Vide : toutes les années.
          </p>
          <p className="text-xs text-slate-500">
            Le montant voté par exercice (Comptes, statut de l'exercice : « Cotisation fonds de travaux votée »)
            prime sur ce taux pour l'exercice où il est saisi : appels et régularisation de cette année-là
            utilisent ce montant, réparti aux tantièmes généraux.
          </p>
          {isSyndic && <Button onClick={saveCopro}>Enregistrer</Button>}
        </div>
      </Card>)}

      </>) : blocCoproIndisponible)}

      {onglet === "emails" && (copro ? (<>
      {isSyndic && (<Card title="Envoi des emails (convocations AG)">
        <div className="space-y-3">
          <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">
            Utilisé pour envoyer les convocations aux assemblées générales. Exemples : Gmail
            (<code className="text-slate-700">smtp.gmail.com:587</code> + mot de passe d'application), votre hébergeur,
            ou un serveur mailcow.
          </p>
          {smtpInstance?.configure && (
            <p className="rounded-lg bg-indigo-50 px-3 py-2 text-xs leading-relaxed text-indigo-800">
              {copro.smtp_host
                ? <>Cette copropriété utilise son propre serveur, ci-dessous. Videz le champ « Serveur SMTP » pour revenir à celui de l'instance (<strong>{smtpInstance.serveur}</strong>).</>
                : <>Les e-mails partent par le serveur de l'instance : <strong>{smtpInstance.serveur}:{smtpInstance.port}</strong>, expéditeur <strong>{smtpInstance.expediteur}</strong>. Rien à saisir ici, sauf pour utiliser un autre serveur.</>}
              {!copro.frontend_url && smtpInstance.adresse_publique && <> Adresse citée dans les e-mails : <strong>{smtpInstance.adresse_publique}</strong>.</>}
            </p>
          )}
          <div className="grid grid-cols-3 gap-3">
            <Input label="Serveur SMTP" value={copro.smtp_host} onChange={(e) => setCopro({ ...copro, smtp_host: e.target.value })} placeholder="smtp.example.fr" className="col-span-2" />
            <Input label="Port" type="number" value={copro.smtp_port} onChange={(e) => setCopro({ ...copro, smtp_port: Number(e.target.value) })} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Input label="Utilisateur" value={copro.smtp_user} onChange={(e) => setCopro({ ...copro, smtp_user: e.target.value })} placeholder="compte@example.fr" />
            <Input label="Nouveau mot de passe" type="password" value={smtpPassword} onChange={(e) => setSmtpPassword(e.target.value)} placeholder="Laisser vide pour conserver" autoComplete="new-password" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Input label="Expéditeur" value={copro.email_expediteur} onChange={(e) => setCopro({ ...copro, email_expediteur: e.target.value })} placeholder="syndic@votre-domaine.fr" />
            <Input label="Adresse publique de l'app" value={copro.frontend_url} onChange={(e) => setCopro({ ...copro, frontend_url: e.target.value })} placeholder="https://proprietas.cloudfr.net" />
          </div>
          <div>
            <Input label="Envoyer le test à" type="email" value={smtpTestTo}
              onChange={(e) => setSmtpTestTo(e.target.value)} placeholder="vous@votre-domaine.fr" />
            <p className="mt-1 text-xs text-slate-500">
              Le test part vers cette adresse (par défaut, celle de votre compte) — jamais vers l'expéditeur.
            </p>
          </div>
          {isSyndic && (
            <div className="flex gap-2">
              <Button onClick={saveSmtp}>Enregistrer la configuration</Button>
              <Button variant="secondary" onClick={testSmtp} disabled={smtpBusy}>
                {smtpBusy ? "Envoi…" : "Envoyer un email de test"}
              </Button>
            </div>
          )}
          {smtpTest && (
            <p className={`rounded-lg px-3 py-2 text-sm ${smtpTest.ok ? "bg-emerald-50 text-emerald-700" : "bg-red-50 text-red-700"}`}>
              {smtpTest.ok ? "✓ " : "✗ "}{smtpTest.detail}
            </p>
          )}
        </div>
      </Card>)}

      {isSyndic && (<Card title="Relances automatiques (cron)">
        <div className="space-y-3">
          <p className="rounded-lg bg-indigo-50 px-3 py-2 text-xs leading-relaxed text-indigo-800">
            Le serveur envoie tout seul les relances aux lots en retard, à la fréquence choisie.
            Un lot n'est relancé que s'il est en retard <b>et</b> n'a pas déjà été relancé depuis
            la dernière période. Il faut configurer l'envoi des emails (SMTP) ci-dessus.
          </p>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={copro.relance_auto}
              onChange={(e) => setCopro({ ...copro, relance_auto: e.target.checked })}
            />
            Activer les relances automatiques
          </label>
          <div className="grid grid-cols-3 gap-3">
            <Select
              label="Fréquence"
              value={copro.relance_frequence}
              onChange={(e) => setCopro({ ...copro, relance_frequence: e.target.value })}
            >
              <option value="hebdo">Hebdomadaire</option>
              <option value="mensuel">Mensuelle</option>
            </Select>
            {copro.relance_frequence === "hebdo" ? (
              <Select label="Jour de la semaine" value={String(copro.relance_jour)} onChange={(e) => setCopro({ ...copro, relance_jour: Number(e.target.value) })}>
                <option value="1">Lundi</option>
                <option value="2">Mardi</option>
                <option value="3">Mercredi</option>
                <option value="4">Jeudi</option>
                <option value="5">Vendredi</option>
                <option value="6">Samedi</option>
                <option value="7">Dimanche</option>
              </Select>
            ) : (
              <Input
                label="Jour du mois (1-28)"
                type="number"
                min={1}
                max={28}
                value={copro.relance_jour}
                onChange={(e) => setCopro({ ...copro, relance_jour: Math.min(28, Math.max(1, Number(e.target.value) || 1)) })}
              />
            )}
            <Select
              label="Heure"
              value={copro.relance_heure}
              onChange={(e) => setCopro({ ...copro, relance_heure: e.target.value })}
            >
              {Array.from({ length: 24 }, (_, h) => [0, 30].map((m) => (
                <option key={`${h}-${m}`} value={`${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`}>
                  {`${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`}
                </option>
              )))}
            </Select>
          </div>
          <Input
            label="Seuil de relance (€) — ne relancer que si le solde dépasse ce montant"
            type="number"
            step="1"
            min={0}
            value={copro.relance_minimum}
            onChange={(e) => setCopro({ ...copro, relance_minimum: Number(e.target.value) || 0 })}
          />
          {prochaineDate && (
            <p className="text-xs text-slate-500">
              ⏰ Prochaine relance automatique : <b className="text-slate-700">{prochaineDate}</b>
            </p>
          )}
          {isSyndic && <Button onClick={saveRelanceAuto}>Enregistrer</Button>}
        </div>
      </Card>)}

      </>) : blocCoproIndisponible)}

      {onglet === "sauvegarde" && (<>
      {isSyndic && <SauvegardeCard />}

      {isSyndic && <DriveCard />}

      {isSyndic && <EspaceStockageCard />}
      </>)}

      {!isSyndic && onglet === "compte" && (
        <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500">
          Les réglages de la copropriété (fonds de travaux, envoi des emails, relances automatiques,
          comptes utilisateurs) sont réservés au syndic.
        </p>
      )}

      {onglet === "utilisateurs" && isSyndic && erreurUsers && (
        <ErreurChargement message={`Impossible de charger les comptes utilisateurs : ${erreurUsers}`}
          onRetry={() => loadComptes()} />
      )}

      {onglet === "utilisateurs" && isSyndic && <ComptesACompleterCard onChanged={loadComptes} />}

      {onglet === "utilisateurs" && me?.role === "syndic" && (
        <Card
          title="Comptes utilisateurs"
          action={<Button onClick={() => setModal({})}>+ Ajouter</Button>}
        >
          <div className="space-y-2">
            {invitation && <p className="rounded-lg bg-indigo-50 px-3 py-2 text-sm text-indigo-800">{invitation}</p>}
            {users.map((u) => {
              return (
                <div key={u.id} className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2">
                  <div>
                    <p className="text-sm font-medium text-slate-800">
                      {[u.prenom, u.nom].filter(Boolean).join(" ")}
                      {u.id === me?.id && <span className="ml-2 text-xs font-normal text-slate-500">(vous)</span>}
                    </p>
                    <p className="text-xs text-slate-500">{u.email}</p>
                    {u.jamais_connecte && u.id !== me?.id && (
                      <p className="text-xs text-amber-700">
                        Jamais connecté{u.derniere_invitation ? ` · invité le ${fmtDate(u.derniere_invitation)}` : " · pas encore invité"}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    {u.notification_postale && <Badge color="amber">Voie postale</Badge>}
                    <Badge color={u.role === "syndic" ? "indigo" : "slate"}>
                      {u.role === "syndic" ? "Syndic" : "Copropriétaire"}
                    </Badge>
                    {u.jamais_connecte && u.id !== me?.id && (<>
                      <button onClick={() => inviterParEmail(u)} title="Envoyer le lien d'activation par e-mail (30 jours)"
                        className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50">
                        ✉️ Inviter
                      </button>
                      <a href={`/api/auth/users/${u.id}/invitation.pdf`} title="Courrier à imprimer, avec le QR code du lien (30 jours)"
                        onClick={() => window.setTimeout(loadComptes, 1500)}
                        className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50">
                        📄 Courrier
                      </a>
                    </>)}
                    <button
                      onClick={() => setModal({ user: u })}
                      className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50"
                    >
                      Modifier
                    </button>
                    {u.id !== me?.id && (
                      <button
                        onClick={() => supprimerCompte(u)}
                        className="ml-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50"
                      >
                        Supprimer
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
            <p className="pt-1 text-xs text-slate-500">
              Les copropriétaires peuvent consulter la situation de la copropriété. Seul le syndic peut modifier.
            </p>
          </div>
        </Card>
      )}

      {onglet === "serveur" && (<>
      {isSyndic && <CoherenceCard />}
      {erreurAdmin && (
        <ErreurChargement message={`Impossible de vérifier les droits d'administration : ${erreurAdmin}`}
          onRetry={() => chargerAdmin()} />
      )}
      {adminInstance ? (<>
        <RessourcesCard />
        <SupervisionCard />
        <UpdatesCard />
        <InstanceAdminsCard myId={me?.id} />
        <ComptesBloquesCard />
      </>) : (
        <Card title="Mises à jour">
          <p className="text-sm leading-relaxed text-slate-600">
            Les mises à jour de Proprietas sont pilotées par l'administrateur de l'instance : lui seul
            voit l'état des versions et peut lancer une mise à jour. Demandez-lui de vous tenir informé,
            ou signalez-lui la version que vous utilisez (elle figure en bas de la barre latérale).
          </p>
        </Card>
      )}
      </>)}

      {confirmationTransfert && (
        <Modal open title="Confirmer le transfert vers le fonds de travaux"
               onClose={() => setConfirmationTransfert(null)}>
          <div className="space-y-4 text-sm" data-modale="transfert">
            <p className="text-slate-600">
              Virement interne de <b className="tabular-nums">{fmtEUR(confirmationTransfert.montant)}</b> du compte
              du syndicat vers le compte du fonds de travaux, le {fmtDate(transfert.date)}. Aucun compte de
              copropriétaire n'est touché.
            </p>
            <table className="w-full text-sm" data-soldes-transfert>
              <thead>
                <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="py-1.5 font-medium">Compte</th>
                  <th className="py-1.5 text-right font-medium">Solde avant</th>
                  <th className="py-1.5 text-right font-medium">Solde après</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-slate-50" data-compte="syndicat">
                  <td className="py-1.5 text-slate-700">Compte du syndicat</td>
                  <td className="py-1.5 text-right tabular-nums">{fmtEUR(confirmationTransfert.tresorerie.solde_compte)}</td>
                  <td className="py-1.5 text-right tabular-nums font-medium">
                    {fmtEUR(confirmationTransfert.tresorerie.solde_compte - confirmationTransfert.montant)}
                  </td>
                </tr>
                <tr data-compte="fonds-travaux">
                  <td className="py-1.5 text-slate-700">Compte du fonds de travaux</td>
                  <td className="py-1.5 text-right tabular-nums">{fmtEUR(confirmationTransfert.tresorerie.fonds_travaux_solde)}</td>
                  <td className="py-1.5 text-right tabular-nums font-medium">
                    {fmtEUR(confirmationTransfert.tresorerie.fonds_travaux_solde + confirmationTransfert.montant)}
                  </td>
                </tr>
              </tbody>
            </table>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setConfirmationTransfert(null)}>Annuler</Button>
              <Button onClick={confirmerTransfert} disabled={transfertEnvoi.enCours}>
                {transfertEnvoi.enCours ? "Enregistrement…" : "Confirmer le transfert"}
              </Button>
            </div>
          </div>
        </Modal>
      )}
      {modal && (
        <UserModal
          item={modal.user}
          isSelf={modal.user?.id === me?.id}
          onClose={() => setModal(null)}
          onSaved={async (msg?: string) => { setModal(null); setInvitation(msg ?? ""); await loadComptes(); }}
          onError={setError}
        />
      )}
    </div>
  );
}

function UserModal({ item, isSelf, onClose, onSaved, onError }: {
  item?: User; isSelf?: boolean;
  onClose: () => void; onSaved: (message?: string) => void; onError: (e: string) => void;
}) {
  const [f, setF] = useState({
    prenom: item?.prenom ?? "",
    nom: item?.nom ?? "",
    email: item?.email ?? "",
    role: item?.role ?? "membre",
    adresse: item?.adresse ?? "",
    telephone: item?.telephone ?? "",
    password: "",
  });
  const [postale, setPostale] = useState(!!item?.notification_postale);
  const [recueLe, setRecueLe] = useState(new Date().toISOString().slice(0, 10));
  const [enAg, setEnAg] = useState(false);
  const [inviter, setInviter] = useState(true);   // création : envoyer l'invitation d'accès par e-mail
  const set = (k: keyof typeof f, v: string) => setF((prev) => ({ ...prev, [k]: v }));

  async function save() {
    if (!f.email.trim() || !f.nom.trim()) {
      onError("L'email et le nom sont requis");
      return;
    }
    if (!item && f.password && f.password.length < 6) {
      onError("Le mot de passe initial doit contenir au moins 6 caractères (ou laissez-le vide et invitez la personne)");
      return;
    }
    try {
      const payload = {
        email: f.email, nom: f.nom, prenom: f.prenom, role: f.role,
        adresse: f.adresse, telephone: f.telephone,
        password: f.password || null, // vide = mot de passe conservé (édition)
      };
      if (item) {
        await api.put(`/auth/users/${item.id}`, payload);
        if (postale !== !!item.notification_postale) {
          await api.put(`/auth/users/${item.id}/voie-postale`,
            postale ? { postale, recue_le: recueLe, en_assemblee: enAg } : { postale });
        }
      } else {
        const cree = await api.post<User>("/auth/users", payload);
        if (inviter && !f.password) {
          try {
            await api.post(`/auth/users/${cree.id}/invitation`);
            onSaved(`Compte créé et invitation envoyée à ${cree.email}. Pour un envoi postal : « 📄 Courrier » dans la liste.`);
          } catch (e) {
            onSaved(`Compte créé, mais l'e-mail n'est pas parti (${e instanceof Error ? e.message : "erreur"}). `
              + "Réessayez avec « ✉️ Inviter » ou imprimez le courrier (« 📄 Courrier »).");
          }
          return;
        }
        onSaved(f.password ? "" : "Compte créé. Invitez la personne avec « ✉️ Inviter » ou « 📄 Courrier ».");
        return;
      }
      onSaved();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }

  return (
    <Modal open title={item ? "Modifier l'utilisateur" : "Nouvel utilisateur"} onClose={onClose}>
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <Input label="Prénom" value={f.prenom} onChange={(e) => set("prenom", e.target.value)} placeholder="Jean" />
          <Input label="Nom" value={f.nom} onChange={(e) => set("nom", e.target.value)} placeholder="Dupont" />
        </div>
        <Input label="Email" type="email" value={f.email} onChange={(e) => set("email", e.target.value)} />
        <Select
          label="Rôle"
          value={f.role}
          onChange={(e) => set("role", e.target.value)}
          disabled={isSelf}
        >
          <option value="membre">Copropriétaire (consultation)</option>
          <option value="syndic">Syndic</option>
        </Select>
        {isSelf && (
          <p className="text-xs text-slate-500">Vous ne pouvez pas modifier votre propre rôle.</p>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Input label="Téléphone" value={f.telephone} onChange={(e) => set("telephone", e.target.value)} />
          <Input label="Adresse postale" value={f.adresse} onChange={(e) => set("adresse", e.target.value)} />
        </div>
        {item && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-1" checked={postale} onChange={(e) => setPostale(e.target.checked)} />
            <span>A demandé à recevoir les notifications par voie postale (LRAR) — art. 42-1</span>
          </label>
        )}
        {item && postale && !item.notification_postale && (
          <div className="grid grid-cols-2 items-end gap-3 rounded-lg bg-slate-50 p-2">
            <Input label="Demande reçue le" type="date" value={recueLe} onChange={(e) => setRecueLe(e.target.value)} />
            <label className="flex items-center gap-2 text-xs text-slate-700">
              <input type="checkbox" checked={enAg} onChange={(e) => setEnAg(e.target.checked)} />
              Formulée en assemblée générale (effet immédiat)
            </label>
            <p className="col-span-2 text-xs text-slate-500">
              Sinon, la demande prend effet le 9e jour suivant sa réception (décret, art. 64-4).
            </p>
          </div>
        )}
        {item?.notification_postale && item.notification_postale_depuis && (
          <p className="text-xs text-slate-500">Voie postale en vigueur à partir du {fmtDate(item.notification_postale_depuis)}.</p>
        )}
        <p className="text-xs text-slate-500">
          Le copropriétaire peut modifier lui-même ces coordonnées (Réglages → Mes informations) ;
          les lots se règlent dans « Lots &amp; occupants ».
        </p>
        {!item && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-1" checked={inviter && !f.password} disabled={!!f.password}
              onChange={(e) => setInviter(e.target.checked)} />
            <span>
              Envoyer l'invitation par e-mail : un lien personnel (30 jours) pour choisir son mot de passe, avec les
              explications. Un courrier PDF avec QR code est aussi disponible dans la liste des comptes.
            </span>
          </label>
        )}
        <Input
          label={item ? "Nouveau mot de passe (laisser vide pour conserver)" : "Mot de passe initial (facultatif : sinon, la personne le choisit grâce à l'invitation)"}
          type="password"
          value={f.password}
          onChange={(e) => set("password", e.target.value)}
          minLength={6}
          autoComplete="new-password"
        />
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save}>{item ? "Enregistrer" : "Créer"}</Button>
        </div>
      </div>
    </Modal>
  );
}
