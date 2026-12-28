import { Fragment, useEffect, useState } from "react";
import { api } from "../api";
import { fmtDate, fmtEUR } from "../types";
import { Card } from "./ui";
import { signalerErreur } from "../erreurs";

/** Charges récupérables sur le locataire (décret n° 87-713 ; demande de Fred, 08/12/2026) : pour une année, la part
 *  des charges d'un copropriétaire qu'il peut refacturer à son locataire, et le décompte PDF à lui remettre. */

interface Categorie { categorie: string; libelle: string; total: number; recuperable: number; non_recuperable: number }
interface Depense { date: string; libelle: string; categorie: string; taux: number; total_depense: number; quote_part: number; recuperable: number }
interface Ligne {
  personne_id: number | null; nom: string; lots: string[]; categories: Categorie[]; depenses: Depense[];
  total: number; recuperable: number; non_recuperable: number;
}
interface Donnees { annee: number; annees: number[]; lignes: Ligne[] }

export function ChargesRecuperables({ syndic }: { syndic: boolean }) {
  const [annee, setAnnee] = useState<number | null>(null);
  const [d, setD] = useState<Donnees | null>(null);
  const [choix, setChoix] = useState(0);
  // Détail des dépenses dans le PDF (coché par défaut : comportement historique).
  const [detail, setDetail] = useState(true);
  // Natures de charges dépliées (détail de leurs dépenses).
  const [ouvertes, setOuvertes] = useState<Set<string>>(new Set());
  useEffect(() => {
    const cible = annee ?? new Date().getFullYear() - 1;           // par défaut : l'année écoulée
    api.get<Donnees>(`/charges-recuperables?annee=${cible}`).then((x) => {
      if (annee === null && x.annees.length && !x.annees.includes(cible)) {
        setAnnee(x.annees[x.annees.length - 1]);
        return;
      }
      setD(x);
      setAnnee(cible);
    }).catch(() => signalerErreur("Impossible de charger les charges récupérables"));
  }, [annee]);
  if (!d || d.lignes.length === 0) return null;
  const l = d.lignes[Math.min(choix, d.lignes.length - 1)];
  const tout = l.categories.length > 0 && l.categories.every((c) => ouvertes.has(c.categorie));
  const basculer = (cat: string) => setOuvertes((o) => {
    const n = new Set(o);
    if (n.has(cat)) n.delete(cat); else n.add(cat);
    return n;
  });

  return (
    <Card title={syndic ? "Charges récupérables sur les locataires" : "Mes charges récupérables sur mon locataire"}>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
        <select value={d.annee} onChange={(e) => setAnnee(Number(e.target.value))} aria-label="Année"
          className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-slate-700">
          {d.annees.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
        {d.lignes.length > 1 && (
          <select value={choix} onChange={(e) => setChoix(Number(e.target.value))} aria-label="Copropriétaire"
            className="min-w-0 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-slate-700">
            {d.lignes.map((x, i) => <option key={i} value={i}>{x.nom} — lot{x.lots.length > 1 ? "s" : ""} {x.lots.join(", ")}</option>)}
          </select>
        )}
        {l.personne_id !== null && l.total > 0 && (
          <a href={`/api/charges-recuperables/pdf?annee=${d.annee}&personne_id=${l.personne_id}&detail=${detail ? 1 : 0}`}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 font-medium text-white hover:bg-indigo-700">
            📄 Décompte pour le locataire (PDF)
          </a>
        )}
        {l.personne_id !== null && l.total > 0 && (
          <label className="inline-flex items-center gap-1.5 text-slate-600">
            <input type="checkbox" checked={detail} onChange={(e) => setDetail(e.target.checked)} />
            Inclure le détail
          </label>
        )}
      </div>

      {l.total === 0 ? (
        <p className="text-sm text-slate-500">Aucune charge enregistrée pour {d.annee}.</p>
      ) : (
        <>
          <div className="mb-3 grid grid-cols-3 gap-2 text-center text-sm tabular-nums">
            <div className="rounded-lg bg-slate-50 p-2"><p className="text-xs text-slate-500">Charges {d.annee}</p><p className="font-semibold">{fmtEUR(l.total)}</p></div>
            <div className="rounded-lg bg-emerald-50 p-2"><p className="text-xs text-emerald-700">Récupérables</p><p className="font-semibold text-emerald-700">{fmtEUR(l.recuperable)}</p></div>
            <div className="rounded-lg bg-slate-50 p-2"><p className="text-xs text-slate-500">Non récupérables</p><p className="font-semibold">{fmtEUR(l.non_recuperable)}</p></div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm tabular-nums">
              <thead>
                <tr className="border-b border-slate-200 text-xs text-slate-500">
                  <th className="pb-2 text-left font-medium">Nature</th>
                  <th className="whitespace-nowrap pb-2 pl-3 text-right font-medium">Quote-part</th>
                  <th className="whitespace-nowrap pb-2 pl-3 text-right font-medium">Récupérable</th>
                  <th className="hidden whitespace-nowrap sm:table-cell pb-2 pl-3 text-right font-medium">Non récupérable</th>
                </tr>
              </thead>
              <tbody>
                {l.categories.map((c) => {
                  const deps = l.depenses.filter((x) => x.categorie === c.categorie);
                  const ouvert = ouvertes.has(c.categorie);
                  return (
                    <Fragment key={c.categorie}>
                      <tr className="border-b border-slate-100">
                        <td className="py-2 pr-2">
                          <button type="button" onClick={() => basculer(c.categorie)} aria-expanded={ouvert}
                            className="text-left text-slate-700 hover:text-indigo-600">
                            <span className="inline-block w-4 text-slate-400">{ouvert ? "▾" : "▸"}</span>
                            {c.libelle} <span className="text-xs text-slate-400">({deps.length})</span>
                          </button>
                        </td>
                        <td className="whitespace-nowrap py-2 pl-3 text-right">{fmtEUR(c.total)}</td>
                        <td className="whitespace-nowrap py-2 pl-3 text-right text-emerald-700">{c.recuperable ? fmtEUR(c.recuperable) : "—"}</td>
                        <td className="hidden whitespace-nowrap py-2 pl-3 text-right sm:table-cell">{c.non_recuperable ? fmtEUR(c.non_recuperable) : "—"}</td>
                      </tr>
                      {ouvert && deps.map((x, k) => (
                        <tr key={`${c.categorie}-${k}`} className="border-b border-slate-50 bg-slate-50/60 text-xs text-slate-600">
                          <td className="py-1.5 pl-5 pr-2">
                            {fmtDate(x.date)} · {x.libelle}
                            {x.taux > 0 && x.taux < 100 && <span className="ml-1 text-slate-400">({x.taux} % récupérable)</span>}
                          </td>
                          <td className="whitespace-nowrap py-1.5 pl-3 text-right">{fmtEUR(x.quote_part)}</td>
                          <td className="whitespace-nowrap py-1.5 pl-3 text-right text-emerald-700">{x.recuperable ? fmtEUR(x.recuperable) : "—"}</td>
                          <td className="hidden whitespace-nowrap py-1.5 pl-3 text-right sm:table-cell">
                            {Math.abs(x.quote_part - x.recuperable) >= 0.005 ? fmtEUR(x.quote_part - x.recuperable) : "—"}
                          </td>
                        </tr>
                      ))}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
          <button type="button" className="mt-2 text-xs font-medium text-indigo-600 hover:underline"
            onClick={() => setOuvertes(tout ? new Set() : new Set(l.categories.map((c) => c.categorie)))}>
            {tout ? "Masquer le détail des dépenses" : `Voir le détail des ${l.depenses.length} dépenses`}
          </button>
          <span className="ml-2 text-xs text-slate-400">ou cliquez sur une nature de charges</span>
        </>
      )}
      <p className="mt-3 text-xs leading-relaxed text-slate-500">
        Le locataire ne rembourse que les charges de la liste du décret n° 87-713 du 26 août 1987 : eau, électricité,
        chauffage et nettoyage des parties communes, entretien courant… jamais l'assurance de l'immeuble, les honoraires
        du syndic ni les travaux. Le classement vient des dépenses saisies par le syndic (taux de la catégorie, ou
        modifié dépense par dépense).
      </p>
    </Card>
  );
}
