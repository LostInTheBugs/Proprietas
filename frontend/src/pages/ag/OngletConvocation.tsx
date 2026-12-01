import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import { Badge, Button } from "../../components/ui";
import { fmtDateTime } from "../../types";
import type { AG, Invitation, InvitationsResult } from "../../types";

/**
 * Onglet Convocation : la carte visio complète (création de salle Jitsi comprise) et l'e-mail
 * d'information avec sa liste d'invitations.
 *
 * La liste des invitations garde exactement sa condition d'avant la refonte : le syndic la voit
 * toujours, un copropriétaire seulement quand elle existe pour lui (`invitations.length > 0`) — ce
 * qui est aussi la condition d'affichage de cet onglet pour un copropriétaire.
 */
export default function OngletConvocation({ ag, invitations, isSyndic, onAgChanged, onInvitationsChanged, onError }: {
  ag: AG; invitations: Invitation[]; isSyndic: boolean;
  onAgChanged: () => void; onInvitationsChanged: () => void; onError: (e: string) => void;
}) {
  const [envoiInfo, setEnvoiInfo] = useState<InvitationsResult | null>(null);
  const [busy, setBusy] = useState(false);

  const envoyerInvitations = useCallback(async () => {
    setBusy(true);
    setEnvoiInfo(null);
    try {
      const res = await api.post<InvitationsResult>(`/ag/${ag.id}/invitations`);
      setEnvoiInfo(res);
      onInvitationsChanged();
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }, [ag.id, onInvitationsChanged, onError]);

  return (
    <div className="space-y-4">
      {ag.type_ag !== "consultation_ecrite" && (
        <VisioSyndic ag={ag} isSyndic={isSyndic} onAgChanged={onAgChanged} onError={onError} />
      )}

      <div>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm font-semibold text-slate-700">✉️ Information par e-mail</p>
          {isSyndic && (
            <Button variant="secondary" className="px-2.5 py-1.5 text-xs" disabled={busy || ag.date == null}
              title={ag.date == null ? "Validez d'abord un début du sondage" : undefined} onClick={envoyerInvitations}>
              {busy ? "Envoi…" : invitations.length > 0 ? "Renvoyer l'information" : "Informer par e-mail"}
            </Button>
          )}
        </div>
        {ag.date == null && (
          <p className="mb-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
            La date n'est pas fixée : validez d'abord un début du sondage — l'information et le PV supposent une date.
          </p>
        )}
        <p className="mb-2 text-xs text-slate-500">
          Ces e-mails sont une <b>information</b>. La convocation régulière (au moins 21 jours avant
          l'assemblée) et la notification du procès-verbal aux opposants et défaillants se font par
          lettre recommandée électronique (par défaut), par lettre recommandée avec avis de réception
          pour les copropriétaires qui ont demandé la voie postale ou, pour la convocation, par remise
          contre récépissé (loi n° 65-557, art. 42-1 ; décret n° 67-223, art. 9 et 64 et suivants).
        </p>
        {envoiInfo && (
          <p className="mb-2 rounded-lg bg-indigo-50 px-3 py-2 text-xs text-indigo-800">
            {envoiInfo.envoyes} email(s) envoyé(s)
            {envoiInfo.sans_email > 0 && ` · ${envoiInfo.sans_email} propriétaire(s) sans adresse email`}
            {envoiInfo.erreurs.length > 0 && (
              <span className="block text-red-700">Échecs : {envoiInfo.erreurs.join(" · ")}</span>
            )}
          </p>
        )}
        {invitations.length > 0 && (() => {
          const envois = invitations.filter((i) => i.statut === "envoye");
          const confirmes = envois.filter((i) => i.confirme_le);
          return envois.length > 0 && (
            <p className="text-xs text-slate-600">
              Réception confirmée par <strong>{confirmes.length}</strong> destinataire(s) sur {envois.length}
              <span className="text-slate-400"> (lien « J'ai bien reçu ce message » de l'e-mail ; ce n'est pas un accusé de réception de recommandé)</span>
            </p>
          );
        })()}
        {invitations.length > 0 && (
          <ul className="space-y-1 text-xs text-slate-500">
            {invitations.slice(0, 10).map((i) => (
              <li key={i.id} className="flex items-center gap-2">
                <span className="font-medium text-slate-700">{i.personne_nom}</span>
                <span className="text-slate-400">({i.personne_email})</span>
                <span className="ml-auto">{fmtDateTime(i.date_envoi)}</span>
                {i.statut === "envoye" ? <Badge color="green">envoyé</Badge> : <Badge color="red">erreur</Badge>}
                {i.statut === "envoye" && (i.confirme_le
                  ? <span title={`Réception confirmée le ${fmtDateTime(i.confirme_le)}`}><Badge color="indigo">reçu ✓</Badge></span>
                  : <Badge color="slate">non confirmé</Badge>)}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

/** Réunion en ligne : lien de visioconférence (Teams, Zoom, Jitsi…) ; le syndic peut créer une salle Jitsi. */
function VisioSyndic({ ag, isSyndic, onAgChanged, onError }: {
  ag: AG; isSyndic: boolean; onAgChanged: () => void; onError: (e: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  if (!ag.lien_visio && !isSyndic) return null;
  async function creer() {
    if (ag.lien_visio && !confirm("Remplacer le lien actuel par une nouvelle salle Jitsi ? L'ancien lien, déjà envoyé, ne servira plus.")) return;
    setBusy(true);
    try { await api.post(`/ag/${ag.id}/lien-jitsi`); onAgChanged(); }
    catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
    finally { setBusy(false); }
  }
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 p-3 text-sm">
      <span className="font-semibold text-slate-700">🎥 Réunion en ligne</span>
      {ag.lien_visio ? (
        <>
          <a href={ag.lien_visio} target="_blank" rel="noopener noreferrer"
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700">Rejoindre la réunion</a>
          <span className="break-all text-xs text-slate-500">{ag.lien_visio}</span>
        </>
      ) : (
        <span className="text-xs text-slate-500">Pas de visioconférence pour cette assemblée.</span>
      )}
      {isSyndic && (
        <Button variant="secondary" onClick={creer} disabled={busy}>{ag.lien_visio ? "Nouvelle salle Jitsi" : "Créer une salle Jitsi"}</Button>
      )}
      {isSyndic && (
        <p className="w-full text-xs text-slate-500">
          Le lien figure dans l'e-mail d'information ; un copropriétaire en visioconférence est compté présent (loi du
          10 juillet 1965, art. 17-1 A). L'assemblée doit avoir décidé des moyens de visioconférence (décret du 17 mars
          1967, art. 13-1 : résolution type « Participation aux assemblées par visioconférence »). Autre outil (Teams,
          Zoom…) : collez son lien dans « Modifier l'assemblée ».
        </p>
      )}
    </div>
  );
}
