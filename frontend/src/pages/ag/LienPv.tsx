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
 * Lien du PV dans l'historique : toute assemblée terminée est ouverte à tous les copropriétaires
 * de la copropriété (décision de Fred), sans condition d'invitation ; le backend contrôle
 * l'appartenance de l'AG à la copropriété active (404 sinon).
 */
export function LienPvHistorique({ agId }: { agId: number }) {
  return <LienPv agId={agId} visible />;
}
