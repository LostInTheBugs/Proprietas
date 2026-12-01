import { Link } from "react-router-dom";
import { Badge, Card, Empty } from "../../components/ui";
import { fmtDate } from "../../types";
import type { AG } from "../../types";
import { etapeParDefaut, libelleTypeAg } from "./etapes";
import { LienPvAuto } from "./LienPv";

/**
 * Onglet Historique : les assemblées terminées, une carte par AG — date, type, résultat par
 * résolution et lien du PV. Le détail des votes par lot viendra dans une seconde livraison ;
 * « Ouvrir » mène à la carte complète de l'AG (édition, présences, notifications du PV).
 */
export default function HistoriqueAg({ ags, isSyndic }: { ags: AG[]; isSyndic: boolean }) {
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
                <ul className="space-y-2">
                  {ag.resolutions.map((r) => {
                    const res = r.resultat;
                    return (
                      <li key={r.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-bold text-slate-500">n° {r.numero}</span>
                        <span className="font-medium text-slate-800">{r.libelle}</span>
                        {r.statut === "adoptee" ? <Badge color="green">Adoptée</Badge>
                          : r.statut === "rejetee" ? <Badge color="red">Rejetée</Badge>
                            : <Badge color="amber">À voter</Badge>}
                        {r.second_vote_de_id !== null && <Badge color="indigo">Second vote</Badge>}
                        {res && (
                          <span className="ml-auto tabular-nums text-xs text-slate-500">
                            Pour {res.pour}‰ · Contre {res.contre}‰ · Abst. {res.abstention}‰
                          </span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <LienPvAuto agId={ag.id} isSyndic={isSyndic} />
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
