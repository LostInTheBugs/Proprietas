import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Badge, Button, Card } from "./ui";

interface Controle { code: string; libelle: string; ok: boolean; nombre: number }
interface LigneExercice {
  annee: number; cloture: boolean;
  encaissements_syndicat: number; depenses_syndicat: number; net_syndicat: number;
  solde_cloture_syndicat: number; releve_syndicat: number | null; ecart_syndicat: number | null;
  solde_cloture_fonds_travaux: number; ecart_fonds_travaux: number | null;
}
interface Anomalie { type?: string; detail: string }

export interface ControleCoherence {
  copropriete_id: number | null;
  ok: boolean;
  anomalies: number;
  controles: Controle[];
  exercices: LigneExercice[];
  anomalies_exercices: Anomalie[];
  lettrages_orphelins: Anomalie[];
  mouvements_hors_exercice: Anomalie[];
  soldes_fonds_travaux_negatifs: Anomalie[];
  message?: string;
}

const eur = (v: number | null | undefined) =>
  v == null ? "—" : v.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";

/** Carte « Contrôle de cohérence » (Réglages → Serveur, syndic) — tâche 163, lot G.
 *  Lecture seule : `GET /api/controle-coherence` (services/coherence.py). */
export function CoherenceCard() {
  const [etat, setEtat] = useState<ControleCoherence | null>(null);
  const [erreur, setErreur] = useState("");
  const [busy, setBusy] = useState(false);

  const charger = useCallback(() => {
    setBusy(true); setErreur("");
    api.get<ControleCoherence>("/controle-coherence")
      .then(setEtat)
      .catch((e) => setErreur(e instanceof Error ? e.message : "Erreur"))
      .finally(() => setBusy(false));
  }, []);
  useEffect(() => { charger(); }, [charger]);

  const details = etat
    ? [...etat.anomalies_exercices, ...etat.lettrages_orphelins, ...etat.mouvements_hors_exercice,
       ...etat.soldes_fonds_travaux_negatifs]
    : [];

  return (
    <Card title="Contrôle de cohérence"
          action={<Button variant="secondary" disabled={busy} onClick={charger}>Relancer</Button>}>
      {erreur && <p className="text-sm text-red-600">Impossible de charger le contrôle de cohérence : {erreur}</p>}
      {!erreur && !etat && <p className="text-sm text-slate-500">Chargement…</p>}
      {etat && (
        <div className="space-y-3 text-sm" data-controle-coherence>
          {etat.copropriete_id == null ? (
            <p className="text-slate-600">{etat.message ?? "Aucune copropriété rattachée à ce compte."}</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                {etat.ok
                  ? <Badge color="green">Cohérent</Badge>
                  : <Badge color="red">{etat.anomalies} anomalie{etat.anomalies > 1 ? "s" : ""}</Badge>}
                <span className="text-xs text-slate-500">
                  Somme des mouvements par exercice et clôture, lettrages, dates, fonds de travaux.
                </span>
              </div>
              <ul className="space-y-1">
                {etat.controles.map((c) => (
                  <li key={c.code} className="flex items-center justify-between gap-2" data-controle={c.code}>
                    <span className={c.ok ? "text-slate-700" : "font-medium text-red-700"}>{c.libelle}</span>
                    <span className={c.ok ? "text-xs text-emerald-700" : "text-xs font-semibold text-red-700"}>
                      {c.ok ? "OK" : `${c.nombre} anomalie${c.nombre > 1 ? "s" : ""}`}
                    </span>
                  </li>
                ))}
              </ul>
              {etat.exercices.length > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-slate-100 text-left text-slate-500">
                        <th className="py-1 pr-2 font-medium">Exercice</th>
                        <th className="py-1 pr-2 font-medium">Encaissements</th>
                        <th className="py-1 pr-2 font-medium">Dépenses</th>
                        <th className="py-1 pr-2 font-medium">Solde de clôture</th>
                        <th className="py-1 pr-2 font-medium">Relevé 31/12</th>
                        <th className="py-1 font-medium">Écart</th>
                      </tr>
                    </thead>
                    <tbody>
                      {etat.exercices.map((e) => (
                        <tr key={e.annee} className="border-b border-slate-50">
                          <td className="py-1 pr-2 text-slate-700">
                            {e.annee}{e.cloture ? " (clôturé)" : ""}
                          </td>
                          <td className="py-1 pr-2 tabular-nums">{eur(e.encaissements_syndicat)}</td>
                          <td className="py-1 pr-2 tabular-nums">{eur(e.depenses_syndicat)}</td>
                          <td className="py-1 pr-2 tabular-nums">{eur(e.solde_cloture_syndicat)}</td>
                          <td className="py-1 pr-2 tabular-nums">{eur(e.releve_syndicat)}</td>
                          <td className={`py-1 tabular-nums ${e.ecart_syndicat ? "font-semibold text-red-700" : ""}`}>
                            {eur(e.ecart_syndicat)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {details.length > 0 && (
                <ul className="list-disc space-y-1 pl-5 text-xs text-red-700">
                  {details.map((a, i) => <li key={i}>{a.detail}</li>)}
                </ul>
              )}
            </>
          )}
        </div>
      )}
    </Card>
  );
}
