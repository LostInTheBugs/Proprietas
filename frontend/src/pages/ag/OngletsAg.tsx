import { Link } from "react-router-dom";

export interface OngletAg {
  cle: string;
  libelle: string;
  to: string;
}

/**
 * Barre d'onglets de la page AG (À venir / Historique) et de la carte d'une AG
 * (Date / Ordre du jour / Convocation / Séance).
 *
 * Des `<Link>` et non un `navigate()` programmatique : le bouton Retour doit revenir à l'onglet
 * précédent. Sur mobile la barre défile horizontalement (classe `onglets-defilants`, qui masque
 * la barre de défilement) plutôt que d'élargir la page.
 */
export function OngletsAg({ onglets, actif, label }: { onglets: OngletAg[]; actif: string; label: string }) {
  if (onglets.length === 0) return null;
  return (
    <div role="tablist" aria-label={label} className="onglets-defilants flex flex-nowrap gap-x-1 border-b border-slate-200">
      {onglets.map((o) => (
        <Link
          key={o.cle}
          to={o.to}
          role="tab"
          aria-selected={actif === o.cle}
          className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${actif === o.cle
            ? "border-indigo-600 text-indigo-700"
            : "border-transparent text-slate-500 hover:text-slate-800"}`}
        >
          {o.libelle}
        </Link>
      ))}
    </div>
  );
}
