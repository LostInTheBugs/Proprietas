/**
 * Texte détaillé d'une résolution : sous-ensemble HTML limité (p, br, strong, em, u, ul, ol, li, h3),
 * nettoyé par le backend (services/texte_riche.py). Ici on ne fait que l'afficher.
 *
 * L'éditeur visuel (Tiptap) vit dans `EditeurTexteRiche.tsx`, chargé à la demande : l'affichage
 * n'embarque pas le poids de l'éditeur (tâche 163, lot G — découpe du bundle par route).
 */
export function TexteRiche({ html, className = "" }: { html: string; className?: string }) {
  if (!html) return null;
  return <div className={`texte-riche ${className}`} dangerouslySetInnerHTML={{ __html: html }} />;
}
