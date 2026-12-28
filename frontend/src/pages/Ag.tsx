import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { api } from "../api";
import { useUser } from "../auth";
import type { AG, Invitation, Lot, Majorite, Resolution } from "../types";
import { fmtDate, fmtDateOuDefinir } from "../types";
import { Button, Card, Empty } from "../components/ui";
import { MandatsCard } from "../components/Mandats";
import { ResolutionsTypesModal } from "../components/ResolutionsTypes";
import CarteAg, { BadgeStatut } from "./ag/CarteAg";
import HistoriqueAg from "./ag/HistoriqueAg";
import { OngletsAg } from "./ag/OngletsAg";
import ModalAg from "./ag/ModalAg";
import ModalResolution from "./ag/ModalResolution";
import { estEtape, etapeParDefaut, libelleTypeAg, trierAVenir, trierHistorique, type Etape } from "./ag/etapes";
import { signalerErreur } from "../erreurs";

const ONGLETS_PAGE = [
  { cle: "a-venir", libelle: "À venir", to: "/ag" },
  { cle: "historique", libelle: "Historique", to: "/ag/historique" },
];

/**
 * Page Assemblées générales : deux onglets de page (À venir / Historique), et pour une AG une carte
 * avec quatre onglets (Date, Ordre du jour, Convocation, Séance).
 *
 * L'onglet vit dans le CHEMIN (`/ag/5/date`, `/ag/historique`) pour que les liens d'e-mail et le
 * bouton Retour tombent sur le bon écran. `/ag` reste valable : une seule AG à venir, il ouvre sa
 * carte ; aucune, il bascule sur l'historique.
 */
export default function Ag() {
  const { user } = useUser();
  const isSyndic = user?.role === "syndic";
  const { agId, etape } = useParams();
  const { pathname } = useLocation();
  const navigate = useNavigate();

  const [types, setTypes] = useState<{ agId: number; jour: string } | null>(null);   // résolutions types
  const [ags, setAgs] = useState<AG[]>([]);
  const [lots, setLots] = useState<Lot[]>([]);
  const [majorites, setMajorites] = useState<Record<string, Majorite>>({});
  const [modal, setModal] = useState<null | { type: "ag"; ag?: AG } | { type: "resolution"; agId: number; resolution?: Resolution }>(null);
  const [error, setError] = useState("");
  const [revMandats, setRevMandats] = useState(0);   // recharge les mandats après un vote ou une modification
  const [charge, setCharge] = useState(false);
  const [invitations, setInvitations] = useState<Invitation[] | null>(null);

  const load = useCallback(async () => {
    setRevMandats((n) => n + 1);
    const [a, l, m] = await Promise.all([
      api.get<AG[]>("/ag"),
      api.get<Lot[]>("/lots"),
      api.get<Record<string, Majorite>>("/majorites"),
    ]);
    setAgs(a);
    setLots(l);
    setMajorites(m);
  }, []);
  useEffect(() => { load().catch(() => signalerErreur("Impossible de charger les assemblées générales")).finally(() => setCharge(true)); }, [load]);

  const total = lots.reduce((s, l) => s + l.tantiemes, 0);

  const aVenir = useMemo(() => trierAVenir(ags.filter((a) => a.statut !== "terminee")), [ags]);
  const terminees = useMemo(() => trierHistorique(ags.filter((a) => a.statut === "terminee")), [ags]);
  const id = agId !== undefined && /^\d+$/.test(agId) ? Number(agId) : null;
  const ag = id !== null ? ags.find((a) => a.id === id) ?? null : null;
  const vueHistorique = pathname.replace(/\/+$/, "").endsWith("/historique");
  const actifPage = vueHistorique || ag?.statut === "terminee" ? "historique" : "a-venir";

  // Liste des invitations de l'AG affichée : l'onglet Convocation n'existe pour un copropriétaire que
  // si cette liste lui est visible (condition inchangée depuis avant la refonte).
  const agCourante = ag?.id ?? null;
  useEffect(() => {
    setInvitations(null);
    if (agCourante === null) return;
    let vivant = true;
    api.get<Invitation[]>(`/ag/${agCourante}/invitations`)
      .then((i) => { if (vivant) setInvitations(i); })
      .catch(() => { if (vivant) setInvitations([]); });
    return () => { vivant = false; };
  }, [agCourante]);

  const rechargerInvitations = useCallback(() => {
    if (agCourante === null) return;
    api.get<Invitation[]>(`/ag/${agCourante}/invitations`).then(setInvitations).catch(() => signalerErreur("Impossible de charger les invitations"));
  }, [agCourante]);

  // URL canonique : une étape inconnue, un identifiant inconnu ou un onglet interdit redirigent
  // (replace) vers l'étape par défaut, jamais vers une page vide.
  useEffect(() => {
    if (!charge) return;
    if (agId === undefined) {
      if (vueHistorique) return;
      if (aVenir.length === 1) {
        navigate(`/ag/${aVenir[0].id}/${etapeParDefaut(aVenir[0], isSyndic)}`, { replace: true });
      } else if (aVenir.length === 0 && terminees.length > 0) {
        navigate("/ag/historique", { replace: true });
      }
      return;
    }
    if (!ag) { navigate("/ag", { replace: true }); return; }
    const defaut = etapeParDefaut(ag, isSyndic);
    if (etape === undefined || !estEtape(etape)) { navigate(`/ag/${ag.id}/${defaut}`, { replace: true }); return; }
    if (etape === "convocation" && !isSyndic) {
      if (invitations === null) return;                                        // liste en cours de lecture
      if (invitations.length === 0) navigate(`/ag/${ag.id}/${defaut}`, { replace: true });
    }
  }, [charge, agId, etape, ag, aVenir, terminees, isSyndic, invitations, navigate, vueHistorique]);

  async function supprimerAg(cible: AG) {
    const quoi = `${cible.type_ag === "consultation_ecrite" ? "la consultation écrite" : "l'AG"} `
      + (cible.date ? `du ${fmtDate(cible.date)}` : "dont la date reste à fixer");
    if (!confirm(`Supprimer ${quoi} ? Ses ${cible.resolutions.length} résolution(s), les votes, les réponses et pouvoirs, les `
      + "votes par correspondance et le sondage de dates seront supprimés. Une approbation des comptes votée à cette AG "
      + "sera retirée de l'exercice. C'est définitif.")) return;
    try { await api.del(`/ag/${cible.id}`); setError(""); load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
  }

  const defaut = ag ? etapeParDefaut(ag, isSyndic) : "date";
  let etapeAffichee: Etape = ag && etape !== undefined && estEtape(etape) ? etape : defaut;
  if (ag && etapeAffichee === "convocation" && !isSyndic && (invitations?.length ?? 0) === 0) etapeAffichee = defaut;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-slate-800">Assemblées générales</h1>
          <p className="text-sm text-slate-500">
            Sondage de dates, e-mails d'information, votes et majorités légales
          </p>
        </div>
        {isSyndic && <Button onClick={() => setModal({ type: "ag" })}>+ Nouvelle AG</Button>}
      </div>

      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      <OngletsAg onglets={ONGLETS_PAGE} actif={actifPage} label="Assemblées à venir et historique" />

      {!charge ? null : ag ? (
        <CarteAg ag={ag} etape={etapeAffichee} lots={lots} total={total} majorites={majorites} isSyndic={isSyndic}
          invitations={invitations ?? []}
          onModifier={() => setModal({ type: "ag", ag })}
          onSupprimer={() => supprimerAg(ag)}
          onNouvelleResolution={() => setModal({ type: "resolution", agId: ag.id })}
          onEditResolution={(r) => setModal({ type: "resolution", agId: ag.id, resolution: r })}
          onTypes={() => { if (ag.date) setTypes({ agId: ag.id, jour: ag.date }); }}
          onAgChanged={load} onInvitationsChanged={rechargerInvitations} onError={setError} />
      ) : vueHistorique ? (
        <div className="space-y-6">
          <HistoriqueAg ags={terminees} lots={lots} total={total} majorites={majorites} isSyndic={isSyndic} />
          <MandatsCard isSyndic={isSyndic} ags={ags} rev={revMandats} />
        </div>
      ) : (
        <ListeAVenir ags={ags} aVenir={aVenir} isSyndic={isSyndic} />
      )}

      {types && (
        <ResolutionsTypesModal agId={types.agId} jour={types.jour} onClose={() => setTypes(null)}
          onSaved={() => { setTypes(null); load(); }} onError={setError} />
      )}
      {modal?.type === "ag" && <ModalAg initial={modal.ag} onClose={() => setModal(null)} onSaved={() => { setModal(null); load(); }} onError={setError} />}
      {modal?.type === "resolution" && (
        <ModalResolution agId={modal.agId} initial={modal.resolution} majorites={majorites}
          consultation={ags.find((a) => a.id === modal.agId)?.type_ag === "consultation_ecrite"} onClose={() => setModal(null)} onSaved={() => { setModal(null); load(); }} onError={setError} />
      )}
    </div>
  );
}

/** Liste des AG à venir (plusieurs) : un résumé par AG et un bouton d'ouverture. */
function ListeAVenir({ ags, aVenir, isSyndic }: { ags: AG[]; aVenir: AG[]; isSyndic: boolean }) {
  if (ags.length === 0) {
    return <Empty text="Aucune assemblée. Créez la prochaine AG : proposez des dates, envoyez les convocations, suivez les votes." />;
  }
  if (aVenir.length === 0) {
    return <Empty text="Aucune assemblée à venir. Les assemblées terminées sont dans l'onglet Historique." />;
  }
  return (
    <div className="space-y-3">
      {aVenir.map((ag) => (
        <Card
          key={ag.id}
          title={
            <span className="flex flex-wrap items-center gap-2">
              {libelleTypeAg(ag)}
              <span className="text-slate-400">·</span>
              {fmtDateOuDefinir(ag.date)}
              {ag.date && ag.heure && <span className="font-normal text-slate-400">à {ag.heure}</span>}
              {ag.lieu && <span className="font-normal text-slate-400">· {ag.lieu}</span>}
            </span>
          }
          action={
            <div className="flex items-center gap-2">
              <BadgeStatut statut={ag.statut} />
              <a href={`/ag/${ag.id}/${etapeParDefaut(ag, isSyndic)}`}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700">
                Ouvrir
              </a>
            </div>
          }
        >
          <p className="text-xs text-slate-500">
            {ag.resolutions.length} résolution(s) à l'ordre du jour ·{" "}
            {ag.sondage
              ? (ag.sondage.statut === "clos" ? "sondage de dates clos" : "sondage de dates en cours")
              : ag.date ? "date fixée" : "aucune date fixée"}
          </p>
        </Card>
      ))}
    </div>
  );
}
