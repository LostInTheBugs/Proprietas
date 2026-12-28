/**
 * Bandeau d'erreur global (tâche 163, lot G) : plus aucun échec de chargement silencieux.
 *
 * Avant : 72 `.catch` vides laissaient un écran vide ou périmé sans rien dire (un GET /api/copro
 * en 500 donnait une page Réglages blanche, tâche 156). Chaque appel passe désormais par
 * `signalerErreur("Impossible de charger …")` ; le message s'affiche dans `<BandeauErreurs />`,
 * monté par `Layout` au-dessus du contenu de la page, et disparaît au bout de 8 s ou au clic.
 */
import { useEffect, useState } from "react";

let message: string | null = null;
let minuteur: ReturnType<typeof setTimeout> | null = null;
const ecoutes = new Set<(m: string | null) => void>();

function diffuser(m: string | null) {
  message = m;
  ecoutes.forEach((e) => e(m));
}

/** Affiche un bandeau d'erreur (8 s) ; un nouveau message remplace le précédent. */
export function signalerErreur(texte: string) {
  if (minuteur) clearTimeout(minuteur);
  diffuser(texte);
  minuteur = setTimeout(() => diffuser(null), 8000);
}

/** Ferme le bandeau (bouton « Fermer »). */
export function fermerErreur() {
  if (minuteur) clearTimeout(minuteur);
  diffuser(null);
}

export function BandeauErreurs() {
  const [texte, setTexte] = useState<string | null>(message);
  useEffect(() => {
    ecoutes.add(setTexte);
    setTexte(message);
    return () => { ecoutes.delete(setTexte); };
  }, []);
  if (!texte) return null;
  return (
    <div role="alert"
         className="mx-4 mt-3 flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 md:mx-6">
      <span className="flex-1">{texte}</span>
      <button type="button" onClick={fermerErreur}
              aria-label="Fermer le message d'erreur"
              className="shrink-0 rounded px-2 text-xs font-semibold text-red-700 hover:bg-red-100">
        Fermer
      </button>
    </div>
  );
}
