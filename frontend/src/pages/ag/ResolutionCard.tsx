import { Link } from "react-router";
import { api } from "../../api";
import { Badge, Button } from "../../components/ui";
import type { Lot, Majorite, Resolution } from "../../types";
import { useCles } from "../../components/Cles";
import { BoutonVoteEnLigne } from "../../components/VoteEnDirect";
import { NATURES } from "./etapes";
import { TexteRiche } from "../../components/TexteRiche";

/** Tri « nature » des numéros de lot (« 3 » avant « 10 »). */
function numeroFr(a: string, b: string): number {
  return a.localeCompare(b, "fr", { numeric: true });
}

/** Lot principal d'un lot (lui-même s'il n'est pas une annexe). */
function racineLot(lot: Lot, parId: Map<number, Lot>): Lot {
  let p = lot;
  const vus = new Set<number>([lot.id]);
  while (p.lot_principal_id != null && !vus.has(p.lot_principal_id)) {
    const parent = parId.get(p.lot_principal_id);
    if (!parent) break;
    vus.add(parent.id);
    p = parent;
  }
  return p;
}

/** Lots d'un copropriétaire : lot principal d'abord, puis ses annexes, par numéro (« Lots 10, 3, 5 »). */
function ordonnerLots(lots: Lot[], parId: Map<number, Lot>): Lot[] {
  const rang = (l: Lot) => {
    const r = racineLot(l, parId);
    return [r.numero, l.id === r.id ? "0" : "1", l.numero];
  };
  return [...lots].sort((a, b) => {
    const ra = rang(a), rb = rang(b);
    return numeroFr(ra[0], rb[0]) || numeroFr(ra[1], rb[1]) || numeroFr(ra[2], rb[2]);
  });
}

/** « Lot 3 » ou « Lots 10, 3, 5 ». */
function libelleLots(lots: Lot[]): string {
  if (lots.length === 0) return "—";
  if (lots.length === 1) return `Lot ${lots[0].numero}`;
  return `Lots ${lots.map((l) => l.numero).join(", ")}`;
}

export default function ResolutionCard({ r, lots, total, majorites, isSyndic, seance, aUnSecondVote, lecture = false, replie = false, onBasculer, onEdit, onChanged, onError }: {
  r: Resolution; lots: Lot[]; total: number; majorites: Record<string, Majorite>;
  isSyndic: boolean; seance: boolean; aUnSecondVote: boolean;
  lecture?: boolean;   // Historique : lecture seule, aucun bouton ni case « amendée », détail des votes
  replie?: boolean;    // Ordre du jour : repliée par défaut, un clic sur la ligne la déplie
  onBasculer?: () => void;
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
  const repliable = !lecture && onBasculer !== undefined;
  const ouvert = !repliable || !replie;
  // Base de calcul : le total de référence du moteur (réduit par l'art. 22 le cas échéant).
  const base = res && res.total > 0 ? res.total : total;
  const pct = base > 0 ? (res ? (res.pour / base) * 100 : 0) : 0;
  const majorite = majorites[r.majorite];

  // Saisie par copropriétaire (art. 22 de la loi 65-557 : chaque copropriétaire a autant de voix
  // que de quotes-parts) : une tuile par propriétaire, regroupant tous ses lots votants. Un lot
  // sans propriétaire reste seul sur sa tuile. Les vendeurs (anciens propriétaires) n'ont plus de
  // lot : ils n'apparaissent donc pas.
  const parId = new Map(lots.map((l) => [l.id, l]));
  const groupes: { cle: string; nom: string; lots: Lot[]; tantiemes: number }[] = [];
  const parCle = new Map<string, (typeof groupes)[number]>();
  for (const lot of votants) {
    const cleGroupe = lot.proprietaire_id != null ? `p${lot.proprietaire_id}` : `lot${lot.id}`;
    let g = parCle.get(cleGroupe);
    if (!g) {
      g = {
        cle: cleGroupe,
        nom: lot.proprietaire_id != null ? (lot.proprietaire_nom || `Compte #${lot.proprietaire_id}`) : "Sans propriétaire",
        lots: [], tantiemes: 0,
      };
      parCle.set(cleGroupe, g);
      groupes.push(g);
    }
    g.lots.push(lot);
    g.tantiemes += lot.tantiemes;
  }
  for (const g of groupes) g.lots = ordonnerLots(g.lots, parId);

  /** Voix commune aux lots du groupe, ou « mixte » si ses lots ont des voix différentes. */
  function voixDuGroupe(g: { lots: Lot[] }): string {
    const voix = new Set(g.lots.map((l) => r.votes.find((x) => x.lot_id === l.id)?.voix ?? "null"));
    return voix.size === 1 ? [...voix][0] : "mixte";
  }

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

  /** Une voix pour tous les lots votants du copropriétaire (remet d'accord des voix mixtes). */
  async function vote(groupe: { lots: Lot[] }, voix: string) {
    try {
      for (const lot of groupe.lots) {
        await api.post(`/resolutions/${r.id}/votes`, { lot_id: lot.id, voix });
      }
      await api.post(`/resolutions/${r.id}/calculer`);
      onChanged();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }

  return (
    <div data-resolution={r.id} data-replie={ouvert ? "non" : "oui"} className="rounded-lg border border-slate-200 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        {repliable ? (
          <button type="button" onClick={onBasculer} aria-expanded={ouvert} data-bascule={r.id}
            className="min-w-0 flex-1 text-left">
            <span className="block font-medium text-slate-800">
              <span className="mr-1 text-slate-400">{ouvert ? "▾" : "▸"}</span>
              <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-bold text-slate-500">Résolution {r.numero}</span>
              {r.libelle}
            </span>
            <span className="mt-0.5 block text-xs text-slate-500">
              {r.nature && r.nature !== "autre" && <b>{NATURES[r.nature] ?? r.nature} · </b>}
              {majorite?.label ?? r.majorite}
              {res && (
                <>
                  {" · "}Pour : <b className="text-emerald-600 tabular-nums">{res.pour}‰</b>
                  {" · "}Contre : <b className="text-red-600 tabular-nums">{res.contre}‰</b>
                  {" · "}Abst. : <b className="tabular-nums">{res.abstention}‰</b>
                </>
              )}
            </span>
          </button>
        ) : (
          <div className="min-w-0">
            <p className="font-medium text-slate-800">
              <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-bold text-slate-500">Résolution {r.numero}</span>
              {r.libelle}
            </p>
            <p className="mt-0.5 text-xs text-slate-500">
              {r.nature && r.nature !== "autre" && <b>{NATURES[r.nature] ?? r.nature} · </b>}
              {majorite?.label ?? r.majorite} · {majorite?.description ?? ""}
            </p>
          </div>
        )}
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
            <Link
              to={`/sommes-dues?resolution=${r.id}&libelle=${encodeURIComponent(r.libelle)}`}
              className="rounded-lg px-2 py-1 text-xs font-medium text-indigo-600 hover:bg-indigo-50"
              data-bouton="plan-reglement"
            >
              Créer un plan de règlement
            </Link>
          )}
          {!lecture && isSyndic && (
            <Button variant="ghost" className="px-2 py-1 text-xs text-red-600" onClick={supprimer}>Supprimer</Button>
          )}
        </div>
      </div>

      {ouvert && r.texte && <TexteRiche html={r.texte} className="mt-1 text-xs text-slate-500" />}

      {ouvert && res && (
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

      {ouvert && lecture && <DetailVotes r={r} lots={lots} base={base} />}
      {ouvert && !lecture && isSyndic && r.second_vote_de_id === null && (
        <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
          <input type="checkbox" checked={!!r.amendee} onChange={(e) => amender(e.target.checked)} />
          Amendée en séance (les votes « pour » par correspondance comptent comme défaillants, art. 17-1 A)
        </label>
      )}
      {ouvert && !lecture && isSyndic && (
        <details className="mt-3 rounded-lg border border-slate-200" data-detail-votes="replie">
          <summary className="cursor-pointer px-2.5 py-1.5 text-xs font-medium text-slate-600">
            Détail des votes par copropriétaire ({groupes.length})
          </summary>
          <div className="grid grid-cols-2 gap-1.5 p-2 sm:grid-cols-4 lg:grid-cols-6">
            {groupes.map((g) => {
              const current = voixDuGroupe(g);
              return (
                <div key={g.cle} data-tuile={g.cle} data-lots={g.lots.map((l) => l.numero).join(",")}
                     className="rounded border border-slate-200 p-1.5">
                  <p className="text-center text-xs font-semibold text-slate-700">{g.nom}</p>
                  <p className="mb-1 text-center text-[11px] text-slate-500" title={`${g.tantiemes} millièmes`}>
                    {libelleLots(g.lots)} <span className="tabular-nums">({g.tantiemes}‰)</span>
                    {current === "mixte" && (
                      <span className="ml-1 font-medium text-amber-600" title="Voix différentes selon ses lots : un clic les remet d'accord">mixte</span>
                    )}
                  </p>
                  <div className="grid grid-cols-3 gap-0.5 text-center">
                    {(["pour", "contre", "abstention"] as const).map((voix) => (
                      <button
                        key={voix}
                        onClick={() => vote(g, voix)}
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
        </details>
      )}
    </div>
  );
}

const LIBELLE_VOIX: Record<string, string> = { pour: "Pour", contre: "Contre", abstention: "Abstention", "null": "Non exprimé" };

/**
 * Détail des votes d'une résolution terminée, en lecture seule : une ligne par copropriétaire
 * (ses lots votants regroupés, tantièmes cumulés), comme la saisie de la séance — un lot sans
 * propriétaire reste seul sur sa ligne. Les votes viennent de l'API (`votes[].lot_id` + `voix`),
 * les propriétaires de `GET /api/lots` ; aucun appel supplémentaire. Un lot sans vote n'a pas
 * de ligne : le total non exprimé est calculé sur la base de référence du moteur (`resultat.total`).
 */
function DetailVotes({ r, lots, base }: { r: Resolution; lots: Lot[]; base: number }) {
  const parLot = new Map(lots.map((l) => [l.id, l]));
  type Ligne = {
    cle: string; nom: string; lots: Lot[]; tantiemes: number;
    voix: Set<string>; detail: { lot: string; voix: string }[];
  };
  const parCle = new Map<string, Ligne>();
  for (const v of r.votes) {
    const lot = parLot.get(v.lot_id);
    const pid = lot?.proprietaire_id ?? null;
    const cle = pid != null ? `p${pid}` : `lot${v.lot_id}`;
    let ligne = parCle.get(cle);
    if (!ligne) {
      ligne = {
        cle,
        nom: pid != null ? (lot?.proprietaire_nom || `Compte #${pid}`) : "Sans propriétaire",
        lots: [], tantiemes: 0, voix: new Set<string>(), detail: [],
      };
      parCle.set(cle, ligne);
    }
    if (lot) {
      ligne.lots.push(lot);
      ligne.tantiemes += lot.tantiemes;
    }
    ligne.voix.add(v.voix);
    ligne.detail.push({ lot: lot ? `Lot ${lot.numero}` : `Lot ${v.lot_id}`, voix: LIBELLE_VOIX[v.voix] ?? v.voix });
  }
  const lignes = [...parCle.values()];
  for (const l of lignes) l.lots = ordonnerLots(l.lots, parLot);
  const premier = (l: Ligne) => l.lots[0]?.numero ?? "\uffff";
  lignes.sort((a, b) => numeroFr(premier(a), premier(b)) || a.nom.localeCompare(b.nom, "fr"));
  const exprimes = r.resultat ? r.resultat.pour + r.resultat.contre + r.resultat.abstention : 0;
  const nonExprimes = Math.max(0, base - exprimes);
  return (
    <div className="mt-3 rounded-lg bg-slate-50 p-2.5">
      <p className="text-xs font-semibold text-slate-600">Détail des votes par copropriétaire (tantièmes en ‰)</p>
      {lignes.length === 0 ? (
        <p className="mt-1 text-xs text-slate-500">Aucun vote enregistré pour cette résolution.</p>
      ) : (
        <table className="mt-1.5 w-full table-fixed border-collapse text-xs">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="w-1/3 pb-1 font-medium">Copropriétaire</th>
              <th className="w-1/4 pb-1 font-medium">Lots</th>
              <th className="w-1/6 pb-1 font-medium">Tantièmes</th>
              <th className="w-1/4 pb-1 font-medium">Vote</th>
            </tr>
          </thead>
          <tbody>
            {lignes.map((l) => {
              const mixte = l.voix.size > 1;
              const voix = [...l.voix][0];
              return (
                <tr key={l.cle} data-ligne={l.cle} className="border-t border-slate-200">
                  <td className="py-1 pr-1 font-medium text-slate-700">{l.nom}</td>
                  <td className="py-1 pr-1 text-slate-600">
                    {l.lots.length > 0 ? libelleLots(l.lots) : l.detail.map((d) => d.lot).join(", ")}
                  </td>
                  <td className="py-1 tabular-nums text-slate-600">{l.lots.length > 0 ? `${l.tantiemes} ‰` : "—"}</td>
                  <td className={`py-1 font-medium ${mixte ? "text-amber-700" : voix === "pour" ? "text-emerald-700" : voix === "contre" ? "text-red-700" : "text-slate-600"}`}>
                    {mixte
                      ? <span title={l.detail.map((d) => `${d.lot} : ${d.voix}`).join(" ; ")}>Mixte</span>
                      : (LIBELLE_VOIX[voix] ?? voix)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <p className="mt-1.5 text-xs text-slate-500">
        {lignes.length} copropriétaire(s) votant(s) · {r.votes.length} lot(s)
        {nonExprimes > 0 && <> · <span className="tabular-nums">{nonExprimes} ‰</span> non exprimés</>}
      </p>
    </div>
  );
}
