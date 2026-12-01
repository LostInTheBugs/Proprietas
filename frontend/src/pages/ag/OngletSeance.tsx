import { useState } from "react";
import { api } from "../../api";
import { Button } from "../../components/ui";
import NotificationsPVPanel from "../../components/NotificationsPV";
import { CorrespondanceSyndic, MaReponseAg, PresencesSyndic } from "../../components/Presences";
import { VoteEnDirect } from "../../components/VoteEnDirect";
import type { AG, Invitation, InvitationsResult } from "../../types";
import { enSeance } from "./etapes";
import { LienPv } from "./LienPv";

/**
 * Onglet Séance : ce qui se passe le jour de l'assemblée et juste après — rejoindre la réunion,
 * vote en direct, présences et pouvoirs, votes par correspondance, PV, notification du PV.
 */
export default function OngletSeance({ ag, invitations, isSyndic, onAgChanged, onError }: {
  ag: AG; invitations: Invitation[]; isSyndic: boolean;
  onAgChanged: () => void; onError: (e: string) => void;
}) {
  const [busyPv, setBusyPv] = useState(false);
  const [envoiPv, setEnvoiPv] = useState<InvitationsResult | null>(null);
  const [revPresences, setRevPresences] = useState(0);   // recharge les présences après un vote par correspondance

  async function envoyerPv() {
    setBusyPv(true);
    setEnvoiPv(null);
    try {
      setEnvoiPv(await api.post<InvitationsResult>(`/ag/${ag.id}/pv/envoyer`));
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusyPv(false);
    }
  }

  return (
    <div className="space-y-4 [&>*+*]:border-t [&>*+*]:border-slate-100 [&>*+*]:pt-4">
      {/* En tête de séance : le copropriétaire comme le syndic doivent pouvoir rejoindre la réunion. */}
      {ag.type_ag !== "consultation_ecrite" && ag.lien_visio && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 p-3 text-sm">
          <span className="font-semibold text-slate-700">🎥 Réunion en ligne</span>
          <a href={ag.lien_visio} target="_blank" rel="noopener noreferrer"
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700">Rejoindre la réunion</a>
          <span className="break-all text-xs text-slate-500">{ag.lien_visio}</span>
        </div>
      )}

      <VoteEnDirect agId={ag.id} seance={enSeance(ag)} onError={onError} />

      {(isSyndic || invitations.length > 0) && (
        <div>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-semibold text-slate-700">📄 Procès-verbal</p>
            <div className="flex items-center gap-2">
              <LienPv agId={ag.id} visible />
              {isSyndic && (
                <Button variant="secondary" className="px-2.5 py-1.5 text-xs" disabled={busyPv || ag.date == null}
                  title={ag.date == null ? "Validez d'abord un début du sondage" : undefined} onClick={envoyerPv}>
                  {busyPv ? "Envoi…" : "✉️ Envoyer le PV (information)"}
                </Button>
              )}
            </div>
          </div>
          {envoiPv && (
            <p className="mb-2 rounded-lg bg-indigo-50 px-3 py-2 text-xs text-indigo-800">
              {envoiPv.envoyes} email(s) envoyé(s)
              {envoiPv.sans_email > 0 && ` · ${envoiPv.sans_email} propriétaire(s) sans adresse email`}
              {envoiPv.erreurs.length > 0 && (
                <span className="block text-red-700">Échecs : {envoiPv.erreurs.join(" · ")}</span>
              )}
            </p>
          )}
        </div>
      )}

      {ag.type_ag !== "consultation_ecrite" && <MaReponseAg agId={ag.id} visio={!!ag.lien_visio} onError={onError} />}
      {isSyndic && ag.type_ag !== "consultation_ecrite" &&
        <PresencesSyndic key={revPresences} agId={ag.id} visio={!!ag.lien_visio} onError={onError} />}
      {/* Sans date, correspondance et notifications du PV n'ont pas d'objet : le serveur les refuse (422). */}
      {isSyndic && ag.type_ag !== "consultation_ecrite" && ag.date != null && (
        <CorrespondanceSyndic agId={ag.id} resolutions={ag.resolutions}
          onChanged={() => { setRevPresences((x) => x + 1); onAgChanged(); }} onError={onError} />
      )}

      {isSyndic && ag.date != null && ag.resolutions.length > 0 && <NotificationsPVPanel agId={ag.id} onError={onError} />}
    </div>
  );
}
