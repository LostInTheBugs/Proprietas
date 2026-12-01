import { Button, Empty } from "../../components/ui";
import type { AG, Lot, Majorite, Resolution } from "../../types";
import ResolutionCard from "./ResolutionCard";
import { enSeance } from "./etapes";

/** Onglet Ordre du jour : la liste éditable des résolutions et les actions du syndic. */
export default function OngletOrdreDuJour({ ag, lots, total, majorites, isSyndic, onNouvelleResolution, onTypes, onEditResolution, onAgChanged, onError }: {
  ag: AG; lots: Lot[]; total: number; majorites: Record<string, Majorite>; isSyndic: boolean;
  onNouvelleResolution: () => void; onTypes: () => void;
  onEditResolution: (r: Resolution) => void; onAgChanged: () => void; onError: (e: string) => void;
}) {
  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-700">📋 Ordre du jour / Résolutions</h3>
        {isSyndic && (
          <div className="flex items-center gap-2">
            {ag.type_ag !== "consultation_ecrite" && (
              <Button variant="ghost" className="px-2 py-1 text-xs" disabled={ag.date == null}
                title={ag.date == null ? "Validez d'abord un début du sondage" : undefined}
                onClick={() => { if (ag.date) onTypes(); }}>
                Résolutions types
              </Button>
            )}
            <Button variant="ghost" className="px-2 py-1 text-xs" onClick={onNouvelleResolution}>
              + Résolution
            </Button>
          </div>
        )}
      </div>
      {ag.resolutions.length === 0 ? (
        <Empty text="Aucune résolution à l'ordre du jour." />
      ) : (
        <div className="space-y-4">
          {ag.resolutions.map((r) => (
            <ResolutionCard key={r.id} r={r} lots={lots} total={total} majorites={majorites} isSyndic={isSyndic}
              seance={enSeance(ag)}
              aUnSecondVote={ag.resolutions.some((x) => x.second_vote_de_id === r.id)}
              onEdit={() => onEditResolution(r)}
              onChanged={onAgChanged} onError={onError} />
          ))}
        </div>
      )}
    </section>
  );
}
