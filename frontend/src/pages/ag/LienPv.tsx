import { useEffect, useState } from "react";
import { api } from "../../api";
import type { Invitation } from "../../types";

const CLASSE = "rounded-lg bg-slate-100 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-200";

/** Lien « 📄 PV (PDF) », rendu à l'identique dans la séance et dans l'historique. */
export function LienPv({ agId, visible }: { agId: number; visible: boolean }) {
  if (!visible) return null;
  return (
    <a href={`/api/ag/${agId}/pv`} className={CLASSE} title="Télécharger le procès-verbal en PDF">
      📄 PV (PDF)
    </a>
  );
}

/**
 * Même lien hors de la carte d'AG (historique) : il garde la condition de visibilité d'avant la
 * refonte, « le syndic toujours, un copropriétaire seulement si la liste des invitations lui est
 * visible » — d'où cette lecture de la liste, qui est publique à tout membre connecté.
 */
export function LienPvAuto({ agId, isSyndic }: { agId: number; isSyndic: boolean }) {
  const [visible, setVisible] = useState(isSyndic);
  useEffect(() => {
    if (isSyndic) { setVisible(true); return; }
    let vivant = true;
    api.get<Invitation[]>(`/ag/${agId}/invitations`)
      .then((i) => { if (vivant) setVisible(i.length > 0); })
      .catch(() => { if (vivant) setVisible(false); });
    return () => { vivant = false; };
  }, [agId, isSyndic]);
  return <LienPv agId={agId} visible={visible} />;
}
