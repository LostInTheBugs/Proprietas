import { useEffect, useState } from "react";
import { api } from "../api";
import { fmtEUR } from "../types";
import { Card } from "./ui";
import { signalerErreur } from "../erreurs";

/** Compte de chaque copropriétaire année par année (demandes de Fred, 08/12/2026) : ce qu'il aurait dû verser, ce
 *  qu'il a versé et le reste, pour l'année seule ou en cumul jusqu'à l'année choisie. Le cumul de la dernière année
 *  retombe sur la « Situation par lot ». Tableau sur écran large, fiches empilées sur téléphone. */

interface CompteAnnee { annee: number; appele: number; paye: number; solde: number; non_appele: number; estime: number }
interface Ligne { personne_id: number | null; nom: string; lots: string[]; annees: CompteAnnee[] }
interface Donnees { annees: number[]; lignes: Ligne[] }

const CHAMPS = ["appele", "paye", "solde", "non_appele", "estime"] as const;
type Champ = typeof CHAMPS[number];
type Valeurs = Record<Champ, number>;
const zero = (): Valeurs => ({ appele: 0, paye: 0, solde: 0, non_appele: 0, estime: 0 });
const nul = (v: number) => Math.abs(v) < 0.005;

function Euros({ v }: { v: number }) {
  return nul(v) ? <span className="text-slate-400">—</span> : <>{fmtEUR(v)}</>;
}

/** Reste : rouge s'il doit, vert s'il est en crédit, avec le mot pour ne pas dépendre de la couleur. */
function Reste({ v, grand }: { v: number; grand?: boolean }) {
  const taille = grand ? "text-base" : "";
  if (nul(v)) return <span className={`text-slate-500 ${taille}`}>à jour</span>;
  return v > 0
    ? <span className={`font-semibold text-red-600 ${taille}`}>doit {fmtEUR(v)}</span>
    : <span className={`font-semibold text-emerald-600 ${taille}`}>crédit {fmtEUR(-v)}</span>;
}

export function ComptesParAnnee({ syndic }: { syndic: boolean }) {
  const [d, setD] = useState<Donnees | null>(null);
  const [annee, setAnnee] = useState<number | null>(null);
  const [cumul, setCumul] = useState(false);
  useEffect(() => {
    api.get<Donnees>("/comptes-par-annee").then((x) => {
      setD(x);
      setAnnee(x.annees.length ? x.annees[x.annees.length - 1] : null);
    }).catch(() => signalerErreur("Impossible de charger les comptes par année"));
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
  const avecAjustement = lignes.some(({ v }) => !nul(v.non_appele));
  const du = (v: Valeurs) => v.appele + v.non_appele;
  const periode = cumul ? `jusqu'à ${annee}` : `en ${annee}`;

  return (
    <Card title={syndic ? "Comptes par année" : "Mon compte par année"}>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
        <select value={annee} onChange={(e) => setAnnee(Number(e.target.value))} aria-label="Année"
          className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-slate-700">
          {d.annees.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
        <div className="inline-flex overflow-hidden rounded-lg border border-slate-300">
          {[false, true].map((c) => (
            <button key={String(c)} type="button" onClick={() => setCumul(c)}
              className={`px-3 py-1.5 ${cumul === c ? "bg-indigo-600 text-white" : "bg-white text-slate-700 hover:bg-slate-50"}`}>
              {c ? "Cumul" : "Année seule"}
            </button>
          ))}
        </div>
        <span className="text-xs text-slate-500">{cumul ? `toutes les années jusqu'à ${annee}` : `exercice ${annee} seul`}</span>
        <a href={`/api/comptes-par-annee/pdf?annee=${annee}&cumul=${cumul ? 1 : 0}`}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 font-medium text-white hover:bg-indigo-700">
          📄 PDF
        </a>
      </div>

      {/* Écran large : tableau. */}
      <div className="hidden overflow-x-auto sm:block">
        <table className="w-full text-sm tabular-nums">
          <thead>
            <tr className="border-b border-slate-200 text-xs text-slate-500">
              <th className="pb-2 text-left font-medium">Copropriétaire</th>
              <th className="whitespace-nowrap pb-2 pl-4 text-right font-medium">Appelé</th>
              {avecAjustement && (
                <th className="whitespace-nowrap pb-2 pl-4 text-right font-medium"
                  title="Charges, travaux et fonds de travaux pas encore appelés (négatif : trop appelé, à rendre)">
                  Pas encore appelé*
                </th>
              )}
              <th className="whitespace-nowrap pb-2 pl-4 text-right font-medium">Aurait dû verser</th>
              <th className="whitespace-nowrap pb-2 pl-4 text-right font-medium">A versé</th>
              <th className="whitespace-nowrap pb-2 pl-4 text-right font-medium">Reste</th>
            </tr>
          </thead>
          <tbody>
            {lignes.map(({ l, v }) => (
              <tr key={`${l.personne_id}-${l.lots.join(",")}`} className="border-b border-slate-100 last:border-0">
                <td className="py-2.5 pr-2">
                  <span className="font-medium text-slate-800">{l.nom}</span>
                  <span className="ml-2 text-xs text-slate-500">lot{l.lots.length > 1 ? "s" : ""} {l.lots.join(", ")}</span>
                </td>
                <td className="whitespace-nowrap py-2.5 pl-4 text-right text-slate-600"><Euros v={v.appele} /></td>
                {avecAjustement && <td className="whitespace-nowrap py-2.5 pl-4 text-right text-slate-600"><Euros v={v.non_appele} /></td>}
                <td className="whitespace-nowrap py-2.5 pl-4 text-right font-medium text-slate-800"><Euros v={du(v)} /></td>
                <td className="whitespace-nowrap py-2.5 pl-4 text-right font-medium text-slate-800"><Euros v={v.paye} /></td>
                <td className="whitespace-nowrap py-2.5 pl-4 text-right"><Reste v={v.estime} /></td>
              </tr>
            ))}
          </tbody>
          {syndic && lignes.length > 1 && (
            <tfoot>
              <tr className="border-t-2 border-slate-200 font-semibold text-slate-700">
                <td className="pt-2.5">Total</td>
                <td className="whitespace-nowrap pt-2.5 pl-4 text-right"><Euros v={total.appele} /></td>
                {avecAjustement && <td className="whitespace-nowrap pt-2.5 pl-4 text-right"><Euros v={total.non_appele} /></td>}
                <td className="whitespace-nowrap pt-2.5 pl-4 text-right"><Euros v={du(total)} /></td>
                <td className="whitespace-nowrap pt-2.5 pl-4 text-right"><Euros v={total.paye} /></td>
                <td className="whitespace-nowrap pt-2.5 pl-4 text-right"><Reste v={total.estime} /></td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      {/* Téléphone : une fiche par copropriétaire. */}
      <ul className="space-y-2 sm:hidden">
        {lignes.map(({ l, v }) => (
          <li key={`${l.personne_id}-${l.lots.join(",")}`} className="rounded-lg border border-slate-200 p-3 tabular-nums">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-medium text-slate-800">{l.nom}</span>
              <span className="text-xs text-slate-500">lot{l.lots.length > 1 ? "s" : ""} {l.lots.join(", ")}</span>
            </div>
            <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
              <dt className="text-slate-500">Aurait dû verser</dt><dd className="text-right font-medium"><Euros v={du(v)} /></dd>
              <dt className="text-slate-500">A versé</dt><dd className="text-right font-medium"><Euros v={v.paye} /></dd>
              <dt className="text-slate-500">Reste</dt><dd className="text-right"><Reste v={v.estime} grand /></dd>
            </dl>
            {avecAjustement && !nul(v.non_appele) && (
              <p className="mt-1 text-xs text-slate-500">dont appelé {fmtEUR(v.appele)}, pas encore appelé* {fmtEUR(v.non_appele)}</p>
            )}
          </li>
        ))}
        {syndic && lignes.length > 1 && (
          <li className="rounded-lg bg-slate-50 p-3 text-sm tabular-nums">
            <span className="font-semibold text-slate-700">Total {periode}</span>
            <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-1">
              <dt className="text-slate-500">Aurait dû verser</dt><dd className="text-right"><Euros v={du(total)} /></dd>
              <dt className="text-slate-500">A versé</dt><dd className="text-right"><Euros v={total.paye} /></dd>
              <dt className="text-slate-500">Reste</dt><dd className="text-right"><Reste v={total.estime} /></dd>
            </dl>
          </li>
        )}
      </ul>

      <p className="mt-3 text-xs leading-relaxed text-slate-500">
        « Aurait dû verser » = appels de fonds (charges et fonds de travaux ; le solde repris de l'historique compte dans
        son année){avecAjustement && " + la part pas encore appelée"}. « Reste » = aurait dû verser − a versé.
        {avecAjustement && " * Estimation : charges réelles non régularisées, travaux sans appel et fonds de travaux non appelé ; négatif s'il a été trop appelé. Ces sommes ne sont dues qu'une fois appelées."}
      </p>
    </Card>
  );
}
