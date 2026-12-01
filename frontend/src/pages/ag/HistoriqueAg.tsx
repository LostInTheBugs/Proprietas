import { Link } from "react-router-dom";
import { Badge, Card, Empty } from "../../components/ui";
import { fmtDate } from "../../types";
import type { AG, Lot, Majorite } from "../../types";
import { etapeParDefaut, libelleTypeAg } from "./etapes";
import { LienPvHistorique } from "./LienPv";
import ResolutionCard from "./ResolutionCard";

/**
 * Onglet Historique : les AG terminées, une carte par AG — date, type, résultat par résolution et
 * lien du PV. Chaque résolution se déplie pour montrer la majorité requise, le résultat et le
 * détail des votes par lot ; `ResolutionCard` y est rendu en mode `lecture`, donc sans bouton de
 * modification, de vote, de second vote ni case « amendée ». « Ouvrir » mène à la carte complète de
 * l'AG (présences, PV, notifications).
 */
export default function HistoriqueAg({ ags, lots, total, majorites, isSyndic }: {
  ags: AG[]; lots: Lot[]; total: number; majorites: Record<string, Majorite>; isSyndic: boolean;
}) {
  if (ags.length === 0) {
    return <Empty text="Aucune assemblée terminée. Une AG passe ici quand son statut est « Terminée »." />;
  }
  return (
    <div className="space-y-4">
      {ags.map((ag) => {
        const adoptees = ag.resolutions.filter((r) => r.statut === "adoptee").length;
        return (
          <Card
            key={ag.id}
            title={
              <span className="flex flex-wrap items-center gap-2">
                {libelleTypeAg(ag)}
                <span className="text-slate-400">·</span>
                {ag.date ? fmtDate(ag.date) : "Date à définir"}
                {ag.date && ag.heure && <span className="font-normal text-slate-400">à {ag.heure}</span>}
              </span>
            }
            action={
              <div className="flex items-center gap-2">
                <Badge color="green">Terminée</Badge>
                <Link to={`/ag/${ag.id}/${etapeParDefaut(ag, isSyndic)}`}
                  className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700">
                  Ouvrir
                </Link>
              </div>
            }
          >
            <div className="space-y-3">
              <p className="text-xs text-slate-500">
                {ag.resolutions.length} résolution(s) à l'ordre du jour · {adoptees} adoptée(s)
                {ag.lieu && <> · {ag.lieu}</>}
              </p>
              {ag.resolutions.length === 0 ? (
                <Empty text="Aucune résolution à l'ordre du jour." />
              ) : (
                <div className="space-y-2">
                  {ag.resolutions.map((r) => {
                    const res = r.resultat;
                    return (
                      <details key={r.id} className="group rounded-lg border border-slate-200">
                        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 px-3 py-2 text-sm hover:bg-slate-50 [&::-webkit-details-marker]:hidden">
                          <span className="text-slate-400 transition-transform group-open:rotate-90">▸</span>
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-bold text-slate-500">n° {r.numero}</span>
                          <span className="min-w-0 font-medium text-slate-800">{r.libelle}</span>
                          {r.statut === "adoptee" ? <Badge color="green">Adoptée</Badge>
                            : r.statut === "rejetee" ? <Badge color="red">Rejetée</Badge>
                              : <Badge color="amber">À voter</Badge>}
                          {r.second_vote_de_id !== null && <Badge color="indigo">Second vote</Badge>}
                          {res && (
                            <span className="tabular-nums text-xs text-slate-500 sm:ml-auto">
                              Pour {res.pour}‰ · Contre {res.contre}‰ · Abst. {res.abstention}‰
                            </span>
                          )}
                        </summary>
                        <div className="border-t border-slate-100 p-2">
                          <ResolutionCard r={r} lots={lots} total={total} majorites={majorites}
                            isSyndic={isSyndic} seance={false} lecture
                            aUnSecondVote={ag.resolutions.some((x) => x.second_vote_de_id === r.id)}
                            onEdit={() => {}} onChanged={() => {}} onError={() => {}} />
                        </div>
                      </details>
                    );
                  })}
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <LienPvHistorique agId={ag.id} />
                <Link to={`/ag/${ag.id}/${etapeParDefaut(ag, isSyndic)}`} className="text-xs font-medium text-indigo-700 hover:underline">
                  Ouvrir le détail de l'assemblée
                </Link>
              </div>
            </div>
          </Card>
        );
      })}
    </div>
  );
}
