import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api";
import { useUser } from "../auth";
import type {
  PlanReglement,
  PlanReglementApercu,
  PlanReglementArrieres,
  PlanReglementCreditResult,
  PlanReglementEnsemble,
  PlanReglementEnvoi,
  PlanReglementRappel,
} from "../types";
import { fmtDate, fmtDateTime, fmtEUR } from "../types";
import { Badge, Button, Card, Empty, Input, Modal, Select } from "../components/ui";

const STATUT_COULEUR: Record<string, "green" | "red" | "amber" | "slate" | "indigo"> = {
  a_jour: "green",
  en_cours: "indigo",
  en_retard: "red",
  credit: "slate",
  credit_impute: "green",
};

const LIBELLE_TYPE: Record<string, string> = {
  periodique: "Périodique",
  j30: "J-30 avant l'échéance",
  lendemain: "Lendemain de l'échéance",
  manuel: "Envoi manuel",
};

type LigneForm = {
  lot_id: number;
  libelle_ensemble: string;
  personne_nom: string;
  personne_email: string;
  notification_postale: boolean;
  montant: string;
  echeance: string;
  rappel_actif: boolean;
};

type LigneEdit = { id: number; lot_id: number; montant: string; echeance: string; rappel_actif: boolean };

function versLignesForm(ensembles: PlanReglementEnsemble[]): LigneForm[] {
  return ensembles.map((x) => ({
    lot_id: x.lot_id, libelle_ensemble: x.libelle, personne_nom: x.personne_nom,
    personne_email: x.personne_email, notification_postale: x.notification_postale,
    montant: "", echeance: "", rappel_actif: true,
  }));
}

function aujourdHui(): string {
  return new Date().toISOString().slice(0, 10);
}

/** Date proposée pour « Appeler les arriérés » : 1er janvier de l'année de l'échéance, ou le jour
 * même si c'est postérieur (on n'émet pas dans le passé). */
export function dateDefautArrieres(echeance: string | null, aujourdHuiIso: string = aujourdHui()): string {
  const annee = echeance ? Number(echeance.slice(0, 4)) : 0;
  if (!annee) return aujourdHuiIso;
  const premier = `${annee}-01-01`;
  return premier > aujourdHuiIso ? premier : aujourdHuiIso;
}

/** Une date d'émission n'est envoyée à l'aperçu que complète et plausible. */
export function dateEmissionComplete(valeur: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(valeur)) return false;
  const annee = Number(valeur.slice(0, 4));
  return annee >= 2000 && annee <= 2100;
}

export default function SommesDues() {
  const { user } = useUser();
  const isSyndic = user?.role === "syndic";
  const [params] = useSearchParams();
  const [plans, setPlans] = useState<PlanReglement[]>([]);
  const [selectionId, setSelectionId] = useState<number | null>(null);
  const [creation, setCreation] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [ensembles, setEnsembles] = useState<PlanReglementEnsemble[]>([]);
  const [lignesForm, setLignesForm] = useState<LigneForm[]>([]);
  const [form, setForm] = useState({
    libelle: "",
    resolution_id: null as number | null,
    date_constat: aujourdHui(),
    echeance: "",
    rappel_periodicite_mois: "0",
    rappel_destinataires: "tous",
    rappel_j30: true,
    rappel_lendemain: true,
  });
  const [edits, setEdits] = useState<LigneEdit[]>([]);
  const [rappels, setRappels] = useState<PlanReglementRappel[]>([]);
  const [apercu, setApercu] = useState<PlanReglementApercu | null>(null);
  const [apercuLigne, setApercuLigne] = useState<number | null>(null);
  const [arrieresOuvert, setArrieresOuvert] = useState(false);
  const [arrieresApercu, setArrieresApercu] = useState<PlanReglementArrieres | null>(null);
  const [arrieresErreur, setArrieresErreur] = useState("");
  const [arrieresChargement, setArrieresChargement] = useState(false);
  const [dateArrieres, setDateArrieres] = useState(aujourdHui());
  const [exercices, setExercices] = useState<{ id: number; annee: number; cloture?: boolean }[]>([]);
  const [creditLigne, setCreditLigne] = useState<{ ligneId: number; lot: string; nom: string; credit: number } | null>(null);
  const [creditAnnee, setCreditAnnee] = useState(String(new Date().getFullYear() + 1));

  const plan = plans.find((p) => p.id === selectionId) ?? null;

  const load = useCallback(async () => {
    const p = await api.get<PlanReglement[]>("/plans-reglement");
    setPlans(p);
    setSelectionId((cur) => cur ?? (p.length ? p[0].id : null));
  }, []);

  const loadRappels = useCallback(async (planId: number) => {
    if (!isSyndic) return;
    try {
      setRappels(await api.get<PlanReglementRappel[]>(`/plans-reglement/${planId}/rappels`));
    } catch {
      setRappels([]);
    }
  }, [isSyndic]);

  useEffect(() => {
    load()
      .then(async () => {
        const res = params.get("resolution");
        if (isSyndic && res) {
          setForm((f) => ({
            ...f,
            resolution_id: Number(res),
            libelle: params.get("libelle") ? `Sommes dues — ${params.get("libelle")}` : f.libelle,
          }));
          setCreation(true);
          try {
            const e = await api.get<PlanReglementEnsemble[]>("/plans-reglement/ensembles");
            setEnsembles(e);
            setLignesForm(versLignesForm(e));
          } catch {
            /* la liste se recharge au clic sur « Nouveau plan » */
          }
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Erreur"));
  }, [load, params, isSyndic]);

  useEffect(() => {
    if (plan) {
      setEdits(plan.lignes.map((l) => ({
        id: l.id, lot_id: l.lot_id, montant: String(l.montant_du),
        echeance: l.echeance ?? "", rappel_actif: l.rappel_actif,
      })));
      loadRappels(plan.id);
    }
  }, [plan?.id, plan?.lignes.length, loadRappels]);  // eslint-disable-line react-hooks/exhaustive-deps

  async function ouvrirCreation() {
    setError("");
    setMessage("");
    setCreation((c) => !c);
    if (ensembles.length === 0) {
      try {
        const e = await api.get<PlanReglementEnsemble[]>("/plans-reglement/ensembles");
        setEnsembles(e);
        setLignesForm(versLignesForm(e));
      } catch (err) {
        setError(err instanceof Error ? err.message : "Erreur");
      }
    }
  }

  async function creer() {
    setError("");
    if (!form.libelle.trim()) { setError("Le libellé du plan est obligatoire."); return; }
    if (!form.echeance) { setError("L'échéance est obligatoire."); return; }
    const lignes = lignesForm
      .filter((l) => l.montant.trim() !== "")
      .map((l) => ({
        lot_id: l.lot_id,
        montant_du: l.montant.replace(/\s/g, "").replace(",", "."),
        echeance: l.echeance || null,
        rappel_actif: l.rappel_actif,
      }));
    if (lignes.length === 0) { setError("Saisissez au moins un montant."); return; }
    setBusy(true);
    try {
      const res = await api.post<PlanReglement>("/plans-reglement", {
        libelle: form.libelle.trim(),
        resolution_id: form.resolution_id,
        date_constat: form.date_constat,
        echeance: form.echeance,
        rappel_periodicite_mois: Number(form.rappel_periodicite_mois),
        rappel_destinataires: form.rappel_destinataires,
        rappel_j30: form.rappel_j30,
        rappel_lendemain: form.rappel_lendemain,
        lignes,
      });
      setCreation(false);
      setSelectionId(res.id);
      setEnsembles([]);
      setLignesForm([]);
      await load();
      setMessage("Plan de règlement créé.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  async function enregistrerLignes() {
    if (!plan) return;
    setBusy(true);
    setError("");
    try {
      await api.put<PlanReglement>(`/plans-reglement/${plan.id}`, {
        lignes: edits.map((e) => ({
          lot_id: e.lot_id,
          montant_du: e.montant.replace(/\s/g, "").replace(",", "."),
          echeance: e.echeance || null,
          rappel_actif: e.rappel_actif,
        })),
      });
      await load();
      setMessage("Lignes enregistrées.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  async function basculerStatut() {
    if (!plan) return;
    setBusy(true);
    setError("");
    try {
      await api.put<PlanReglement>(`/plans-reglement/${plan.id}`, {
        statut: plan.statut === "actif" ? "clos" : "actif",
      });
      await load();
      setMessage(plan.statut === "actif" ? "Plan clos." : "Plan réactivé.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  async function ouvrirApercu(ligneId: number | null) {
    if (!plan) return;
    setBusy(true);
    setError("");
    try {
      const a = await api.post<PlanReglementApercu>(`/plans-reglement/${plan.id}/rappels/apercu`, {
        ligne_id: ligneId,
      });
      setApercu(a);
      setApercuLigne(ligneId);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  async function envoyer() {
    if (!plan) return;
    setBusy(true);
    setError("");
    try {
      const res = await api.post<PlanReglementEnvoi>(`/plans-reglement/${plan.id}/rappels/envoyer`, {
        ligne_id: apercuLigne,
      });
      setApercu(null);
      setMessage(
        `${res.envoyes} rappel(s) envoyé(s)` +
        (res.sans_email > 0 ? ` · ${res.sans_email} sans e-mail` : "") +
        (res.deja_envoyes > 0 ? ` · ${res.deja_envoyes} déjà envoyé(s) aujourd'hui` : "") +
        (res.erreurs.length > 0 ? ` · échec : ${res.erreurs.join(", ")}` : "")
      );
      await load();
      await loadRappels(plan.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  // Aperçu des arriérés : uniquement pour une date complète et plausible, 400 ms après la
  // dernière frappe. Une erreur s'affiche DANS la modale et ne la ferme jamais.
  useEffect(() => {
    if (!arrieresOuvert || !plan) return;
    setArrieresErreur("");
    setArrieresApercu(null);
    if (!dateEmissionComplete(dateArrieres)) { setArrieresChargement(false); return; }
    let annule = false;
    setArrieresChargement(true);
    const minuteur = window.setTimeout(async () => {
      try {
        const a = await api.get<PlanReglementArrieres>(
          `/plans-reglement/${plan.id}/arrieres/apercu?date_emission=${dateArrieres}`);
        if (!annule) { setArrieresApercu(a); setArrieresErreur(""); }
      } catch (e) {
        if (!annule) {
          setArrieresApercu(null);
          setArrieresErreur(e instanceof Error ? e.message : "Erreur");
        }
      } finally {
        if (!annule) setArrieresChargement(false);
      }
    }, 400);
    return () => { annule = true; window.clearTimeout(minuteur); };
  }, [arrieresOuvert, dateArrieres, plan?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

  function ouvrirArrieres() {
    setMessage("");
    setError("");
    setArrieresErreur("");
    setArrieresApercu(null);
    setDateArrieres(dateDefautArrieres(plan?.echeance ?? null));
    setArrieresOuvert(true);
  }

  function fermerArrieres() {
    setArrieresOuvert(false);
    setArrieresApercu(null);
    setArrieresErreur("");
    setArrieresChargement(false);
  }

  function changerDateArrieres(dateEmission: string) {
    setDateArrieres(dateEmission);
  }

  async function appelerArrieres() {
    if (!plan || arrieresErreur || arrieresChargement || !arrieresApercu) return;
    setBusy(true);
    setArrieresErreur("");
    try {
      const res = await api.post<PlanReglementArrieres>(`/plans-reglement/${plan.id}/arrieres/appeler`, {
        date_emission: dateArrieres,
      });
      setArrieresOuvert(false);
      setArrieresApercu(null);
      setMessage(
        res.appels_crees > 0
          ? `${res.appels_crees} appel(s) d'arriérés créé(s) dans l'exercice ${res.exercice_annee}`
          : "Aucun nouvel appel d'arriérés créé."
      );
      await load();
      await loadRappels(plan.id);
    } catch (e) {
      setArrieresErreur(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  function ouvrirCredit(l: PlanReglement["lignes"][number]) {
    setError("");
    setMessage("");
    setCreditLigne({ ligneId: l.id, lot: l.lot_numero, nom: l.personne_nom, credit: -l.montant_du });
    setCreditAnnee(String(new Date().getFullYear() + 1));
    api.get<{ id: number; annee: number; cloture?: boolean }[]>("/exercices")
      .then(setExercices)
      .catch(() => setExercices([]));
  }

  async function imputerCredit() {
    if (!plan || !creditLigne) return;
    setBusy(true);
    setError("");
    try {
      const res = await api.post<PlanReglementCreditResult>(
        `/plans-reglement/${plan.id}/lignes/${creditLigne.ligneId}/imputer-credit`,
        { exercice_annee: Number(creditAnnee) });
      setCreditLigne(null);
      setMessage(`Crédit de ${fmtEUR(res.credit)} imputé sur les provisions ${res.exercice_annee} ` +
        `(${res.avoirs.length} avoir(s) lettré(s)).`);
      await load();
      await loadRappels(plan.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  function celluleAppel(l: PlanReglement["lignes"][number]) {
    if (l.appel_id) {
      return (
        <a href={l.appel_exercice_id ? `/comptes?exercice=${l.appel_exercice_id}` : "/comptes"}
           className="font-medium text-indigo-600 hover:underline" data-appel={l.appel_id}>
          Appel #{l.appel_id}{l.appel_exercice_annee ? ` (${l.appel_exercice_annee})` : ""}
        </a>
      );
    }
    if (l.montant_du < 0) return <span className="text-slate-400">—</span>;
    return (
      <span className="text-slate-500" data-appel="non-appele">
        Non appelé
        {l.montant_du > 0 && (
          <span className="block text-amber-700">non encore appelé : versements estimés</span>
        )}
      </span>
    );
  }

  // ----- copropriétaire : ses lignes uniquement (le serveur les filtre déjà)
  if (!isSyndic) {
    const mesLignes = plans.flatMap((p) => p.lignes.map((l) => ({ plan: p, l })));
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-bold text-slate-800">Suivi des sommes dues</h1>
          <p className="text-sm text-slate-500">Sommes constatées en assemblée générale et échéance de règlement.</p>
        </div>
        {mesLignes.length === 0 ? (
          <Empty text="Aucune somme due au titre d'un plan de règlement." />
        ) : (
          <Card title="Ma situation">
            <div className="overflow-x-auto">
              <table className="w-full text-sm" data-table="mes-sommes-dues">
                <thead>
                  <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="px-3 py-2 font-medium">Plan</th>
                    <th className="px-3 py-2 text-right font-medium">Montant dû</th>
                    <th className="px-3 py-2 text-right font-medium">Versé</th>
                    <th className="px-3 py-2 text-right font-medium">Reste</th>
                    <th className="px-3 py-2 font-medium">Échéance</th>
                    <th className="px-3 py-2 font-medium">Appel</th>
                    <th className="px-3 py-2 font-medium">Statut</th>
                  </tr>
                </thead>
                <tbody>
                  {mesLignes.map(({ plan: p, l }) => (
                    <tr key={`${p.id}-${l.id}`} data-ligne={l.id} data-montant={l.reste}
                        className="border-b border-slate-50 last:border-0">
                      <td className="px-3 py-2">
                        <span className="font-medium text-slate-700">{p.libelle}</span>
                        <span className="block text-xs text-slate-400">constat du {fmtDate(p.date_constat)}</span>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">{fmtEUR(l.montant_du)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{fmtEUR(l.verse)}</td>
                      <td className="px-3 py-2 text-right font-semibold tabular-nums">
                        <span className={l.reste > 0.005 ? "text-red-600" : "text-emerald-700"}>{fmtEUR(l.reste)}</span>
                      </td>
                      <td className="px-3 py-2 text-slate-600">{l.echeance ? fmtDate(l.echeance) : "—"}</td>
                      <td className="px-3 py-2 text-xs">{celluleAppel(l)}</td>
                      <td className="px-3 py-2">
                        <Badge color={STATUT_COULEUR[l.statut] ?? "slate"}>{l.statut_label}</Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
      </div>
    );
  }

  const parCourrier = plan ? plan.lignes.filter((l) => l.notification_postale && l.statut === "en_retard") : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-800">Suivi des sommes dues</h1>
          <p className="text-sm text-slate-500">
            Plans de règlement décidés en AG : avancement, rappels et courriers.
          </p>
        </div>
        <Button onClick={ouvrirCreation} data-bouton="nouveau-plan">
          {creation ? "Fermer le formulaire" : "Nouveau plan de règlement"}
        </Button>
      </div>

      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {message && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{message}</p>}

      {creation && (
        <Card title="Nouveau plan de règlement" className="text-sm">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Input label="Libellé" value={form.libelle}
                   onChange={(e) => setForm({ ...form, libelle: e.target.value })}
                   placeholder="ex. Sommes dues au 12/12/2026" />
            <Input label="Date du constat" type="date" value={form.date_constat}
                   onChange={(e) => setForm({ ...form, date_constat: e.target.value })} />
            <Input label="Échéance" type="date" value={form.echeance}
                   onChange={(e) => setForm({ ...form, echeance: e.target.value })} />
            <Select label="Rappel périodique" value={form.rappel_periodicite_mois}
                    onChange={(e) => setForm({ ...form, rappel_periodicite_mois: e.target.value })}>
              <option value="0">Aucun</option>
              <option value="1">Tous les mois</option>
              <option value="2">Tous les 2 mois</option>
              <option value="3">Tous les 3 mois</option>
              <option value="6">Tous les 6 mois</option>
            </Select>
            <Select label="Destinataires des rappels" value={form.rappel_destinataires}
                    onChange={(e) => setForm({ ...form, rappel_destinataires: e.target.value })}>
              <option value="tous">Tous les débiteurs</option>
              <option value="selection">Une sélection (cases de chaque ligne)</option>
            </Select>
            <label className="flex items-center gap-2 self-end text-xs text-slate-600">
              <input type="checkbox" checked={form.rappel_j30}
                     onChange={(e) => setForm({ ...form, rappel_j30: e.target.checked })} />
              Rappel J-30 avant l'échéance
            </label>
            <label className="flex items-center gap-2 self-end text-xs text-slate-600">
              <input type="checkbox" checked={form.rappel_lendemain}
                     onChange={(e) => setForm({ ...form, rappel_lendemain: e.target.checked })} />
              Rappel le lendemain de l'échéance
            </label>
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Saisissez un montant positif pour une somme due au syndicat, négatif pour un crédit du
            copropriétaire. Laissez vide pour exclure une ligne. L'échéance d'une ligne peut différer
            de l'échéance commune ; par défaut elle prend celle du plan.
          </p>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-sm" data-table="saisie-plan">
              <thead>
                <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="px-2 py-2 font-medium">Ensemble</th>
                  <th className="px-2 py-2 font-medium">Propriétaire</th>
                  <th className="px-2 py-2 text-right font-medium">Montant dû (€)</th>
                  <th className="px-2 py-2 font-medium">Échéance</th>
                  <th className="px-2 py-2 font-medium">Rappel</th>
                </tr>
              </thead>
              <tbody>
                {lignesForm.map((l, i) => (
                  <tr key={l.lot_id} className="border-b border-slate-50 last:border-0">
                    <td className="px-2 py-2 font-medium text-slate-700">{l.libelle_ensemble}</td>
                    <td className="px-2 py-2 text-slate-600">
                      {l.personne_nom}
                      {l.notification_postale && <Badge color="amber">voie postale</Badge>}
                    </td>
                    <td className="px-2 py-2 text-right">
                      <input className="w-28 rounded-lg border border-slate-300 px-2 py-1 text-right tabular-nums"
                             inputMode="decimal" placeholder="0,00" value={l.montant}
                             data-champ={`montant-${l.lot_id}`}
                             onChange={(e) => setLignesForm(lignesForm.map((x, j) => j === i ? { ...x, montant: e.target.value } : x))} />
                    </td>
                    <td className="px-2 py-2">
                      <input type="date" className="rounded-lg border border-slate-300 px-2 py-1"
                             value={l.echeance} data-champ={`echeance-${l.lot_id}`}
                             onChange={(e) => setLignesForm(lignesForm.map((x, j) => j === i ? { ...x, echeance: e.target.value } : x))} />
                    </td>
                    <td className="px-2 py-2">
                      <input type="checkbox" checked={l.rappel_actif}
                             onChange={(e) => setLignesForm(lignesForm.map((x, j) => j === i ? { ...x, rappel_actif: e.target.checked } : x))} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex justify-end">
            <Button disabled={busy} onClick={creer} data-bouton="creer-plan">Créer le plan de règlement</Button>
          </div>
        </Card>
      )}

      <Card title="Plans de règlement">
        {plans.length === 0 ? (
          <Empty text="Aucun plan de règlement. Créez-en un depuis une résolution d'AG ou avec « Nouveau plan de règlement »." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="px-2 py-2 font-medium">Plan</th>
                  <th className="px-2 py-2 font-medium">Constat</th>
                  <th className="px-2 py-2 font-medium">Échéance</th>
                  <th className="px-2 py-2 text-right font-medium">Montant dû</th>
                  <th className="px-2 py-2 text-right font-medium">Versé</th>
                  <th className="px-2 py-2 text-right font-medium">Reste</th>
                  <th className="px-2 py-2 font-medium">Statut</th>
                  <th className="px-2 py-2" />
                </tr>
              </thead>
              <tbody>
                {plans.map((p) => (
                  <tr key={p.id} data-plan={p.id}
                      className={`border-b border-slate-50 last:border-0 ${selectionId === p.id ? "bg-indigo-50/50" : ""}`}>
                    <td className="px-2 py-2 font-medium text-slate-800">{p.libelle}</td>
                    <td className="px-2 py-2 text-slate-600">{fmtDate(p.date_constat)}</td>
                    <td className="px-2 py-2 text-slate-600">{fmtDate(p.echeance)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{fmtEUR(p.total_du)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{fmtEUR(p.total_verse)}</td>
                    <td className="px-2 py-2 text-right font-semibold tabular-nums text-red-600">{fmtEUR(p.total_reste)}</td>
                    <td className="px-2 py-2">
                      <Badge color={p.statut === "actif" ? "green" : "slate"}>{p.statut === "actif" ? "Actif" : "Clos"}</Badge>
                    </td>
                    <td className="px-2 py-2 text-right">
                      <button className="rounded-lg px-2 py-1 text-xs font-medium text-indigo-600 hover:bg-indigo-50"
                              onClick={() => setSelectionId(p.id)}>Ouvrir</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {plan && (
        <Card
          title={`Plan — ${plan.libelle}`}
          action={
            <div className="flex flex-wrap items-center gap-2">
              {plan.statut === "actif" && (
                <Button variant="secondary" disabled={busy} onClick={ouvrirArrieres} data-bouton="appeler-arrieres">
                  Appeler les arriérés
                </Button>
              )}
              {plan.statut === "actif" && (
                <Button variant="secondary" disabled={busy} onClick={() => ouvrirApercu(null)} data-bouton="apercu-rappel">
                  Aperçu du rappel
                </Button>
              )}
              {plan.statut === "actif" && (
                <a className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                   href={`/api/plans-reglement/${plan.id}/courriers.pdf`} data-bouton="courriers-pdf">
                  Courriers groupés (PDF)
                </a>
              )}
              <Button variant="secondary" disabled={busy} onClick={basculerStatut} data-bouton="statut-plan">
                {plan.statut === "actif" ? "Clore le plan" : "Réactiver"}
              </Button>
            </div>
          }
        >
          <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
            <span>Constat du <b>{fmtDate(plan.date_constat)}</b></span>
            {plan.ag_date && <span>· AG du <b>{fmtDate(plan.ag_date)}</b></span>}
            <span>· Échéance <b>{fmtDate(plan.echeance)}</b></span>
            <span>· Rappel : {plan.rappel_periodicite_mois === 0 ? "aucun rappel périodique" : `tous les ${plan.rappel_periodicite_mois} mois`}
              {plan.rappel_j30 ? " · J-30" : ""}{plan.rappel_lendemain ? " · lendemain de l'échéance" : ""}
              {plan.rappel_destinataires === "tous" ? " · tous les débiteurs" : " · sélection"}</span>
          </div>
          {parCourrier.length > 0 && (
            <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800" data-bloc="a-envoyer-par-courrier">
              À envoyer par courrier (voie postale demandée) : {parCourrier.map((l) => l.personne_nom).join(", ")}
            </p>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-table="lignes-plan">
              <thead>
                <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="px-2 py-2 font-medium">Ensemble</th>
                  <th className="px-2 py-2 font-medium">Propriétaire</th>
                  <th className="px-2 py-2 text-right font-medium">Montant dû (€)</th>
                  <th className="px-2 py-2 text-right font-medium">Versé</th>
                  <th className="px-2 py-2 text-right font-medium">Reste</th>
                  <th className="px-2 py-2 font-medium">Échéance</th>
                  <th className="px-2 py-2 font-medium">Statut</th>
                  <th className="px-2 py-2 font-medium">Appel</th>
                  <th className="px-2 py-2 font-medium">Rappel</th>
                  <th className="px-2 py-2" />
                </tr>
              </thead>
              <tbody>
                {plan.lignes.map((l) => {
                  const edit = edits.find((e) => e.id === l.id);
                  return (
                    <tr key={l.id} data-ligne={l.id} data-montant={l.reste}
                        className="border-b border-slate-50 last:border-0">
                      <td className="px-2 py-2 font-medium text-slate-700">{l.libelle_ensemble}</td>
                      <td className="px-2 py-2 text-slate-600">
                        {l.personne_nom}
                        {l.personne_email && <span className="block text-xs text-slate-400">{l.personne_email}</span>}
                        {l.notification_postale && <Badge color="amber">voie postale</Badge>}
                      </td>
                      <td className="px-2 py-2 text-right">
                        <input className="w-28 rounded-lg border border-slate-300 px-2 py-1 text-right tabular-nums"
                               inputMode="decimal" value={edit?.montant ?? ""}
                               data-champ={`montant-${l.id}`}
                               onChange={(e) => setEdits(edits.map((x) => x.id === l.id ? { ...x, montant: e.target.value } : x))} />
                      </td>
                      <td className="px-2 py-2 text-right tabular-nums text-slate-600">{fmtEUR(l.verse)}</td>
                      <td className="px-2 py-2 text-right font-semibold tabular-nums">
                        <span className={l.reste > 0.005 ? "text-red-600" : "text-emerald-700"}>{fmtEUR(l.reste)}</span>
                      </td>
                      <td className="px-2 py-2">
                        <input type="date" className="rounded-lg border border-slate-300 px-2 py-1"
                               value={edit?.echeance ?? ""} data-champ={`echeance-${l.id}`}
                               onChange={(e) => setEdits(edits.map((x) => x.id === l.id ? { ...x, echeance: e.target.value } : x))} />
                      </td>
                      <td className="px-2 py-2">
                        <Badge color={STATUT_COULEUR[l.statut] ?? "slate"}>{l.statut_label}</Badge>
                      </td>
                      <td className="px-2 py-2 text-xs">{celluleAppel(l)}</td>
                      <td className="px-2 py-2">
                        <input type="checkbox" checked={edit?.rappel_actif ?? true} title="Destinataire d'un rappel"
                               onChange={(e) => setEdits(edits.map((x) => x.id === l.id ? { ...x, rappel_actif: e.target.checked } : x))} />
                      </td>
                      <td className="px-2 py-2 text-right whitespace-nowrap">
                        {plan.statut === "actif" && l.montant_du < 0 && !l.credit_impute && (
                          <button className="rounded-lg px-2 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-50"
                                  onClick={() => ouvrirCredit(l)} data-bouton={`imputer-credit-${l.id}`}>
                            Imputer sur les provisions
                          </button>
                        )}
                        {plan.statut === "actif" && l.statut !== "credit" && l.statut !== "credit_impute" && l.reste > 0.005 && (
                          <button className="rounded-lg px-2 py-1 text-xs font-medium text-indigo-600 hover:bg-indigo-50"
                                  onClick={() => ouvrirApercu(l.id)} data-bouton={`rappel-ligne-${l.id}`}>
                            Rappel
                          </button>
                        )}
                        {l.statut !== "credit" && l.reste > 0.005 && (
                          <a className="rounded-lg px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100"
                             href={`/api/plans-reglement/${plan.id}/courriers.pdf?ligne_id=${l.id}`}>
                            PDF
                          </a>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex justify-end">
            <Button variant="secondary" disabled={busy} onClick={enregistrerLignes} data-bouton="enregistrer-lignes">
              Enregistrer les lignes
            </Button>
          </div>
        </Card>
      )}

      {plan && isSyndic && (
        <Card title="Historique des rappels">
          {rappels.length === 0 ? (
            <Empty text="Aucun rappel envoyé pour ce plan." />
          ) : (
            <ul className="space-y-1.5 text-sm">
              {rappels.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-slate-700">{r.personne_nom || r.email}</span>
                  <span className="text-xs text-slate-400">{r.email}</span>
                  <Badge color="slate">{LIBELLE_TYPE[r.type] ?? r.type}</Badge>
                  <span className="text-xs text-slate-500">lot {r.lot_numero}</span>
                  <span className="font-semibold tabular-nums text-slate-700">{fmtEUR(r.reste)}</span>
                  <span className="ml-auto text-xs text-slate-400">{fmtDateTime(r.date_envoi)}</span>
                  {r.statut === "envoye" ? <Badge color="green">envoyé</Badge> : <Badge color="red">erreur</Badge>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      <Modal open={creditLigne !== null} title="Imputer le crédit sur les provisions"
             onClose={() => setCreditLigne(null)}>
        {creditLigne && (
          <div className="space-y-4 text-sm">
            <p className="text-slate-600">
              Crédit de <b className="tabular-nums">{fmtEUR(creditLigne.credit)}</b> pour{" "}
              <b>{creditLigne.nom}</b> (lot {creditLigne.lot}). Un avoir interne hors banque réduira
              ses provisions non payées de l'exercice choisi, dans l'ordre d'échéance, jusqu'à
              épuisement du crédit. Aucun mouvement bancaire n'est créé.
            </p>
            <Select label="Exercice des provisions" value={creditAnnee}
                    onChange={(e) => setCreditAnnee(e.target.value)} data-champ="exercice-credit">
              {(exercices.length > 0 ? exercices : [{ id: 0, annee: Number(creditAnnee) }]).map((ex) => (
                <option key={ex.id || ex.annee} value={ex.annee}>
                  {ex.annee}{ex.cloture ? " (clôturé)" : ""}
                </option>
              ))}
            </Select>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setCreditLigne(null)}>Annuler</Button>
              <Button onClick={imputerCredit} disabled={busy} data-bouton="confirmer-imputation-credit">
                {busy ? "Enregistrement…" : "Imputer le crédit"}
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={arrieresOuvert} title="Appeler les arriérés constatés en AG"
             onClose={fermerArrieres} wide>
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-end gap-3">
            <Input label="Date d'émission" type="date" value={dateArrieres}
                   onChange={(e) => changerDateArrieres(e.target.value)}
                   data-champ="date-emission-arrieres" className="w-44" />
            <p className="pb-2 text-xs text-slate-500">
              {arrieresApercu
                ? <>Exercice <b>{arrieresApercu.exercice_annee}</b> · un seul appel par copropriétaire débiteur,
                  à l'échéance du plan ({plan ? fmtDate(plan.echeance) : "—"}), sans cotisation au fonds de travaux.
                  Les lignes déjà appelées ou en crédit ne créent rien.</>
                : <>Un seul appel par copropriétaire débiteur, à l'échéance du plan
                  ({plan ? fmtDate(plan.echeance) : "—"}), sans cotisation au fonds de travaux.</>}
            </p>
          </div>
          {(() => {
            const anneeDate = Number(dateArrieres.slice(0, 4));
            const anneeEcheance = plan?.echeance ? Number(plan.echeance.slice(0, 4)) : null;
            if (!dateEmissionComplete(dateArrieres) || !anneeEcheance || anneeDate === anneeEcheance) return null;
            return (
              <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800" data-avertissement-arrieres>
                Les appels iront dans l'exercice {anneeDate} et n'apparaîtront pas dans l'échéancier {anneeEcheance}.
              </p>
            );
          })()}
          {arrieresErreur && (
            <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" data-erreur-arrieres>
              {arrieresErreur}
            </p>
          )}
          {!arrieresApercu && !arrieresErreur && (
            <p className="text-xs text-slate-500" data-chargement-arrieres>
              {arrieresChargement ? "Calcul de l'aperçu…" : "Saisissez une date d'émission complète."}
            </p>
          )}
          {arrieresApercu && (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-sm" data-table="apercu-arrieres">
                  <thead>
                    <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                      <th className="px-2 py-2 font-medium">Propriétaire</th>
                      <th className="px-2 py-2 font-medium">Lot</th>
                      <th className="px-2 py-2 text-right font-medium">Montant</th>
                      <th className="px-2 py-2 font-medium">Échéance</th>
                      <th className="px-2 py-2 font-medium">Appel</th>
                    </tr>
                  </thead>
                  <tbody>
                    {arrieresApercu.lignes.map((x) => (
                      <tr key={x.ligne_id} data-apercu-arrieres={x.ligne_id} data-action={x.action}
                          className="border-b border-slate-50 last:border-0">
                        <td className="px-2 py-2 text-slate-700">{x.personne_nom}</td>
                        <td className="px-2 py-2 text-slate-500">{x.lot_numero}</td>
                        <td className="px-2 py-2 text-right tabular-nums">{fmtEUR(x.montant)}</td>
                        <td className="px-2 py-2 text-slate-600">{x.echeance ? fmtDate(x.echeance) : "—"}</td>
                        <td className="px-2 py-2">
                          {x.action === "creer" && <Badge color="indigo">À appeler</Badge>}
                          {x.action === "deja_appele" && <Badge color="green">{x.motif || "Déjà appelé"}</Badge>}
                          {x.action === "credit" && <Badge color="slate">{x.motif || "Crédit : aucun appel"}</Badge>}
                          {x.action === "nul" && <Badge color="slate">Montant nul</Badge>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="text-xs text-slate-500" data-total-arrieres={arrieresApercu.total}>
                {arrieresApercu.nb_crees} appel(s) à créer · total {fmtEUR(arrieresApercu.total)}
              </p>
            </>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={fermerArrieres}>Annuler</Button>
            <Button disabled={busy || arrieresChargement || !!arrieresErreur || !arrieresApercu
                              || arrieresApercu.nb_crees === 0}
                    onClick={appelerArrieres} data-bouton="confirmer-arrieres">
              {busy ? "Enregistrement…" : "Créer les appels"}
            </Button>
          </div>
        </div>
      </Modal>

      <Modal open={apercu !== null} title="Aperçu du rappel avant envoi" onClose={() => setApercu(null)} wide>
        {apercu && (
          <div className="space-y-4 text-sm">
            {apercu.destinataires.length === 0 && <Empty text="Aucun débiteur à rappeler (reste à payer nul ou crédit)." />}
            {apercu.destinataires.map((d) => (
              <div key={d.ligne_id} className="rounded-lg border border-slate-200 p-3" data-apercu={d.ligne_id}>
                <p className="font-medium text-slate-800">
                  {d.nom} <span className="text-xs font-normal text-slate-500">— {d.email}</span>
                  {d.notification_postale && <Badge color="amber">voie postale</Badge>}
                </p>
                <p className="mt-1 text-xs text-slate-500">Objet : {d.sujet}</p>
                <pre className="mt-2 whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs text-slate-700">{d.corps}</pre>
              </div>
            ))}
            {apercu.sans_email.length > 0 && (
              <p className="text-xs text-amber-700">
                Sans adresse e-mail (aucun envoi possible) : {apercu.sans_email.map((s) => s.nom).join(", ")}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setApercu(null)}>Annuler</Button>
              <Button disabled={busy || apercu.destinataires.length === 0} onClick={envoyer} data-bouton="envoyer-rappel">
                {busy ? "Enregistrement…" : "Envoyer maintenant"}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
