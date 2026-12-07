import { Link } from "react-router";
import type { ExerciceARegulariser } from "../types";
import { fmtEUR } from "../types";

/** Exercices dont les charges ne sont pas encore portées aux comptes des lots (demande de Fred, 07/12/2026) :
 *  sans régularisation, la « Situation par lot » ne compte que les appels émis et peut montrer tout le monde en crédit. */

function aFaire(e: ExerciceARegulariser): string {
  if (!e.cloture) return e.provisions === 0 ? "exercice en cours, aucun appel de provisions" : "exercice en cours";
  return e.approuve ? "comptes approuvés : à régulariser" : "date d'approbation des comptes à saisir, puis régulariser";
}

export function SoldesARegulariser({ exercices, syndic }: { exercices: ExerciceARegulariser[]; syndic: boolean }) {
  if (exercices.length === 0) return null;
  return (
    <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
      <p className="font-medium">
        Soldes incomplets : les charges de {exercices.map((e) => e.annee).join(", ")} ne sont pas encore réparties entre
        les lots.
      </p>
      <ul className="mt-1 space-y-0.5">
        {exercices.map((e) => (
          <li key={e.exercice_id}>
            <b>{e.annee}</b> : charges {fmtEUR(e.charges_reelles)}, provisions appelées {fmtEUR(e.provisions)} — {aFaire(e)}
          </li>
        ))}
      </ul>
      <p className="mt-1">
        La colonne « Estimé » ajoute à chaque solde sa part de ces écarts. C'est une estimation : la somme ne devient due
        qu'à la régularisation, après l'approbation des comptes en assemblée (décret de 1967, art. 6-2).
        {syndic && <> Saisir l'approbation et régulariser : <Link to="/comptes" className="font-medium underline">Comptes</Link>.</>}
      </p>
    </div>
  );
}
