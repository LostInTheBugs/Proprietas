import { useEffect, useState } from "react";
import { NavLink } from "react-router";
import { api } from "../api";
import { Badge, Button, Card, Input, Modal, Select } from "./ui";
import { signalerErreur } from "../erreurs";

export interface ReleaseInfo { version: string; published_at: string; url: string; notes: string }
export interface UpdateState {
  current: string;
  mode: "server" | "desktop";
  latest: ReleaseInfo | null;
  available: boolean;
  changes: ReleaseInfo[];
  check: { last_at: number; error: string };
  request: { version: string; at: number; by: string; action: "update" | "rollback" | "oublier_precedente" } | null;
  applier: {
    installed: boolean; seen_at: number; result: string; applied: string; applied_at: number; backup: string;
    precedente: { version: string; image: boolean; octets: number | null } | null;
  };
  settings: { check_interval_s: number; auto_apply: boolean; ignorer_auto: string };
  diagnostic: {
    version: string; precedente: string; at: number;
    coherence: { ok?: boolean; anomalies?: number; erreur?: string;
      coproprietes?: { copropriete_id: number; nom: string; ok: boolean; anomalies: number }[] };
    copro: { statut: number; detail: string };
  } | null;
}

const INTERVALLES: [number, string][] = [
  [3600, "Toutes les heures"], [21600, "Toutes les 6 heures"], [43200, "Toutes les 12 heures"],
  [86400, "Une fois par jour"], [0, "Jamais (désactivé)"],
];

const mo = (octets: number | null) => (octets ? `${Math.round(octets / 1024 / 1024)} Mo` : "");
const quand = (ts: number) => (ts ? new Date(ts * 1000).toLocaleString("fr-FR") : "jamais");
const jour = (iso: string) => (iso ? new Date(iso).toLocaleDateString("fr-FR") : "");

/** Version installée (pied de la barre latérale). Publique : aucune connexion requise. */
export function VersionTag() {
  const [v, setV] = useState("");
  useEffect(() => { api.get<{ version: string }>("/version").then((r) => setV(r.version)).catch(() => { /* conservé : étiquette de version du pied de barre latérale, purement informative — un échec ne prive d'aucune donnée ni d'aucune action */ }); }, []);
  return v ? <p className="mt-2 text-[11px] text-slate-400">Proprietas {v}</p> : null;
}

/** Hook commun : l'utilisateur est-il administrateur de l'instance ? Si oui, état des mises à jour. */
function useUpdates() {
  const [admin, setAdmin] = useState(false);
  const [st, setSt] = useState<UpdateState | null>(null);
  useEffect(() => {
    api.get<{ instance_admin: boolean }>("/updates/me").then((r) => {
      setAdmin(r.instance_admin);
      if (r.instance_admin) api.get<UpdateState>("/admin/updates").then(setSt).catch(() => signalerErreur("Impossible de charger les mises à jour"));
    }).catch(() => signalerErreur("Impossible de charger l'état des mises à jour"));
  }, []);
  return { admin, st, setSt };
}

/** Bandeau en haut de page, visible des seuls administrateurs de l'instance. */
export function UpdatesBanner() {
  const { st } = useUpdates();
  if (!st?.available || !st.latest) return null;
  return (
    <div className="border-b border-indigo-200 bg-indigo-50 px-8 py-2 text-sm text-indigo-800">
      🆕 Proprietas {st.latest.version} est disponible (installée : {st.current}).{" "}
      <NavLink to="/settings" className="font-medium underline hover:text-indigo-900">
        Réglages → Mises à jour
      </NavLink>
    </div>
  );
}

/** Panneau « Mises à jour » de la page Réglages. */
export function UpdatesCard() {
  const { admin, st, setSt } = useUpdates();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showChanges, setShowChanges] = useState(false);
  const [confirmerRetour, setConfirmerRetour] = useState(false);
  if (!admin || !st) return null;

  async function call(fn: () => Promise<UpdateState>) {
    setBusy(true); setError("");
    try { setSt(await fn()); } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
    finally { setBusy(false); }
  }
  const reglages = (v: Partial<UpdateState["settings"]>) => call(() => api.put<UpdateState>("/admin/updates/settings", v));
  const applicateurActif = st.applier.installed && Date.now() / 1000 - st.applier.seen_at < 180;

  return (
    <Card title="Mises à jour" action={
      <Button variant="secondary" disabled={busy} onClick={() => call(() => api.post<UpdateState>("/admin/updates/check"))}>
        Vérifier maintenant
      </Button>
    }>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span>Version installée : <b>{st.current}</b></span>
          {st.available && st.latest
            ? <Badge color="indigo">{st.latest.version} disponible</Badge>
            : st.latest && <Badge color="green">à jour</Badge>}
        </div>
        <p className="text-xs text-slate-500">
          Dernière vérification : {quand(st.check.last_at)}
          {st.check.error && <span className="block text-red-600">Échec : {st.check.error}</span>}
        </p>
        {st.diagnostic && (
          <div className="space-y-1 rounded-lg border border-slate-200 px-3 py-2" data-diagnostic-maj>
            <p>
              Diagnostic après mise à jour du {quand(st.diagnostic.at)}
              {st.diagnostic.precedente ? <> (depuis <b>{st.diagnostic.precedente}</b>)</> : null} :{" "}
              {st.diagnostic.copro.statut === 200 && st.diagnostic.coherence.ok
                ? <Badge color="green">aucune anomalie</Badge>
                : <Badge color="red">à vérifier</Badge>}
            </p>
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-slate-600">
              <li>
                Contrôle de cohérence : {st.diagnostic.coherence.erreur
                  ? `échec (${st.diagnostic.coherence.erreur})`
                  : `${st.diagnostic.coherence.anomalies ?? 0} anomalie(s) sur ${st.diagnostic.coherence.coproprietes?.length ?? 0} copropriété(s)`}
              </li>
              <li>
                GET /api/copro : {st.diagnostic.copro.statut === 200
                  ? "200"
                  : `échec (${st.diagnostic.copro.statut || "?"}) ${st.diagnostic.copro.detail}`}
              </li>
            </ul>
          </div>
        )}

        {st.available && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setShowChanges(true)}>
              Voir les changements ({st.changes.length} version{st.changes.length > 1 ? "s" : ""})
            </Button>
            {st.mode === "server" && !st.request && (
              <Button disabled={busy || !applicateurActif}
                onClick={() => call(() => api.post<UpdateState>("/admin/updates/apply"))}>
                Mettre à jour vers {st.latest?.version}
              </Button>
            )}
            {st.mode === "desktop" && st.latest && (
              <a href={st.latest.url} target="_blank" rel="noreferrer"
                className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700">
                Télécharger {st.latest.version}
              </a>
            )}
          </div>
        )}

        {st.mode === "server" && st.applier.precedente && !st.request && (() => {
          const p = st.applier.precedente;
          return (
            <div className="space-y-2 rounded-lg border border-slate-200 px-3 py-2">
              <p>
                Version précédente conservée : <b>{p.version}</b>
                {p.image && p.octets ? <span className="text-slate-500"> (image de {mo(p.octets)} sur le serveur)</span> : null}
              </p>
              <p className="text-xs text-slate-500">
                Elle permet de revenir en arrière si la nouvelle version pose problème. Les plus anciennes sont
                supprimées automatiquement à chaque mise à jour.
                {!p.image && " Stratégie « build » : le retour arrière reconstruit cette version (plusieurs minutes)."}
              </p>
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" disabled={busy || !applicateurActif} onClick={() => setConfirmerRetour(true)}>
                  Revenir à {p.version}…
                </Button>
                <Button variant="ghost" disabled={busy || !applicateurActif}
                  onClick={() => call(() => api.post<UpdateState>("/admin/updates/oublier-precedente"))}>
                  Ne pas la conserver{p.image && p.octets ? ` (libère ${mo(p.octets)})` : ""}
                </Button>
              </div>
            </div>
          );
        })()}

        {st.request && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
            {st.request.action === "rollback" ? <>Retour à la version <b>{st.request.version}</b></>
              : st.request.action === "oublier_precedente" ? <>Suppression de la version <b>{st.request.version}</b></>
                : <>Mise à jour vers <b>{st.request.version}</b></>}{" "}
            demandé{st.request.action === "update" ? "e" : ""} par {st.request.by} le {quand(st.request.at)} :
            {st.request.action === "oublier_precedente"
              ? " l'applicateur du serveur va supprimer son image (moins d'une minute)."
              : " l'applicateur du serveur va sauvegarder la base puis redémarrer l'application (quelques minutes)."}{" "}
            <button className="font-medium underline" disabled={busy}
              onClick={() => call(() => api.del<UpdateState>("/admin/updates/request"))}>Annuler</button>
          </p>
        )}

        {st.mode === "server" && (
          <p className="text-xs text-slate-500">
            Applicateur du serveur :{" "}
            {applicateurActif
              ? <span className="text-emerald-600">actif</span>
              : <span className="text-red-600">{st.applier.installed ? `inactif depuis ${quand(st.applier.seen_at)}` : "non installé (voir README, section Mises à jour)"}</span>}
            {st.applier.result && <> · dernier résultat : {st.applier.result}</>}
            {st.applier.applied && <> ({st.applier.applied}, {quand(st.applier.applied_at)})</>}
            {st.applier.backup && <span className="block">Dernière sauvegarde : {st.applier.backup}</span>}
          </p>
        )}

        <div className="grid gap-3 border-t border-slate-100 pt-3 sm:grid-cols-2">
          <Select label="Vérification automatique" value={st.settings.check_interval_s} disabled={busy}
            onChange={(e) => reglages({ check_interval_s: Number(e.target.value) })}>
            {INTERVALLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
          {st.mode === "server" && (
            <label className="flex items-center gap-2 self-end pb-2 text-sm text-slate-600">
              <input type="checkbox" checked={st.settings.auto_apply} disabled={busy}
                onChange={(e) => reglages({ auto_apply: e.target.checked })} />
              Appliquer automatiquement les nouvelles versions (sauvegarde de la base avant chaque mise à jour)
            </label>
          )}
        </div>
        {st.mode === "server" && st.settings.auto_apply && st.settings.ignorer_auto && (
          <p className="text-xs text-amber-700">
            Après le retour arrière, l'application automatique ne réinstalle pas {st.settings.ignorer_auto} : elle
            reprendra avec la prochaine version, ou dès une mise à jour manuelle.
          </p>
        )}
        {error && <p className="text-xs text-red-600">{error}</p>}
      </div>

      <Modal open={confirmerRetour} title={`Revenir à ${st.applier.precedente?.version ?? ""}`} onClose={() => setConfirmerRetour(false)}>
        <div className="space-y-3 text-sm text-slate-700">
          <p>L'applicateur du serveur va, dans l'ordre :</p>
          <ol className="list-decimal space-y-1 pl-5">
            <li>sauvegarder la base de données ;</li>
            <li>annuler les changements de structure de la base apportés par {st.current} (les données saisies
              depuis la mise à jour sont gardées, sauf celles des champs ajoutés par cette version) ;</li>
            <li>relancer l'application en {st.applier.precedente?.version}.</li>
          </ol>
          <p className="text-xs text-slate-500">
            En cas d'échec, il revient à {st.current}. L'application est indisponible quelques minutes.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setConfirmerRetour(false)}>Annuler</Button>
            <Button disabled={busy} onClick={() => {
              setConfirmerRetour(false);
              call(() => api.post<UpdateState>("/admin/updates/rollback"));
            }}>Revenir à {st.applier.precedente?.version}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={showChanges} wide title={`Changements depuis ${st.current}`} onClose={() => setShowChanges(false)}>
        <div className="space-y-5">
          {st.changes.map((r) => (
            <div key={r.version}>
              <p className="text-sm font-semibold text-slate-800">
                {r.version} <span className="font-normal text-slate-500">· {jour(r.published_at)}</span>{" "}
                {r.url && <a href={r.url} target="_blank" rel="noreferrer" className="text-xs text-indigo-600 underline">sur GitHub</a>}
              </p>
              <pre className="mt-1 whitespace-pre-wrap font-sans text-xs text-slate-600">{r.notes || "(pas de notes)"}</pre>
            </div>
          ))}
        </div>
      </Modal>
    </Card>
  );
}

interface InstanceAdmin { id: number; email: string; prenom: string; nom: string }

/** Panneau « Administrateurs de l'instance » (Réglages) : qui peut piloter les mises à jour.
 *  Mode serveur uniquement ; en version de bureau, le syndic local est l'administrateur. */
export function InstanceAdminsCard({ myId }: { myId?: number }) {
  const { admin, st } = useUpdates();
  const [admins, setAdmins] = useState<InstanceAdmin[]>([]);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (admin && st?.mode === "server")
      api.get<InstanceAdmin[]>("/admin/instance-admins").then(setAdmins).catch(() => signalerErreur("Impossible de charger les administrateurs de l'instance"));
  }, [admin, st?.mode]);
  if (!admin || st?.mode !== "server") return null;

  async function call(fn: () => Promise<InstanceAdmin[]>) {
    setBusy(true); setError("");
    try { setAdmins(await fn()); setEmail(""); } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
    finally { setBusy(false); }
  }

  return (
    <Card title="Administrateurs de l'instance">
      <div className="space-y-3 text-sm">
        <p className="text-xs text-slate-500">
          Ils pilotent les mises à jour de l'application, pour toutes les copropriétés de cette instance.
          C'est distinct du rôle de syndic.
        </p>
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
          {admins.map((a) => (
            <li key={a.id} className="flex items-center justify-between gap-2 px-3 py-2">
              <span>
                {[a.prenom, a.nom].filter(Boolean).join(" ") || a.email}{" "}
                <span className="text-xs text-slate-500">{a.email}</span>
                {a.id === myId && <span className="ml-1 text-xs text-slate-400">(vous)</span>}
              </span>
              {a.id !== myId && (
                <button className="text-xs font-medium text-red-600 underline disabled:opacity-50" disabled={busy}
                  onClick={() => call(() => api.del<InstanceAdmin[]>(`/admin/instance-admins/${a.id}`))}>
                  Retirer
                </button>
              )}
            </li>
          ))}
        </ul>
        <form className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => { e.preventDefault(); if (email.trim()) call(() => api.post<InstanceAdmin[]>("/admin/instance-admins", { email })); }}>
          <div className="min-w-[16rem] flex-1">
            <Input label="Ajouter un administrateur (e-mail d'un compte existant)" type="email" value={email}
              onChange={(e) => setEmail(e.target.value)} placeholder="prenom.nom@exemple.fr" />
          </div>
          <Button type="submit" disabled={busy || !email.trim()}>Ajouter</Button>
        </form>
        {error && <p className="text-xs text-red-600">{error}</p>}
      </div>
    </Card>
  );
}
