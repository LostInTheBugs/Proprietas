import { useState } from "react";
import { Button, Empty } from "../../components/ui";
import type { AG, Lot, Majorite, Resolution } from "../../types";
import ResolutionCard from "./ResolutionCard";
import { enSeance } from "./etapes";

/** Onglet Ordre du jour : la liste éditable des résolutions et les actions du syndic.
 *  Les résolutions sont REPLIÉES par défaut : la ligne montre n°, titre, majorité, statut et
 *  résultat ; un clic la déplie. « Tout déplier / Tout replier » agit sur toute la liste. */
export default function OngletOrdreDuJour({ ag, lots, total, majorites, isSyndic, onNouvelleResolution, onTypes, onEditResolution, onAgChanged, onError }: {
  ag: AG; lots: Lot[]; total: number; majorites: Record<string, Majorite>; isSyndic: boolean;
  onNouvelleResolution: () => void; onTypes: () => void;
  onEditResolution: (r: Resolution) => void; onAgChanged: () => void; onError: (e: string) => void;
}) {
  const resolutions = ag.resolutions;
  const [ouverts, setOuverts] = useState<Set<number>>(new Set());
  const tousOuverts = resolutions.length > 0 && resolutions.every((r) => ouverts.has(r.id));

  function basculer(id: number) {
    setOuverts((precedents) => {
      const suivants = new Set(precedents);
      if (suivants.has(id)) suivants.delete(id);
      else suivants.add(id);
      return suivants;
    });
  }

  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-700">📋 Ordre du jour / Résolutions</h3>
        <div className="flex flex-wrap items-center gap-2">
          {resolutions.length > 0 && (
            <Button variant="ghost" className="px-2 py-1 text-xs" data-bouton="tout-deplier"
              onClick={() => setOuverts(tousOuverts ? new Set() : new Set(resolutions.map((r) => r.id)))}>
              {tousOuverts ? "Tout replier" : "Tout déplier"}
            </Button>
          )}
          {isSyndic && (
            <>
              {ag.type_ag !== "consultation_ecrite" && (
                <Button variant="ghost" className="px-2 py-1 text-xs" disabled={ag.date == null}
                  title={ag.date == null ? "Validez d'abord un début du sondage" : undefined}
                  onClick={() => { if (ag.date) onTypes(); }}>
                  Résolutions types
                </Button>
              )}
              <Button variant="ghost" className="px-2 py-1 text-xs" data-bouton="nouvelle-resolution-haut"
                onClick={onNouvelleResolution}>
                + Résolution
              </Button>
            </>
          )}
        </div>
      </div>
      {resolutions.length === 0 ? (
        <Empty text="Aucune résolution à l'ordre du jour." />
      ) : (
        <div className="space-y-4">
          {resolutions.map((r) => (
            <ResolutionCard key={r.id} r={r} lots={lots} total={total} majorites={majorites} isSyndic={isSyndic}
              seance={enSeance(ag)}
              replie={!ouverts.has(r.id)}
              onBasculer={() => basculer(r.id)}
              aUnSecondVote={resolutions.some((x) => x.second_vote_de_id === r.id)}
              onEdit={() => onEditResolution(r)}
              onChanged={onAgChanged} onError={onError} />
          ))}
        </div>
      )}
      {isSyndic && resolutions.length > 0 && (
        <div className="mt-3 flex justify-end">
          <Button variant="ghost" className="px-2 py-1 text-xs" data-bouton="nouvelle-resolution-bas"
            onClick={onNouvelleResolution}>
            + Résolution
          </Button>
        </div>
      )}
    </section>
  );
}
