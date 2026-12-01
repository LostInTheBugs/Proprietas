import { api } from "../../api";
import { Badge, Button } from "../../components/ui";
import type { Lot, Majorite, Resolution } from "../../types";
import { useCles } from "../../components/Cles";
import { BoutonVoteEnLigne } from "../../components/VoteEnDirect";
import { NATURES } from "./etapes";

export default function ResolutionCard({ r, lots, total, majorites, isSyndic, seance, aUnSecondVote, lecture = false, onEdit, onChanged, onError }: {
  r: Resolution; lots: Lot[]; total: number; majorites: Record<string, Majorite>;
  isSyndic: boolean; seance: boolean; aUnSecondVote: boolean;
  lecture?: boolean;   // Historique : lecture seule, aucun bouton ni case « amendée », détail des votes
  onEdit: () => void; onChanged: () => void; onError: (e: string) => void;
}) {
  async function supprimer() {
    if (!confirm(`Supprimer la résolution n° ${r.numero} « ${r.libelle} » et ses votes ?`)) return;
    try { await api.del(`/resolutions/${r.id}`); onChanged(); } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }
  const [cles] = useCles();
  // Résolution sur une clé (art. 24, dernier alinéa) : seuls les lots de la clé votent, avec ses millièmes.
  const cle = r.cle_id != null ? cles.find((c) => c.id === r.cle_id) : undefined;
  const votants = cle
    ? lots.filter((l) => cle.lots.some((x) => x.lot_id === l.id))
        .map((l) => ({ ...l, tantiemes: cle.lots.find((x) => x.lot_id === l.id)?.tantiemes ?? 0 }))
    : lots;
  const res = r.resultat;
  // Base de calcul : le total de référence du moteur (réduit par l'art. 22 le cas échéant).
  const base = res && res.total > 0 ? res.total : total;
  const pct = base > 0 ? (res ? (res.pour / base) * 100 : 0) : 0;
  const majorite = majorites[r.majorite];

  async function secondVote() {
    try {
      await api.post(`/resolutions/${r.id}/second-vote`);
      onChanged();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }

  async function amender(amendee: boolean) {
    try {
      await api.put(`/resolutions/${r.id}/amendee`, { amendee });
      await api.post(`/resolutions/${r.id}/calculer`);
      onChanged();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }

  async function vote(lotId: number, voix: string) {
    try {
      await api.post(`/resolutions/${r.id}/votes`, { lot_id: lotId, voix });
      await api.post(`/resolutions/${r.id}/calculer`);
      onChanged();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }

  return (
    <div className="rounded-lg border border-slate-200 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium text-slate-800">
            <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-bold text-slate-500">Résolution {r.numero}</span>
            {r.libelle}
          </p>
          <p className="mt-0.5 text-xs text-slate-500">
            {r.nature && r.nature !== "autre" && <b>{NATURES[r.nature] ?? r.nature} · </b>}
            {majorite?.label ?? r.majorite} · {majorite?.description ?? ""}
          </p>
          {r.texte && <p className="mt-1 text-xs text-slate-500">{r.texte}</p>}
        </div>
        <div className="flex items-center gap-2">
          {r.second_vote_de_id !== null && <Badge color="indigo">Second vote</Badge>}
          {r.amendee && <Badge color="amber">Amendée en séance</Badge>}
          {r.vote_en_ligne === "ouvert" && <Badge color="indigo">Vote en ligne ouvert</Badge>}
          {!lecture && isSyndic && seance && (
            <BoutonVoteEnLigne resolutionId={r.id} etat={r.vote_en_ligne ?? ""} onChanged={onChanged} onError={onError} />
          )}
          {r.cle_id != null && <Badge color="indigo">Clé : {r.cle_nom || cle?.nom || "?"}</Badge>}
          {r.statut === "a_voter" && <Badge color="amber">À voter</Badge>}
          {r.statut === "adoptee" && <Badge color="green">Adoptée</Badge>}
          {r.statut === "rejetee" && <Badge color="red">Rejetée</Badge>}
          {!lecture && isSyndic && r.second_vote_de_id === null && (
            <Button variant="ghost" className="px-2 py-1 text-xs" onClick={onEdit}>Modifier</Button>
          )}
          {!lecture && isSyndic && (
            <Button variant="ghost" className="px-2 py-1 text-xs text-red-600" onClick={supprimer}>Supprimer</Button>
          )}
        </div>
      </div>

      {res && (
        <div className="mt-3">
          <div className="flex items-center gap-3 text-xs text-slate-500">
            <span>
              Pour : <b className="text-emerald-600 tabular-nums">{res.pour}‰</b>
            </span>
            <span>
              Contre : <b className="text-red-600 tabular-nums">{res.contre}‰</b>
            </span>
            <span>
              Abstention : <b className="tabular-nums">{res.abstention}‰</b>
            </span>
            <span className="ml-auto font-medium">{pct.toFixed(0)} % des millièmes pour</span>
          </div>
          <div className="mt-1.5 flex h-2 overflow-hidden rounded-full bg-slate-100">
            <div className="bg-emerald-500" style={{ width: `${(res.pour / base) * 100}%` }} />
            <div className="bg-red-400" style={{ width: `${(res.contre / base) * 100}%` }} />
            <div className="bg-slate-300" style={{ width: `${(res.abstention / base) * 100}%` }} />
          </div>
          {r.majorite === "art26" && (
            <p className="mt-1.5 text-xs text-slate-600">
              Membres pour : <b className="tabular-nums">{res.membres_pour} / {res.nb_membres}</b> (majorité des membres requise)
            </p>
          )}
          <p className={`mt-1.5 text-xs ${res.regime_deux || res.reduction_art22 !== null ? "font-medium text-indigo-600" : "text-slate-500"}`}>
            ℹ {res.detail}
          </p>
          {!lecture && isSyndic && res.second_vote_possible && !aUnSecondVote && (
            <Button variant="secondary" className="mt-2 px-2.5 py-1.5 text-xs" onClick={secondVote}>
              Procéder au second vote ({res.second_vote_possible === "art24" ? "art. 24" : "art. 25"})
            </Button>
          )}
        </div>
      )}

      {lecture && <DetailVotes r={r} lots={lots} base={base} />}
      {!lecture && isSyndic && r.second_vote_de_id === null && (
        <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
          <input type="checkbox" checked={!!r.amendee} onChange={(e) => amender(e.target.checked)} />
          Amendée en séance (les votes « pour » par correspondance comptent comme défaillants, art. 17-1 A)
        </label>
      )}
      {!lecture && isSyndic && (
        <div className="mt-3 grid grid-cols-2 gap-1.5 sm:grid-cols-4 lg:grid-cols-6">
          {votants.map((lot) => {
            const v = r.votes.find((x) => x.lot_id === lot.id);
            const current = v?.voix ?? "null";
            return (
              <div key={lot.id} className="rounded border border-slate-200 p-1.5">
                <p className="mb-1 text-center text-xs font-semibold text-slate-600">
                  Lot {lot.numero} <span className="font-normal text-slate-500">({lot.tantiemes}‰)</span>
                </p>
                <div className="grid grid-cols-3 gap-0.5 text-center">
                  {(["pour", "contre", "abstention"] as const).map((voix) => (
                    <button
                      key={voix}
                      onClick={() => vote(lot.id, voix)}
                      className={`rounded py-1 text-[11px] font-medium transition-colors ${
                        current === voix
                          ? voix === "pour"
                            ? "bg-emerald-500 text-white"
                            : voix === "contre"
                              ? "bg-red-500 text-white"
                              : "bg-slate-400 text-white"
                          : "bg-slate-50 text-slate-500 hover:bg-slate-100"
                      }`}
                    >
                      {voix === "pour" ? "Pour" : voix === "contre" ? "Contre" : "Abst."}
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

const LIBELLE_VOIX: Record<string, string> = { pour: "Pour", contre: "Contre", abstention: "Abstention" };

/**
 * Détail des votes d'une résolution terminée, en lecture seule : un vote par lot (numéro et
 * tantièmes), tel que l'API le renvoie (`votes[].lot_id` + `lot_id.voix`). Aucune donnée
 * supplémentaire n'est demandée au serveur ; les lots viennent de `GET /api/lots`, déjà public
 * aux membres de la copropriété. Un lot sans vote n'a pas de ligne : le total non exprimé est
 * calculé sur la base de référence du moteur (`resultat.total`).
 */
function DetailVotes({ r, lots, base }: { r: Resolution; lots: Lot[]; base: number }) {
  const parLot = new Map(lots.map((l) => [l.id, l]));
  const lignes = [...r.votes].sort((a, b) => {
    const na = parLot.get(a.lot_id)?.numero ?? "";
    const nb = parLot.get(b.lot_id)?.numero ?? "";
    return na.localeCompare(nb, "fr", { numeric: true });
  });
  const exprimes = r.resultat ? r.resultat.pour + r.resultat.contre + r.resultat.abstention : 0;
  const nonExprimes = Math.max(0, base - exprimes);
  return (
    <div className="mt-3 rounded-lg bg-slate-50 p-2.5">
      <p className="text-xs font-semibold text-slate-600">Détail des votes par lot (tantièmes en ‰)</p>
      {lignes.length === 0 ? (
        <p className="mt-1 text-xs text-slate-500">Aucun vote enregistré pour cette résolution.</p>
      ) : (
        <table className="mt-1.5 w-full table-fixed border-collapse text-xs">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="w-1/3 pb-1 font-medium">Lot</th>
              <th className="w-1/3 pb-1 font-medium">Tantièmes</th>
              <th className="w-1/3 pb-1 font-medium">Vote</th>
            </tr>
          </thead>
          <tbody>
            {lignes.map((v) => {
              const lot = parLot.get(v.lot_id);
              return (
                <tr key={v.id} className="border-t border-slate-200">
                  <td className="py-1 font-medium text-slate-700">Lot {lot?.numero ?? v.lot_id}</td>
                  <td className="py-1 tabular-nums text-slate-600">{lot ? `${lot.tantiemes} ‰` : "—"}</td>
                  <td className={`py-1 font-medium ${
                    v.voix === "pour" ? "text-emerald-700" : v.voix === "contre" ? "text-red-700" : "text-slate-600"
                  }`}>
                    {LIBELLE_VOIX[v.voix] ?? v.voix}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <p className="mt-1.5 text-xs text-slate-500">
        {lignes.length} lot(s) votant(s)
        {nonExprimes > 0 && <> · <span className="tabular-nums">{nonExprimes} ‰</span> non exprimés</>}
      </p>
    </div>
  );
}
