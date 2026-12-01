import { Button } from "../../components/ui";
import SondageDates from "../../components/SondageDates";
import { fmtDate, fmtDateTime } from "../../types";
import type { AG } from "../../types";

/**
 * Onglet Date : un seul bloc qui traite les quatre états possibles — sondage ouvert, sondage clos
 * (date retenue), date fixée sans sondage, aucune date. Aucun formulaire ici : le sondage garde le
 * sien, la date fixe se change par « Modifier ».
 */
export default function OngletDate({ ag, isSyndic, onModifier, onAgChanged, onError }: {
  ag: AG; isSyndic: boolean; onModifier: () => void; onAgChanged: () => void; onError: (e: string) => void;
}) {
  if (ag.sondage) {
    const ouvert = ag.sondage.statut === "ouvert";
    return (
      <section className={`rounded-xl border-2 p-4 ${ouvert ? "border-indigo-200 bg-indigo-50/40" : "border-slate-200 bg-slate-50/50"}`}>
        <h3 className="text-sm font-semibold text-slate-800">
          📅 Choix de la date{ouvert ? "" : " — date retenue"}
        </h3>
        {ouvert && !isSyndic && (
          <p className="mt-2 rounded-lg bg-white px-3 py-2 text-sm text-indigo-900 ring-1 ring-indigo-100">
            Indiquez vos disponibilités avant le <b>{fmtDateTime(ag.sondage.date_limite)}</b> : le syndic
            retiendra ensuite le début qui convient au plus grand nombre.
          </p>
        )}
        {!ouvert && (
          <p className="mt-2 text-sm text-slate-600">
            {ag.date
              ? <>Date retenue : <b>{fmtDate(ag.date)}</b>{ag.heure && ` à ${ag.heure}`}{ag.lieu && ` · ${ag.lieu}`}.</>
              : "Le sondage est clos : aucune date n'a encore été retenue."}
          </p>
        )}
        <div className="mt-3">
          <SondageDates agId={ag.id} ag={ag} isSyndic={isSyndic} onAgChanged={onAgChanged} onError={onError} />
        </div>
      </section>
    );
  }

  if (ag.date) {
    return (
      <section className="rounded-xl border border-slate-200 p-4">
        <h3 className="text-sm font-semibold text-slate-800">📅 Date retenue</h3>
        <p className="mt-2 text-sm text-slate-700">
          <b>{fmtDate(ag.date)}</b>{ag.heure && ` à ${ag.heure}`}
        </p>
        {ag.lieu && <p className="text-sm text-slate-600">Lieu : {ag.lieu}</p>}
        <p className="mt-2 text-xs text-slate-500">
          Date fixée à la création ou par « Modifier » (en-tête de l'assemblée). Aucun sondage de dates n'est ouvert.
        </p>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-amber-200 bg-amber-50/60 p-4">
      <h3 className="text-sm font-semibold text-amber-900">📅 Aucune date fixée</h3>
      <p className="mt-1 text-sm text-amber-800">
        Cette assemblée n'a ni date ni sondage de dates.
        {isSyndic ? " Modifiez-la pour fixer une date ou lancer un sondage." : " Le syndic doit fixer la date."}
      </p>
      {isSyndic && <Button variant="secondary" className="mt-3" onClick={onModifier}>Modifier</Button>}
    </section>
  );
}
