import type { AG, Invitation, Lot, Majorite, Resolution } from "../../types";
import { fmtDateOuDefinir } from "../../types";
import { Badge, Button, Card } from "../../components/ui";
import { ETAPES, libelleTypeAg, type Etape } from "./etapes";
import { OngletsAg } from "./OngletsAg";
import OngletDate from "./OngletDate";
import OngletOrdreDuJour from "./OngletOrdreDuJour";
import OngletConvocation from "./OngletConvocation";
import OngletSeance from "./OngletSeance";

export function BadgeStatut({ statut }: { statut: string }) {
  return (
    <Badge color={statut === "terminee" ? "green" : statut === "convoquee" ? "indigo" : "amber"}>
      {statut === "terminee" ? "Terminée" : statut === "convoquee" ? "Convoquée" : "Projet"}
    </Badge>
  );
}

/** En-tête d'une AG (type, date, lieu, badges, actions) + ses quatre onglets. */
export default function CarteAg({ ag, etape, lots, total, majorites, isSyndic, invitations,
  onModifier, onSupprimer, onNouvelleResolution, onEditResolution, onTypes, onAgChanged, onInvitationsChanged, onError }: {
  ag: AG; etape: Etape; lots: Lot[]; total: number; majorites: Record<string, Majorite>;
  isSyndic: boolean; invitations: Invitation[];
  onModifier: () => void; onSupprimer: () => void; onNouvelleResolution: () => void;
  onEditResolution: (r: Resolution) => void; onTypes: () => void;
  onAgChanged: () => void; onInvitationsChanged: () => void; onError: (e: string) => void;
}) {
  // La liste des invitations garde sa condition d'avant la refonte : l'onglet qui la porte suit.
  const convocationVisible = isSyndic || invitations.length > 0;
  const onglets = ETAPES
    .filter((e) => e.cle !== "convocation" || convocationVisible)
    .map((e) => ({ cle: e.cle, libelle: e.libelle, to: `/ag/${ag.id}/${e.cle}` }));

  return (
    <Card
      title={
        <span className="flex flex-wrap items-center gap-2">
          {libelleTypeAg(ag)}
          <span className="text-slate-400">·</span>
          {fmtDateOuDefinir(ag.date)}
          {ag.date && ag.heure && <span className="font-normal text-slate-400">à {ag.heure}</span>}
          {ag.sondage && (
            <Badge color={ag.sondage.statut === "clos" ? "green" : "amber"}>
              {ag.sondage.statut === "clos" ? "Sondage clos" : "Sondage en cours"}
            </Badge>
          )}
          {ag.lieu && <span className="font-normal text-slate-400">· {ag.lieu}</span>}
        </span>
      }
      action={
        <div className="flex flex-wrap items-center gap-2">
          <BadgeStatut statut={ag.statut} />
          {ag.rappel_jours > 0 && !ag.convocation_envoyee && ag.statut !== "terminee" && (
            <Badge color="indigo">⏰ E-mail d'information auto J-{ag.rappel_jours}</Badge>
          )}
          {ag.convocation_envoyee && (
            <Badge color="green">📨 Information envoyée par e-mail</Badge>
          )}
          {isSyndic && (
            <Button variant="ghost" className="px-2 py-1 text-xs" onClick={onModifier}>
              Modifier
            </Button>
          )}
          {isSyndic && (
            <Button variant="ghost" className="px-2 py-1 text-xs text-red-600" onClick={onSupprimer}>
              Supprimer
            </Button>
          )}
        </div>
      }
    >
      <div className="space-y-4">
        <OngletsAg onglets={onglets} actif={etape} label="Onglets de l'assemblée" />
        {etape === "date" && (
          <OngletDate ag={ag} isSyndic={isSyndic} onModifier={onModifier} onAgChanged={onAgChanged} onError={onError} />
        )}
        {etape === "ordre-du-jour" && (
          <OngletOrdreDuJour ag={ag} lots={lots} total={total} majorites={majorites} isSyndic={isSyndic}
            onNouvelleResolution={onNouvelleResolution} onTypes={onTypes} onEditResolution={onEditResolution}
            onAgChanged={onAgChanged} onError={onError} />
        )}
        {etape === "convocation" && (
          <OngletConvocation ag={ag} invitations={invitations} isSyndic={isSyndic}
            onAgChanged={onAgChanged} onInvitationsChanged={onInvitationsChanged} onError={onError} />
        )}
        {etape === "seance" && (
          <OngletSeance ag={ag} invitations={invitations} isSyndic={isSyndic}
            onAgChanged={onAgChanged} onError={onError} />
        )}
      </div>
    </Card>
  );
}
