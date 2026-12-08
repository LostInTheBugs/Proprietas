import { useEffect, useState } from "react";
import { api } from "../api";
import { fmtEUR } from "../types";
import { Card } from "./ui";

/** Compte de chaque copropriétaire année par année (demande de Fred, 08/12/2026) : l'année seule, ou le cumul
 *  jusqu'à l'année choisie. Le cumul de la dernière année retombe sur la « Situation par lot ». */

interface CompteAnnee { annee: number; appele: number; paye: number; solde: number; non_appele: number; estime: number }
interface Ligne { personne_id: number | null; nom: string; lots: string[]; annees: CompteAnnee[] }
interface Donnees { annees: number[]; lignes: Ligne[] }

const CHAMPS = ["appele", "paye", "solde", "non_appele", "estime"] as const;
type Champ = typeof CHAMPS[number];
type Valeurs = Record<Champ, number>;
const zero = (): Valeurs => ({ appele: 0, paye: 0, solde: 0, non_appele: 0, estime: 0 });

function Montant({ v, signe }: { v: number; signe?: boolean }) {
  if (Math.abs(v) < 0.005) return <span className="text-slate-400">—</span>;
  if (!signe) return <>{fmtEUR(v)}</>;
  return v > 0 ? <span className="font-semibold text-red-600" title="Dette">{fmtEUR(v)}</span>
    : <span className="font-medium text-emerald-600" title="Crédit">{fmtEUR(v)}</span>;
}

export function ComptesParAnnee({ syndic }: { syndic: boolean }) {
  const [d, setD] = useState<Donnees | null>(null);
  const [annee, setAnnee] = useState<number | null>(null);
  const [cumul, setCumul] = useState(false);
  useEffect(() => {
    api.get<Donnees>("/comptes-par-annee").then((x) => {
      setD(x);
      setAnnee(x.annees.length ? x.annees[x.annees.length - 1] : null);
    }).catch(() => {});
  }, []);
  if (!d || annee === null || d.lignes.length === 0) return null;

  const valeurs = (l: Ligne): Valeurs => {
    const v = zero();
    for (const a of l.annees) {
      if (cumul ? a.annee <= annee : a.annee === annee) for (const k of CHAMPS) v[k] += a[k];
    }
    return v;
  };
  const lignes = d.lignes.map((l) => ({ l, v: valeurs(l) }));
  const total = zero();
  for (const { v } of lignes) for (const k of CHAMPS) total[k] += v[k];
  const avecNonAppele = lignes.some(({ v }) => Math.abs(v.non_appele) >= 0.005);

  return (
    <Card title={syndic ? "Comptes des copropriétaires par année" : "Mon compte par année"} action={
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <select value={annee} onChange={(e) => setAnnee(Number(e.target.value))}
          className="rounded border border-slate-300 bg-white px-2 py-1 text-slate-700">
          {d.annees.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
        <div className="flex gap-1">
          {[false, true].map((c) => (
            <button key={String(c)} type="button" onClick={() => setCumul(c)}
              className={`rounded px-2 py-1 ${cumul === c ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>
              {c ? `Cumul jusqu'à ${annee}` : `Année ${annee}`}
            </button>
          ))}
        </div>
      </div>}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="pb-2 font-medium">Copropriétaire</th>
              <th className="pb-2 text-right font-medium" title="Appels de fonds (charges et fonds de travaux)">Appelé</th>
              <th className="pb-2 text-right font-medium" title="Paiements reçus">Payé</th>
              <th className="pb-2 text-right font-medium" title="Appelé − payé : rouge = dette, vert = crédit">Solde</th>
              {avecNonAppele && <th className="pb-2 text-right font-medium" title="Charges, travaux et fonds de travaux pas encore appelés (estimation)">Non appelé</th>}
              {avecNonAppele && <th className="pb-2 text-right font-medium" title="Solde + non appelé (estimation)">Estimé</th>}
            </tr>
          </thead>
          <tbody>
            {lignes.map(({ l, v }) => (
              <tr key={`${l.personne_id}-${l.lots.join(",")}`} className="border-b border-slate-50 last:border-0">
                <td className="py-2">
                  <span className="font-medium text-slate-800">{l.nom}</span>
                  <span className="block text-xs text-slate-500">lot{l.lots.length > 1 ? "s" : ""} {l.lots.join(", ")}</span>
                </td>
                <td className="py-2 text-right tabular-nums text-slate-600"><Montant v={v.appele} /></td>
                <td className="py-2 text-right tabular-nums text-slate-600"><Montant v={v.paye} /></td>
                <td className="py-2 text-right tabular-nums"><Montant v={v.solde} signe /></td>
                {avecNonAppele && <td className="py-2 text-right tabular-nums text-slate-600"><Montant v={v.non_appele} /></td>}
                {avecNonAppele && <td className="py-2 text-right tabular-nums"><Montant v={v.estime} signe /></td>}
              </tr>
            ))}
          </tbody>
          {syndic && lignes.length > 1 && (
            <tfoot>
              <tr className="border-t border-slate-200 text-xs font-medium text-slate-700">
                <td className="pt-2">Total</td>
                <td className="pt-2 text-right tabular-nums"><Montant v={total.appele} /></td>
                <td className="pt-2 text-right tabular-nums"><Montant v={total.paye} /></td>
                <td className="pt-2 text-right tabular-nums"><Montant v={total.solde} /></td>
                {avecNonAppele && <td className="pt-2 text-right tabular-nums"><Montant v={total.non_appele} /></td>}
                {avecNonAppele && <td className="pt-2 text-right tabular-nums"><Montant v={total.estime} /></td>}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {cumul ? `Toutes les années jusqu'à ${annee} additionnées` : `Exercice ${annee} seul`} : appelé = appels de fonds
        (charges et fonds de travaux ; la reprise de l'historique compte dans son année), payé = paiements reçus.
        Solde rouge : dette ; vert : crédit.
        {avecNonAppele && " « Non appelé » : charges, travaux et fonds de travaux pas encore appelés — une estimation, due seulement une fois appelée."}
      </p>
    </Card>
  );
}
