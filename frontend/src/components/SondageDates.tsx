import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { AG, Sondage } from "../types";
import { fmtDate, fmtDateTime } from "../types";
import { Badge, Button } from "./ui";

/**
 * Sondage de dates d'une AG : propositions par plage, créneaux d'une heure, cases de disponibilité du
 * copropriétaire connecté, totaux personnes/tantièmes et meilleur créneau (repère, jamais choisi d'office).
 */
export default function SondageDates({ agId, ag, isSyndic, onAgChanged, onError }: {
  agId: number; ag: AG; isSyndic: boolean; onAgChanged: () => void; onError: (e: string) => void;
}) {
  const [sondage, setSondage] = useState<Sondage | null>(null);
  const [proprietaire, setProprietaire] = useState(false);
  const [choix, setChoix] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!ag.sondage) { setSondage(null); return; }
    const [s, moi] = await Promise.all([
      api.get<Sondage>(`/ag/${agId}/sondage`),
      api.get<{ coproprietaire: boolean }>(`/ag/${agId}/ma-reponse`),
    ]);
    setSondage(s);
    setProprietaire(moi.coproprietaire);
    setChoix(s.propositions.flatMap((p) => p.creneaux.filter((c) => c.ma_dispo).map((c) => c.id)));
  }, [agId, ag.sondage]);
  useEffect(() => { load().catch(() => {}); }, [load]);

  if (!ag.sondage || !sondage) return null;

  const clos = sondage.statut === "clos";
  const limitePassee = new Date(sondage.date_limite).getTime() <= Date.now();
  const verrouille = clos || limitePassee;
  const retenu = sondage.propositions.flatMap((p) => p.creneaux).find((c) => c.id === sondage.creneau_retenu_id);

  function basculer(id: number) {
    setChoix((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  }

  async function enregistrer() {
    setBusy(true);
    try {
      const s = await api.put<Sondage>(`/ag/${agId}/sondage/mes-disponibilites`, { creneau_ids: choix });
      setSondage(s);
      setChoix(s.propositions.flatMap((p) => p.creneaux.filter((c) => c.ma_dispo).map((c) => c.id)));
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  async function retenir(creneauId: number) {
    const c = sondage?.propositions.flatMap((p) => p.creneaux).find((x) => x.id === creneauId);
    if (!c) return;
    if (!confirm(`Retenir le créneau du ${fmtDateTime(c.debut)} ? L'AG sera fixée à cette date et le sondage clos ; `
      + "les copropriétaires ne pourront plus répondre.")) return;
    try {
      await api.post(`/ag/${agId}/sondage/valider`, { creneau_id: creneauId });
      onAgChanged();
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur");
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-slate-700">📅 Sondage de dates — disponibilités</p>
        <Badge color={clos ? "green" : limitePassee ? "amber" : "indigo"}>
          {clos ? "Sondage clos" : limitePassee ? "Date limite passée" : "Sondage en cours"}
        </Badge>
      </div>
      <p className="text-xs text-slate-500">
        Réponses jusqu'au <b>{fmtDateTime(sondage.date_limite)}</b>.
        {clos && retenu && <> Créneau retenu : <b>{fmtDateTime(retenu.debut)}</b> — l'AG est fixée à cette date.</>}
        {!clos && limitePassee && " La date limite est passée : les réponses ne sont plus modifiables."}
        {!verrouille && " Chaque créneau coché est une heure où vous êtes disponible."}
      </p>

      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100 bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-3 py-2 font-medium">Créneau</th>
              <th className="px-3 py-2 text-center font-medium">Personnes</th>
              <th className="px-3 py-2 text-center font-medium">Tantièmes</th>
              {proprietaire && !verrouille && <th className="px-3 py-2 text-center font-medium">Je suis dispo</th>}
              {isSyndic && !clos && <th className="px-3 py-2" />}
            </tr>
          </thead>
          <tbody>
            {sondage.propositions.map((p) => (
              <Fragment key={p.id}>
                <tr className="bg-slate-50">
                  <td colSpan={proprietaire && !verrouille ? 4 : 3} className="px-3 py-1.5 text-xs font-semibold text-slate-600">
                    {fmtDate(p.date)} · {p.heure_debut}–{p.heure_fin}
                  </td>
                  {isSyndic && !clos && <td />}
                </tr>
                {p.creneaux.map((c) => (
                  <tr key={c.id} className={`border-b border-slate-50 last:border-0 ${c.meilleur ? "bg-indigo-50" : ""}`}>
                    <td className="whitespace-nowrap px-3 py-2 text-slate-700">
                      {c.debut.slice(11, 16)}–{c.fin.slice(11, 16)}
                      {c.meilleur && <span className="ml-2"><Badge color="indigo">Meilleur créneau</Badge></span>}
                    </td>
                    <td className="px-3 py-2 text-center tabular-nums text-slate-700">{c.nb_disponibles}</td>
                    <td className="px-3 py-2 text-center tabular-nums text-slate-700">{c.tantiemes_disponibles} ‰</td>
                    {proprietaire && !verrouille && (
                      <td className="px-3 py-2 text-center">
                        <input type="checkbox" checked={choix.includes(c.id)} onChange={() => basculer(c.id)}
                          className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" />
                      </td>
                    )}
                    {isSyndic && !clos && (
                      <td className="px-2 py-2 text-right">
                        <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => retenir(c.id)}>
                          Retenir ce créneau
                        </Button>
                      </td>
                    )}
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      {proprietaire && !verrouille && (
        <div className="flex items-center gap-2">
          <Button variant="secondary" className="px-2.5 py-1.5 text-xs" disabled={busy} onClick={enregistrer}>
            {busy ? "Enregistrement…" : "Enregistrer mes disponibilités"}
          </Button>
          <span className="text-xs text-slate-500">Le jeu complet remplace vos réponses précédentes.</span>
        </div>
      )}
      {!proprietaire && !isSyndic && (
        <p className="text-xs text-slate-500">Seuls les copropriétaires de l'immeuble peuvent répondre au sondage.</p>
      )}
    </div>
  );
}
