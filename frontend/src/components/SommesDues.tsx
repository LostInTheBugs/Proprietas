import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api";
import type { PlanReglementTableauBord } from "../types";
import { fmtDate, fmtEUR } from "../types";
import { Card, Empty } from "./ui";

/** Tuile « Sommes dues » du tableau de bord (remplace l'ancienne tuile « Impayés »).
 *
 * Syndic : total restant dû sur les plans actifs, copropriétaires en retard, prochaine échéance.
 * Copropriétaire : SA ligne uniquement (le serveur ne renvoie que ses lignes).
 */
export function SommesDuesTuile() {
  const [donnees, setDonnees] = useState<PlanReglementTableauBord | null>(null);
  const [erreur, setErreur] = useState("");

  useEffect(() => {
    api.get<PlanReglementTableauBord>("/plans-reglement/tableau-bord")
      .then(setDonnees)
      .catch((e) => setErreur(e instanceof Error ? e.message : "Erreur"));
  }, []);

  const lien = (
    <Link to="/sommes-dues" className="text-xs font-medium text-indigo-600 hover:underline">
      Suivi des sommes dues
    </Link>
  );

  if (erreur) {
    return (
      <Card title="Sommes dues" action={lien}>
        <p className="text-sm text-red-600">{erreur}</p>
      </Card>
    );
  }
  if (!donnees) {
    return (
      <Card title="Sommes dues" action={lien}>
        <p className="text-sm text-slate-500">Chargement…</p>
      </Card>
    );
  }

  if (donnees.role === "syndic") {
    return (
      <Card title="Sommes dues" action={lien}>
        <div data-tuile="sommes-dues" data-role="syndic" className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-slate-200 px-3 py-2">
              <p className="text-xs text-slate-500">Total restant dû (plans actifs)</p>
              <p className="font-semibold tabular-nums text-slate-800" data-montant="total-restant-du">
                {fmtEUR(donnees.total_restant_du ?? 0)}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 px-3 py-2">
              <p className="text-xs text-slate-500">Copropriétaires en retard</p>
              <p className="font-semibold tabular-nums text-slate-800" data-montant="nb-en-retard">
                {donnees.nb_en_retard ?? 0}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 px-3 py-2">
              <p className="text-xs text-slate-500">Prochaine échéance</p>
              <p className="font-semibold text-slate-800" data-montant="prochaine-echeance">
                {donnees.prochaine_echeance ? fmtDate(donnees.prochaine_echeance) : "—"}
              </p>
            </div>
          </div>
          {(donnees.nb_plans_actifs ?? 0) === 0 ? (
            <Empty text="Aucun plan de règlement actif. Créez-en un depuis une résolution d'AG ou depuis « Suivi des sommes dues »." />
          ) : (
            <p className="text-xs text-slate-500">
              {donnees.nb_plans_actifs} plan(s) actif(s) — sommes constatées en AG, à régler à l'échéance.
            </p>
          )}
        </div>
      </Card>
    );
  }

  const lignes = donnees.mes_lignes ?? [];
  return (
    <Card title="Sommes dues" action={lien}>
      <div data-tuile="sommes-dues" data-role="coproprietaire" className="space-y-2">
        {lignes.length === 0 ? (
          <Empty text="Aucune somme due au titre d'un plan de règlement." />
        ) : (
          lignes.map((l) => (
            <div key={`${l.plan_id}-${l.ligne_id}`} data-ligne={l.ligne_id} data-montant={l.reste}
                 className="rounded-lg bg-slate-50 px-3 py-2.5">
              <p className="text-xs font-medium text-slate-500">{l.plan_libelle}</p>
              {l.montant_du < 0 ? (
                l.statut === "credit_impute" ? (
                  <p className="text-sm font-medium text-emerald-700">
                    Crédit de <b className="tabular-nums">{fmtEUR(-l.montant_du)}</b> imputé sur les provisions.
                  </p>
                ) : (
                  <p className="text-sm font-medium text-slate-800">
                    Crédit de <b className="tabular-nums">{fmtEUR(-l.montant_du)}</b> à imputer / à rembourser
                  </p>
                )
              ) : l.reste <= 0.005 ? (
                <p className="text-sm font-medium text-emerald-700">
                  À jour : {fmtEUR(l.montant_du)} dus, {fmtEUR(l.verse)} versés, reste 0,00 €.
                </p>
              ) : (
                <p className="text-sm font-medium text-slate-800">
                  Vous devez <b className="tabular-nums">{fmtEUR(l.montant_du)}</b>, déjà versé{" "}
                  <b className="tabular-nums">{fmtEUR(l.verse)}</b>, reste{" "}
                  <b className="tabular-nums text-red-600">{fmtEUR(l.reste)}</b>
                  {l.echeance ? ` avant le ${fmtDate(l.echeance)}` : ""}.
                </p>
              )}
              <p className="text-xs text-slate-500">
                {l.statut_label}
                {l.date_constat ? ` · constat du ${fmtDate(l.date_constat)}` : ""}
                {!l.appele && l.montant_du > 0 ? " · non encore appelé : versements estimés" : ""}
              </p>
            </div>
          ))
        )}
      </div>
    </Card>
  );
}
