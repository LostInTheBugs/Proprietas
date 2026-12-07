import { Link } from "react-router";
import type { ExerciceARegulariser } from "../types";
import { fmtEUR } from "../types";

/** Sommes pas encore appelées aux lots (demandes de Fred, 07/12/2026) : charges non régularisées, travaux sans appel,
 *  cotisations au fonds de travaux. Sans elles, la « Situation par lot » peut montrer tout le monde en crédit. */

function aFaire(e: ExerciceARegulariser): string[] {
  const out: string[] = [];
  const charges = e.ecart - e.travaux;           // charges courantes non appelées (ou trop appelées si < 0)
  if (!e.regularise && Math.abs(charges) >= 0.01) {
    if (!e.cloture) out.push(e.provisions === 0 ? "exercice en cours, aucun appel de provisions" : "exercice en cours");
    else out.push(e.approuve ? "comptes approuvés : à régulariser" : "date d'approbation des comptes à saisir, puis régulariser");
  }
  if (e.travaux >= 0.01 && Math.abs(e.ecart) >= 0.01) out.push(`travaux ${fmtEUR(e.travaux)} sans appel de travaux`);
  if (e.fonds_travaux_manquant >= 0.01) {
    out.push(`fonds de travaux : ${fmtEUR(e.fonds_travaux_du)} dus, ${fmtEUR(e.fonds_travaux_appele)} appelés`);
  }
  return out;
}

export function SoldesARegulariser({ exercices, syndic }: { exercices: ExerciceARegulariser[]; syndic: boolean }) {
  if (exercices.length === 0) return null;
  return (
    <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
      <p className="font-medium">
        Soldes incomplets : des sommes de {exercices.map((e) => e.annee).join(", ")} ne sont pas encore appelées aux lots.
      </p>
      <ul className="mt-1 space-y-0.5">
        {exercices.map((e) => (
          <li key={e.exercice_id}>
            <b>{e.annee}</b> : charges {fmtEUR(e.charges_reelles)}
            {e.travaux >= 0.01 && <> + travaux {fmtEUR(e.travaux)}</>}, appelé {fmtEUR(e.provisions)} — {aFaire(e).join(" ; ")}
          </li>
        ))}
      </ul>
      <p className="mt-1">
        La colonne « Estimé (cumul) » ajoute à chaque solde sa part de ces sommes. C'est une estimation : elles ne
        deviennent dues qu'une fois appelées — régularisation après l'approbation des comptes en assemblée (décret de
        1967, art. 6-2), appel de travaux, cotisation au fonds de travaux (sans budget voté, estimée à son taux des
        charges réelles).
        {syndic && <> Saisir l'approbation, régulariser, faire les appels : <Link to="/comptes" className="font-medium underline">Comptes</Link>.</>}
      </p>
    </div>
  );
}
