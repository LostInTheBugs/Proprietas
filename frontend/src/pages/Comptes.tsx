import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { api, uploadDocument } from "../api";
import { useUser } from "../auth";
import type { Exercice, BudgetLine, Appel, AppelLettrage, Mouvement, Recap, Lot, Regularisation, Repartition,
  Contrat, Document as DocumentFichier, User, Copro, EcheancierApercu, EcheancierDestinataire, EcheancierEnvoi,
  EcheancierResultat, SituationGenerale } from "../types";
import { fmtEUR, fmtDate } from "../types";
import { Button, Card, Input, Modal, Select, Badge, Empty } from "../components/ui";
import { TableMouvements } from "../components/TableMouvements";
import { AvancesCard } from "../components/Avances";
import { OptionsCles, useCles, type Cle } from "../components/Cles";
import { grouperParts, sommeCentimes } from "../ensembleAppel";
import { nouvelleCle, useEnvoi } from "../useEnvoi";
import { signalerErreur } from "../erreurs";

export default function Comptes() {
  const { user } = useUser();
  const isSyndic = user?.role === "syndic";
  const [exercices, setExercices] = useState<Exercice[]>([]);
  const [exId, setExId] = useState<number | null>(null);
  const [budget, setBudget] = useState<BudgetLine[]>([]);
  const [appels, setAppels] = useState<Appel[]>([]);
  const [mouvements, setMouvements] = useState<Mouvement[]>([]);
  const [lots, setLots] = useState<Lot[]>([]);
  const [contrats, setContrats] = useState<Contrat[]>([]);
  const [documents, setDocuments] = useState<DocumentFichier[]>([]);
  const [recap, setRecap] = useState<Recap | null>(null);
  const [comptes, setComptes] = useState<User[]>([]);     // « Payée par » (avances)
  const [cles] = useCles();                                // clés de répartition (charges spéciales)
  const nomCle = (id?: number | null) => cles.find((c) => c.id === id)?.nom;
  const [modal, setModal] = useState<null | "exercice" | "budget" | "appel" | "mouvement" | "paiement" | "echeanciers">(null);
  const [anneeNouvelExercice, setAnneeNouvelExercice] = useState<number | undefined>(undefined);
  const [copro, setCopro] = useState<Copro | null>(null);
  const [situation, setSituation] = useState<SituationGenerale | null>(null);
  const [mouvementEdite, setMouvementEdite] = useState<Mouvement | null>(null);
  const [budgetEdite, setBudgetEdite] = useState<BudgetLine | null>(null);
  const [appelEdite, setAppelEdite] = useState<Appel | null>(null);
  const [regenerer, setRegenerer] = useState(false);
  const [reclassement, setReclassement] = useState<Reclassement | null>(null);
  const [error, setError] = useState("");
  const [params] = useSearchParams();

  useEffect(() => {
    api.get<Exercice[]>("/exercices").then((list) => {
      setExercices(list);
      if (list.length > 0) {
        const demande = Number(params.get("exercice"));
        const choisi = list.find((e) => e.id === demande) ?? list.find((e) => !e.cloture) ?? list[0];
        setExId(choisi.id);
      }
      const nouveau = params.get("nouvel-exercice");
      if (isSyndic && nouveau && /^\d{4}$/.test(nouveau)) {
        setAnneeNouvelExercice(Number(nouveau));
        setModal("exercice");
      }
    }).catch(() => signalerErreur("Impossible de charger les exercices"));
  }, [params, isSyndic]);

  useEffect(() => {
    api.get<Copro>("/copro").then(setCopro).catch(() => signalerErreur("Impossible de charger les réglages de la copropriété"));
  }, []);

  useEffect(() => {
    if (!exId || copro?.transparence_comptes !== "partage") {
      setSituation(null);
      return;
    }
    api.get<SituationGenerale>(`/situation-generale?exercice_id=${exId}`)
      .then(setSituation).catch(() => setSituation(null));
  }, [exId, copro?.transparence_comptes]);

  useEffect(() => {
    if (!exId) return;
    api.get<BudgetLine[]>(`/exercices/${exId}/budget`).then(setBudget).catch(() => signalerErreur("Impossible de charger le budget"));
    api.get<Appel[]>(`/exercices/${exId}/appels`).then(setAppels).catch(() => signalerErreur("Impossible de charger les appels de fonds"));
    api.get<Mouvement[]>(`/exercices/${exId}/mouvements`).then(setMouvements).catch(() => signalerErreur("Impossible de charger les mouvements"));
    api.get<Lot[]>("/lots").then(setLots).catch(() => signalerErreur("Impossible de charger les lots"));
    api.get<Contrat[]>("/contrats").then(setContrats).catch(() => signalerErreur("Impossible de charger les contrats"));
    api.get<DocumentFichier[]>("/documents").then(setDocuments).catch(() => signalerErreur("Impossible de charger les documents"));
    api.get<Recap>("/recap").then(setRecap).catch(() => signalerErreur("Impossible de charger le récapitulatif"));
    if (isSyndic) api.get<User[]>("/auth/users").then(setComptes).catch(() => signalerErreur("Impossible de charger les comptes utilisateurs"));
  }, [exId]);

  const totalBudget = budget.reduce((s, b) => s + b.montant, 0);
  const exSelectionne = exercices.find((e) => e.id === exId);
  const regenBloquee = appels.some((a) => a.paye || (a.nb_mouvements ?? 0) > 0)
    || !!exSelectionne?.cloture || !!exSelectionne?.comptes_approuves_le;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-800">Comptes</h1>
          <p className="text-sm text-slate-500">
            {recap?.regime_petite_copro
              ? "Comptabilité simplifiée (régime petite copropriété, art. 41-8)"
              : "Comptabilité (régime général de la loi du 10 juillet 1965)"}
          </p>
          {recap && (
            <p className="text-xs text-slate-400">
              Art. 41-8 : {recap.nb_lots_principaux} lot(s) de logements, bureaux ou commerces (seuil : 5 au plus) ·
              budget moyen sur 3 exercices consécutifs :{" "}
              {recap.budget_moyen_3_exercices === null
                ? "non disponible"
                : fmtEUR(recap.budget_moyen_3_exercices)}{" "}
              (seuil : moins de 15 000 €)
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {exercices.length > 0 && (
            <Select value={exId ?? ""} onChange={(e) => setExId(Number(e.target.value))} className="w-40">
              {exercices.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.annee} {e.cloture ? "(clôturé)" : ""}
                </option>
              ))}
            </Select>
          )}
          {exId && (
            <div className="flex flex-wrap items-center gap-2">
              <a
                href={`/api/export/quittances/${exId}`}
                className="rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200"
                title={isSyndic ? "Télécharger les quittances de tous les lots en PDF" : "Télécharger mes quittances en PDF"}
              >
                🧾 Quittances (PDF)
              </a>
              {isSyndic && (
                <>
                  <a
                    href={`/api/export/compte-gestion/${exId}`}
                    className="rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200"
                    title="Télécharger le compte de gestion de l'exercice en PDF"
                  >
                    📊 Compte de gestion (PDF)
                  </a>
                  <a
                    href={`/api/export/rapport-annuel/${exId}`}
                    className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700"
                    title="Rapport annuel complet : garde + compte de gestion + statistiques + plan de travaux (PDF)"
                  >
                    📑 Rapport annuel (PDF)
                  </a>
                </>
              )}
              <a
                href={`/api/export/annexes-comptables/${exId}`}
                className="rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200"
                title="Annexes 1 à 5 des comptes du syndicat (décret du 14 mars 2005) pour l'approbation des comptes"
              >
                📑 Annexes comptables (PDF)
              </a>
              {lots.length > 0 && (
                <a
                  href={`/api/echeanciers/mon-pdf?exercice_id=${exId}`}
                  className="rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200"
                  title="Votre échéancier des appels de fonds de l'exercice en PDF (vos lots seulement)"
                >
                  📅 Mon échéancier (PDF)
                </a>
              )}
              {isSyndic && (
                <a
                  href={`/api/export/compte-gestion?exercice_id=${exId}`}
                  className="rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200"
                  title="Grand livre comptable de l'exercice au format CSV (Excel)"
                >
                  📥 CSV
                </a>
              )}
            </div>
          )}
          {isSyndic && (
            <>
              <Button variant="secondary" onClick={() => setModal("echeanciers")} disabled={!exId}>
                ✉️ Envoyer les échéanciers
              </Button>
              <Button onClick={() => setModal("exercice")}>+ Exercice</Button>
              <Button onClick={() => setModal("budget")} disabled={!exId}>+ Ligne budget</Button>
              <Button onClick={() => setModal("appel")} disabled={!exId}>+ Appel de fonds</Button>
              <Button variant="secondary" onClick={() => setModal("mouvement")} disabled={!exId}>
                + Mouvement
              </Button>
              <Button variant="secondary" onClick={() => setModal("paiement")} disabled={lots.length === 0}>
                + Paiement copropriétaire
              </Button>
            </>
          )}
        </div>
      </div>

      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      {exId && (() => {
        const ex = exercices.find((e) => e.id === exId);
        return ex ? (
          <>
            <ExerciceStatut key={ex.id} ex={ex} isSyndic={isSyndic} onError={setError}
              onSaved={(maj) => setExercices((l) => l.map((e) => (e.id === maj.id ? maj : e)))} />
            {isSyndic && ex.comptes_approuves_le && (
              <RegularisationPanel key={`reg-${ex.id}-${ex.comptes_approuves_le}`} exId={ex.id} onError={setError}
                onCreated={() => api.get<Appel[]>(`/exercices/${ex.id}/appels`).then(setAppels).catch(() => signalerErreur("Impossible de charger les appels de fonds"))} />
            )}
          </>
        ) : null;
      })()}

      {!exId ? (
        <Empty text="Aucun exercice. Créez l'exercice de l'année en cours pour commencer." />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Budget prévisionnel</p>
              <p className="mt-1.5 text-2xl font-bold tabular-nums text-slate-800">{fmtEUR(totalBudget)}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Encaissé</p>
              <p className="mt-1.5 text-2xl font-bold tabular-nums text-emerald-600">{fmtEUR(recap?.encaisse ?? 0)}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Dépensé</p>
              <p className="mt-1.5 text-2xl font-bold tabular-nums text-slate-800">{fmtEUR(recap?.depense ?? 0)}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Solde en caisse</p>
              <p className="mt-1.5 text-2xl font-bold tabular-nums text-indigo-600">{fmtEUR(recap?.solde_caisse ?? 0)}</p>
            </div>
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Budget prévisionnel">
              {budget.length === 0 ? (
                <Empty text="Aucune ligne de budget. Ajoutez les postes prévus (entretien, assurance, énergie…)." />
              ) : (
                <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 font-medium">Poste</th>
                      <th className="pb-2 text-right font-medium">Montant</th>
                      <th className="pb-2" />
                    </tr>
                  </thead>
                  <tbody>
                    {budget.map((b) => (
                      <tr key={b.id} className="border-b border-slate-50 last:border-0">
                        <td className="py-2.5 text-slate-700">{b.libelle}
                          {b.cle_id && <span className="block text-xs text-indigo-700">clé : {nomCle(b.cle_id)}</span>}</td>
                        <td className="py-2.5 text-right tabular-nums text-slate-700">{fmtEUR(b.montant)}</td>
                        <td className="py-2.5 text-right">
                          {isSyndic && (
                            <>
                              <Button variant="ghost" className="px-2 py-1 text-xs"
                                onClick={() => setBudgetEdite(b)}>
                                Modifier
                              </Button>
                              <Button
                                variant="ghost"
                                className="px-2 py-1 text-xs text-red-600 hover:bg-red-50"
                                onClick={async () => { await api.del(`/budget/${b.id}`); refresh(); }}
                              >
                                Suppr.
                              </Button>
                            </>
                          )}
                        </td>
                      </tr>
                    ))}
                    <tr>
                      <td className="py-2.5 font-semibold text-slate-800">Total</td>
                      <td className="py-2.5 text-right font-bold tabular-nums text-slate-800">{fmtEUR(totalBudget)}</td>
                      <td />
                    </tr>
                  </tbody>
                </table>
                </div>
              )}
            </Card>

            <Card title="Appels de fonds" action={isSyndic && exId ? (
              <Button variant="secondary" className="px-2 py-1 text-xs" disabled={regenBloquee}
                title={regenBloquee
                  ? "Régénération impossible : un paiement est imputé sur un appel, ou l'exercice est clôturé / approuvé"
                  : "Supprimer puis recréer les appels de provisions depuis le budget de l'exercice"}
                onClick={() => setRegenerer(true)}>
                Regénérer les appels de l'exercice
              </Button>
            ) : undefined}>
              {appels.length === 0 ? (
                <Empty text="Aucun appel de fonds. Les appels sont répartis automatiquement entre les lots au prorata des millièmes." />
              ) : (
                <div className="space-y-3">
                  {appels.map((a) => (
                    <div key={a.id} className="rounded-lg border border-slate-200 p-3">
                      <div className="flex items-start justify-between">
                        <div>
                          <p className="font-medium text-slate-800">
                            {a.libelle}
                            {a.nature === "travaux" && <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">Travaux</span>}
                            {a.nature === "arrieres" && <span className="ml-2 rounded bg-indigo-100 px-1.5 py-0.5 text-xs font-medium text-indigo-800" title="Arriérés constatés en AG">Arriérés</span>}
                          </p>
                          <p className="text-xs text-slate-500">
                            Émis le {fmtDate(a.date_emission)}
                            {a.date_echeance && <> · échéance {fmtDate(a.date_echeance)}</>}
                          </p>
                        </div>
                        <div className="text-right">
                          {a.montant_total != null ? (
                            <>
                              <p className="font-bold tabular-nums text-slate-800"
                                data-total-appel={a.id}
                                data-montant={(a.montant_total + (a.inclut_fonds_travaux ? (a.fonds_travaux_montant ?? 0) : 0)).toFixed(2)}>
                                {fmtEUR(a.montant_total + (a.inclut_fonds_travaux ? (a.fonds_travaux_montant ?? 0) : 0))}
                              </p>
                              {a.inclut_fonds_travaux && (
                                <p className="text-xs text-indigo-600">
                                  {fmtEUR(a.montant_total)} + {fmtEUR(a.fonds_travaux_montant ?? 0)} fonds de travaux = {fmtEUR(a.montant_total + (a.fonds_travaux_montant ?? 0))}
                                </p>
                              )}
                            </>
                          ) : (
                            <p className="text-sm font-semibold tabular-nums text-slate-700" title="Total de vos parts sur cet appel">
                              Ma part : {fmtEUR(a.parts.reduce((s, p) => s + p.montant_charges + p.montant_fonds_travaux, 0))}
                            </p>
                          )}
                          {isSyndic && (
                            <div className="mt-1 flex items-center justify-end gap-1">
                              <Button
                                variant="ghost"
                                className="px-2 py-1 text-xs"
                                disabled={!!a.paye || !!exSelectionne?.cloture || !!exSelectionne?.comptes_approuves_le}
                                title={a.paye
                                  ? "Un paiement est imputé sur cet appel"
                                  : exSelectionne?.cloture || exSelectionne?.comptes_approuves_le
                                    ? "Exercice clôturé ou comptes approuvés"
                                    : "Modifier l'appel"}
                                onClick={() => setAppelEdite(a)}
                              >
                                Modifier
                              </Button>
                              <Button
                                variant="ghost"
                                className="px-2 py-1 text-xs text-red-600 hover:bg-red-50"
                                onClick={async () => {
                                  if (!window.confirm(`Supprimer l'appel « ${a.libelle} » ?`)) return;
                                  try {
                                    await api.del(`/appels/${a.id}`);
                                    refresh();
                                  } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
                                }}
                              >
                                Suppr.
                              </Button>
                            </div>
                          )}
                        </div>
                      </div>
                      <div className="mt-2 grid grid-cols-1 gap-1 text-xs sm:grid-cols-2 lg:grid-cols-3">
                        {grouperParts(a.parts).map((g) => (
                          <div key={g.cle} className="rounded bg-slate-50 px-2 py-1.5"
                            data-tuile-appel={a.id} data-ensemble={g.cle} data-montant={g.total.toFixed(2)}>
                            <span className="font-medium text-slate-600">
                              {g.libelle}{g.proprietaire ? ` — ${g.proprietaire}` : ""}
                            </span>
                            <span className="block tabular-nums text-slate-700">{fmtEUR(g.total)}</span>
                            {g.fonds > 0 && (
                              <span className="text-indigo-600">
                                {fmtEUR(g.charges)} + {fmtEUR(g.fonds)} FT
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>

          {situation && (
            <Card title={`Situation de tous les copropriétaires — ${situation.exercice}`}>
              <p className="mb-3 text-xs leading-relaxed text-slate-500">
                Montants de l'exercice : appelé, réglé, reste à payer et arriérés. Aucune coordonnée (e-mail, téléphone,
                adresse) n'est affichée. Réglage : Réglages → Transparence des comptes (Partagé).
              </p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm" data-situation-generale>
                  <thead>
                    <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                      <th className="px-2 pb-2 font-medium">Copropriétaire</th>
                      <th className="px-2 pb-2 font-medium">Lots</th>
                      <th className="px-2 pb-2 text-right font-medium">Appelé</th>
                      <th className="px-2 pb-2 text-right font-medium">Réglé</th>
                      <th className="px-2 pb-2 text-right font-medium">Reste</th>
                      <th className="px-2 pb-2 text-right font-medium">Arriérés</th>
                      <th className="px-2 pb-2 font-medium">Statut</th>
                    </tr>
                  </thead>
                  <tbody>
                    {situation.lignes.map((l) => (
                      <tr key={l.nom + l.lots.join(",")} className="border-b border-slate-100">
                        <td className="px-2 py-1.5">{l.nom}</td>
                        <td className="px-2 py-1.5">{l.lots.join(", ")}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(l.appele)}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(l.regle)}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(l.reste)}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(l.arrieres)}</td>
                        <td className="px-2 py-1.5">
                          <Badge color={l.statut === "en_retard" ? "red" : l.statut === "a_jour" ? "green" : "amber"}>
                            {l.statut_label}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                    <tr className="font-semibold">
                      <td className="px-2 py-1.5">Total</td>
                      <td />
                      <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(situation.totaux.appele)}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(situation.totaux.regle)}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(situation.totaux.reste)}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{fmtEUR(situation.totaux.arrieres)}</td>
                      <td />
                    </tr>
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {isSyndic && exId && (
            <AvancesCard exId={exId} cle={mouvements} onChanged={refresh} onError={setError} />
          )}

          <Card
            title={`Mouvements (encaissements & dépenses) — ${recap ? fmtEUR(recap.solde_caisse) : ""}`}
            action={isSyndic ? (
              <a href={`/api/export/compte-gestion`} className="text-xs font-medium text-indigo-600 hover:text-indigo-700">
                Export compte de gestion ↓
              </a>
            ) : undefined}
          >
            {(() => {
              const annee = exercices.find((e) => e.id === exId)?.annee;
              const hors = mouvements.filter((m) => annee && Number(m.date.slice(0, 4)) !== annee);
              if (!isSyndic || hors.length === 0) return null;
              return (
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
                  <span>{hors.length} mouvement(s) daté(s) d'une autre année que l'exercice {annee}.</span>
                  <Button variant="secondary" className="px-2 py-1 text-xs" onClick={async () => {
                    try {
                      setReclassement(await api.post<Reclassement>(`/exercices/${exId}/mouvements/reclasser`, { simuler: true }));
                    } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
                  }}>Les déplacer vers l'exercice de leur année…</Button>
                </div>
              );
            })()}
            <TableMouvements mouvements={mouvements} exercices={exercices} exId={exId} lots={lots} contrats={contrats}
              documents={documents} isSyndic={isSyndic} onEdit={setMouvementEdite}
              onDelete={async (m) => { await api.del(`/mouvements/${m.id}`); refresh(); }}
              onChanged={refresh} onError={setError} />
          </Card>
        </>
      )}

      {modal === "exercice" && (
        <ExerciceModal anneeInitiale={anneeNouvelExercice} onClose={() => { setModal(null); setAnneeNouvelExercice(undefined); }} onSaved={(id) => { setModal(null); setAnneeNouvelExercice(undefined); refresh(); setExId(id); }} onError={setError} />
      )}
      {modal === "budget" && exId && (
        <BudgetModal exId={exId} cles={cles} onClose={() => setModal(null)} onSaved={() => { setModal(null); refresh(); }} onError={setError} />
      )}
      {modal === "appel" && exId && (
        <AppelModal exId={exId} lots={lots} cles={cles} onClose={() => setModal(null)} onSaved={() => { setModal(null); refresh(); }} onError={setError} />
      )}
      {modal === "mouvement" && exId && (
        <MouvementModal exId={exId} exercices={exercices} lots={lots} contrats={contrats} documents={documents}
          comptes={comptes} cles={cles} onClose={() => setModal(null)} onSaved={() => { setModal(null); refresh(); }} onError={setError} />
      )}
      {modal === "echeanciers" && exId && (
        <EcheanciersModal exId={exId} annee={exSelectionne?.annee ?? 0}
          partage={copro?.transparence_comptes === "partage"}
          onClose={() => setModal(null)} onError={setError} />
      )}
      {modal === "paiement" && (
        <PaiementModal lots={lots} onClose={() => setModal(null)}
          onSaved={() => { setModal(null); refresh(); }} onError={setError} />
      )}
      {mouvementEdite && exId && (
        <MouvementModal exId={exId} exercices={exercices} lots={lots} contrats={contrats} documents={documents}
          comptes={comptes} cles={cles} initial={mouvementEdite} onClose={() => setMouvementEdite(null)}
          onSaved={() => { setMouvementEdite(null); refresh(); }} onError={setError} />
      )}
      {reclassement && exId && (
        <Modal open title="Déplacer vers l'exercice de leur année" onClose={() => setReclassement(null)}>
          <div className="space-y-3 text-sm">
            <p className="text-slate-600">
              Ces mouvements sont datés d'une autre année que l'exercice affiché. Chacun sera rangé dans l'exercice
              de l'année de sa date (créé s'il n'existe pas encore).
            </p>
            <div className="overflow-x-auto">
            <table className="w-full">
              <tbody>
                {reclassement.mouvements.map((m) => (
                  <tr key={m.id} className="border-b border-slate-50 last:border-0">
                    <td className="py-1 text-slate-600">{fmtDate(m.date)}</td>
                    <td className="py-1">{m.libelle}</td>
                    <td className="py-1 text-right tabular-nums">{m.type === "encaissement" ? "+" : "−"}{fmtEUR(m.montant)}</td>
                    <td className="py-1 pl-2 text-right text-slate-500">→ {m.vers}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setReclassement(null)}>Annuler</Button>
              <Button onClick={async () => {
                try {
                  await api.post(`/exercices/${exId}/mouvements/reclasser`, { simuler: false });
                  setReclassement(null);
                  refresh();
                } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); setReclassement(null); }
              }}>Déplacer {reclassement.mouvements.length} mouvement(s)</Button>
            </div>
          </div>
        </Modal>
      )}
      {budgetEdite && exId && (
        <BudgetModal exId={exId} cles={cles} initial={budgetEdite} onClose={() => setBudgetEdite(null)}
          onSaved={() => { setBudgetEdite(null); refresh(); }} onError={setError} />
      )}
      {appelEdite && (
        <AppelEditModal appel={appelEdite} onClose={() => setAppelEdite(null)}
          onSaved={() => { setAppelEdite(null); refresh(); }} />
      )}
      {regenerer && exId && (
        <RegenererAppelsModal exId={exId} nbInitial={copro?.appel_nb_defaut ?? (appels.length || 4)}
          onClose={() => setRegenerer(false)}
          onSaved={() => { setRegenerer(false); refresh(); }} />
      )}
    </div>
  );

  async function refresh() {
    if (!exId) return;
    setBudget(await api.get(`/exercices/${exId}/budget`));
    setAppels(await api.get(`/exercices/${exId}/appels`));
    setMouvements(await api.get(`/exercices/${exId}/mouvements`));
    setRecap(await api.get("/recap"));
    setDocuments(await api.get("/documents"));
    setContrats(await api.get("/contrats"));
  }
}

// Clôture et approbation des comptes : deux étapes distinctes. L'art. 19-2 ne vise les restes
// dus des exercices précédents qu'« après approbation des comptes » par l'assemblée générale.
function ExerciceStatut({ ex, isSyndic, onSaved, onError }: {
  ex: Exercice; isSyndic: boolean; onSaved: (e: Exercice) => void; onError: (e: string) => void;
}) {
  const [cloture, setCloture] = useState(ex.cloture);
  const [approuve, setApprouve] = useState(ex.comptes_approuves_le ?? "");
  const [ftMontant, setFtMontant] = useState(ex.fonds_travaux_montant != null ? String(ex.fonds_travaux_montant) : "");
  async function save() {
    try {
      onError("");
      onSaved(await api.put<Exercice>(`/exercices/${ex.id}`, {
        annee: ex.annee, cloture, comptes_approuves_le: approuve || null,
        fonds_travaux_montant: ftMontant === "" ? null : Number(ftMontant),
      }));
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }
  const minimumFt = ex.budget_total * 0.05;
  const ftSousMinimum = ftMontant !== "" && Number(ftMontant) < minimumFt;
  const resume = ex.comptes_approuves_le
    ? `Comptes ${ex.annee} approuvés par l'AG le ${fmtDate(ex.comptes_approuves_le)}`
      + (ex.approbation_ag ? " (résolution votée dans Proprietas)" : " (date saisie à la main, sans vote enregistré dans Proprietas)")
    : ex.cloture ? `Exercice ${ex.annee} clôturé — comptes non encore approuvés` : `Exercice ${ex.annee} en cours`;
  return (
    <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm shadow-sm">
      <p className="flex-1 text-slate-600">{resume}</p>
      {isSyndic && (
        <>
          <label className="flex items-center gap-2 text-slate-600">
            <input type="checkbox" checked={cloture} onChange={(e) => setCloture(e.target.checked)} />
            Clôturé
          </label>
          <Input label="Comptes approuvés par l'AG le" type="date" value={approuve}
            onChange={(e) => setApprouve(e.target.value)} disabled={!cloture} />
          <Input label="Cotisation fonds de travaux votée (€/an)" type="number" step="0.01"
            placeholder="Vide : taux de la copropriété" value={ftMontant}
            onChange={(e) => setFtMontant(e.target.value)} />
          <Button variant="secondary" onClick={save}>Enregistrer</Button>
          {ftSousMinimum && (
            <p className="w-full text-xs font-medium text-amber-700">
              Avertissement : {fmtEUR(Number(ftMontant))} est inférieur au minimum légal de 5 % du budget voté
              ({fmtEUR(minimumFt)}). Le montant est enregistré tel quel — avertissement, pas blocage.
            </p>
          )}
        </>
      )}
    </div>
  );
}

/** Date du jour en ISO (heure locale), pour comparer un champ `type="date"`. */
function isoJour(): string {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 10);
}

/** Régularisation des charges : écart par lot entre provisions et charges réelles, une fois
 *  les comptes approuvés (loi art. 14-1 ; décret art. 6-2, 3° : porté au compte du
 *  copropriétaire à la date de l'approbation). */
function RegularisationPanel({ exId, onError, onCreated }: {
  exId: number; onError: (e: string) => void; onCreated: () => void;
}) {
  const [reg, setReg] = useState<Regularisation | null>(null);
  const [echeance, setEcheance] = useState(() => {
    const d = new Date(); d.setDate(d.getDate() + 30); return d.toISOString().slice(0, 10);
  });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get<Regularisation>(`/exercices/${exId}/regularisation`).then(setReg).catch(() => signalerErreur("Impossible de charger la régularisation"));
  }, [exId]);
  async function creer() {
    setBusy(true);
    try {
      setReg(await api.post<Regularisation>(`/exercices/${exId}/regularisation`, { date_echeance: echeance }));
      onCreated();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
    finally { setBusy(false); }
  }
  if (!reg) return null;
  // Rattrapage d'un exercice déjà approuvé : l'échéance réelle peut être passée, mais le serveur
  // refuse une échéance antérieure à l'approbation des comptes (services/regularisation.creer).
  const dateApprobation = reg.comptes_approuves_le ?? undefined;
  const echeancePassee = Boolean(echeance) && echeance < isoJour();
  return (
    <Card title={`Régularisation des charges ${reg.annee}`}>
      <p className="mb-2 text-xs text-slate-500">
        Charges réelles (dépenses hors fonds de travaux et hors travaux, réparties aux tantièmes ; une dépense
        rattachée à un lot reste à ce lot) comparées aux provisions appelées. Le complément est appelé, le
        trop-perçu est crédité au copropriétaire actuel (décret du 17 mars 1967, art. 6-2). Le fonds de travaux
        n'est pas régularisé. Les lots non séparables (cave, garage rattachés) sont régularisés ensemble, sur le
        lot principal.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-slate-500">
              <th className="py-1">Lot ou ensemble</th><th className="py-1 text-right">Provisions</th>
              <th className="py-1 text-right">Charges réelles</th><th className="py-1 text-right">Écart</th>
            </tr>
          </thead>
          <tbody>
            {reg.lignes.map((l) => (
              <tr key={l.lot_id} className="border-t border-slate-100">
                <td className="py-1">{l.libelle || `Lot ${l.lot_numero}`}</td>
                <td className="py-1 text-right tabular-nums">{fmtEUR(l.provisions)}</td>
                <td className="py-1 text-right tabular-nums">{fmtEUR(l.charges_reelles)}</td>
                <td className={`py-1 text-right tabular-nums ${l.ecart > 0 ? "text-red-700" : l.ecart < 0 ? "text-emerald-700" : ""}`}>
                  {l.ecart > 0 ? `+${fmtEUR(l.ecart)} à appeler` : l.ecart < 0 ? `${fmtEUR(l.ecart)} crédité` : "—"}
                </td>
              </tr>
            ))}
            <tr className="border-t border-slate-200 font-medium">
              <td className="py-1">Total</td>
              <td className="py-1 text-right tabular-nums">{fmtEUR(reg.total_provisions)}</td>
              <td className="py-1 text-right tabular-nums">{fmtEUR(reg.total_charges_reelles)}</td>
              <td className="py-1 text-right tabular-nums">{fmtEUR(reg.total_ecart)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {reg.appel_id ? (
        <p className="mt-2 text-xs text-emerald-700">Régularisation enregistrée (appel « Régularisation des charges {reg.annee} »).</p>
      ) : (
        <div className="mt-2">
          <div className="flex flex-wrap items-end gap-2">
            <Input label="Échéance du complément" type="date" min={dateApprobation} value={echeance}
                   onChange={(e) => setEcheance(e.target.value)} />
            <Button disabled={busy || !echeance} onClick={creer}>Enregistrer la régularisation</Button>
          </div>
          {echeancePassee && (
            <p className="mt-1 text-xs text-amber-700">
              Échéance passée : le complément sera immédiatement exigible et compté en retard.
            </p>
          )}
        </div>
      )}
    </Card>
  );
}

function ExerciceModal({ anneeInitiale, onClose, onSaved, onError }: { anneeInitiale?: number; onClose: () => void; onSaved: (id: number) => void; onError: (e: string) => void }) {
  const [annee, setAnnee] = useState(String(anneeInitiale ?? new Date().getFullYear()));
  async function save() {
    try {
      const ex = await api.post<Exercice>("/exercices", { annee: Number(annee) });
      onSaved(ex.id);
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }
  return (
    <Modal open title="Nouvel exercice" onClose={onClose}>
      <div className="space-y-3">
        <Input label="Année" type="number" value={annee} onChange={(e) => setAnnee(e.target.value)} />
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save}>Créer</Button>
        </div>
      </div>
    </Modal>
  );
}

/** Groupes de charges des annexes comptables (mêmes catégories que les dépenses). */
const GROUPES_CHARGES: [string, string][] = [
  ["energie", "Eau, électricité, chauffage"], ["entretien", "Nettoyage, maintenance, entretien"],
  ["assurance", "Assurances"], ["charges", "Administration, honoraires, impôts et autres charges courantes"],
  ["autre", "Autres charges (frais financiers, divers)"],
];

function BudgetModal({ exId, cles, initial, onClose, onSaved, onError }: {
  exId: number; cles: Cle[]; initial?: BudgetLine; onClose: () => void; onSaved: () => void; onError: (e: string) => void;
}) {
  const [libelle, setLibelle] = useState(initial?.libelle ?? "");
  const [montant, setMontant] = useState(initial ? String(initial.montant) : "");
  const [cleId, setCleId] = useState(initial?.cle_id != null ? String(initial.cle_id) : "");
  const [categorie, setCategorie] = useState(initial?.categorie ?? "charges");
  async function save() {
    try {
      const corps = { libelle, montant: Number(montant), type_repartition: initial?.type_repartition ?? "generale",
        cle_id: cleId === "" ? null : Number(cleId), categorie };
      if (initial) await api.put(`/budget/${initial.id}`, corps);
      else await api.post(`/exercices/${exId}/budget`, corps);
      onSaved();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }
  return (
    <Modal open title={initial ? "Modifier la ligne de budget" : "Ligne de budget"} onClose={onClose}>
      <div className="space-y-3">
        <Input label="Poste" value={libelle} onChange={(e) => setLibelle(e.target.value)} placeholder="Entretien courant" />
        <Input label="Montant (€)" type="number" step="0.01" value={montant} onChange={(e) => setMontant(e.target.value)} />
        <Select label="Catégorie de charges (annexes comptables)" value={categorie} onChange={(e) => setCategorie(e.target.value)}>
          {GROUPES_CHARGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Select>
        {cles.length > 0 && (
          <Select label="Répartition" value={cleId} onChange={(e) => setCleId(e.target.value)}>
            <OptionsCles cles={cles} />
          </Select>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save}>{initial ? "Enregistrer" : "Ajouter"}</Button>
        </div>
      </div>
    </Modal>
  );
}

function AppelModal({ exId, lots, cles, onClose, onSaved, onError }: { exId: number; lots: Lot[]; cles: Cle[]; onClose: () => void; onSaved: () => void; onError: (e: string) => void }) {
  const [cleId, setCleId] = useState("");
  const [libelle, setLibelle] = useState("");
  const [montant, setMontant] = useState("");
  const [dateEmission, setDateEmission] = useState(new Date().toISOString().slice(0, 10));
  const [dateEcheance, setDateEcheance] = useState("");
  const [ft, setFt] = useState(true);
  const [nature, setNature] = useState<"provisions" | "travaux">("provisions");
  const travaux = nature === "travaux";
  const { enCours: busy, lancer } = useEnvoi();
  async function save() {
    await lancer(async () => {
      try {
        await api.post(`/exercices/${exId}/appels`, {
          libelle, montant_total: Number(montant), date_emission: dateEmission,
          date_echeance: dateEcheance || null, inclut_fonds_travaux: ft && !travaux, cle_id: cleId === "" ? null : Number(cleId),
          nature,
        });
        onSaved();
      } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
    });
  }
  return (
    <Modal open title="Appel de fonds" onClose={onClose}>
      <div className="space-y-3">
        <Select label="Nature" value={nature} onChange={(e) => setNature(e.target.value as "provisions" | "travaux")}>
          <option value="provisions">Provisions sur le budget</option>
          <option value="travaux">Travaux (hors budget)</option>
        </Select>
        <Input label="Libellé" value={libelle} onChange={(e) => setLibelle(e.target.value)}
          placeholder={travaux ? "Travaux VMC" : "Appel 1er trimestre 2026"} />
        {/budget/i.test(libelle) && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800" data-avertissement-budget>
            Ce libellé mentionne « budget » : un appel de fonds saisi à la main ne compte pas comme budget de l'exercice.
            Les appels de provisions se génèrent depuis les lignes de budget (bouton « + Ligne budget »).
          </p>
        )}
        <Input label="Montant total (€)" type="number" step="0.01" value={montant} onChange={(e) => setMontant(e.target.value)} />
        <div className="grid grid-cols-2 gap-3">
          <Input label="Date d'émission" type="date" value={dateEmission} onChange={(e) => setDateEmission(e.target.value)} />
          <Input label="Échéance" type="date" value={dateEcheance} onChange={(e) => setDateEcheance(e.target.value)} />
        </div>
        {!travaux && (
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={ft} onChange={(e) => setFt(e.target.checked)} />
            Inclure la cotisation fonds de travaux (5 % du montant)
          </label>
        )}
        {cles.length > 0 && (
          <Select label="Répartition" value={cleId} onChange={(e) => setCleId(e.target.value)}>
            <option value="">{travaux ? "Tantièmes généraux (tous les lots)" : "Comme le budget de l'exercice (chaque part par sa clé)"}</option>
            {cles.map((c) => <option key={c.id} value={c.id}>Seulement la clé « {c.nom} »</option>)}
          </Select>
        )}
        <p className="text-xs leading-relaxed text-slate-500">
          {travaux && "Appel de travaux : il finance les dépenses de travaux, n'est pas une provision et n'entre pas dans la régularisation des charges. "}
          {cles.length === 0
            ? `Le montant sera réparti automatiquement entre les ${lots.length} lots au prorata des millièmes.`
            : cleId !== ""
              ? "Le montant est réparti entre les seuls lots de cette clé, selon ses millièmes."
              : travaux
                ? "Le montant est réparti entre tous les lots au prorata des tantièmes généraux."
                : "Le montant est partagé entre charges générales et clés comme le budget voté, puis chaque part entre les lots concernés. La cotisation au fonds de travaux suit les tantièmes généraux."}
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save} disabled={busy}>{busy ? "Enregistrement…" : "Créer l'appel"}</Button>
        </div>
      </div>
    </Modal>
  );
}

function AppelEditModal({ appel, onClose, onSaved }: {
  appel: Appel; onClose: () => void; onSaved: () => void;
}) {
  const [libelle, setLibelle] = useState(appel.libelle);
  const [dateEmission, setDateEmission] = useState(appel.date_emission);
  const [dateEcheance, setDateEcheance] = useState(appel.date_echeance ?? "");
  const [montant, setMontant] = useState(String(appel.montant_total));
  const [manuel, setManuel] = useState(false);
  const [parts, setParts] = useState(appel.parts.map((p) => ({
    lot_id: p.lot_id, lot_numero: p.lot_numero,
    montant_charges: String(p.montant_charges), montant_fonds_travaux: String(p.montant_fonds_travaux),
  })));
  const [err, setErr] = useState("");
  function majPart(i: number, champ: "montant_charges" | "montant_fonds_travaux", valeur: string) {
    setParts((l) => l.map((p, j) => (j === i ? { ...p, [champ]: valeur } : p)));
  }
  async function save() {
    setErr("");
    const corps: Record<string, unknown> = {
      libelle, date_emission: dateEmission, date_echeance: dateEcheance || null,
      montant_total: Number(montant),
    };
    if (manuel) {
      corps.parts = parts.map((p) => ({
        lot_id: p.lot_id, montant_charges: Number(p.montant_charges || 0),
        montant_fonds_travaux: Number(p.montant_fonds_travaux || 0),
      }));
    }
    try {
      await api.put(`/appels/${appel.id}`, corps);
      onSaved();
    } catch (e) { setErr(e instanceof Error ? e.message : "Erreur"); }
  }
  const totalParts = parts.reduce((s, p) => s + Number(p.montant_charges || 0), 0);
  const totalFtParts = parts.reduce((s, p) => s + Number(p.montant_fonds_travaux || 0), 0);
  return (
    <Modal open title="Modifier l'appel de fonds" onClose={onClose}>
      <div className="space-y-3">
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{err}</p>}
        <Input label="Libellé" value={libelle} onChange={(e) => setLibelle(e.target.value)} />
        <Input label="Montant total (€)" type="number" step="0.01" value={montant} onChange={(e) => setMontant(e.target.value)} />
        <div className="grid grid-cols-2 gap-3">
          <Input label="Date d'émission" type="date" value={dateEmission} onChange={(e) => setDateEmission(e.target.value)} />
          <Input label="Échéance" type="date" value={dateEcheance} onChange={(e) => setDateEcheance(e.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={manuel} onChange={(e) => setManuel(e.target.checked)} />
          Ajuster manuellement la répartition par lot
        </label>
        {!manuel ? (
          <p className="text-xs leading-relaxed text-slate-500">
            Le montant est réparti selon la même règle que la création ; la part du fonds de travaux reste
            proportionnelle, au centime près.
          </p>
        ) : (
          <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
            <p className="text-xs text-slate-500">
              La somme des parts doit rester égale au montant total ({fmtEUR(Number(montant || 0))}) et celle
              du fonds de travaux à sa part proportionnelle. Actuellement : {fmtEUR(totalParts)} + {fmtEUR(totalFtParts)} FT = {fmtEUR(totalParts + totalFtParts)}.
            </p>
            {grouperParts(appel.parts).map((g) => {
              // Saisie conservée lot par lot (la part est stockée par lot), lignes regroupées
              // sous leur ensemble avec un sous-total.
              const indices = g.parts
                .map((lp) => parts.findIndex((p) => p.lot_id === lp.lot_id))
                .filter((i) => i >= 0);
              const sousCharges = sommeCentimes(indices.map((i) => Number(parts[i].montant_charges || 0)));
              const sousFt = sommeCentimes(indices.map((i) => Number(parts[i].montant_fonds_travaux || 0)));
              return (
                <div key={g.cle} className="rounded-lg border border-slate-100 p-2">
                  <p className="mb-1 text-xs font-semibold text-slate-600">
                    {g.libelle}{g.proprietaire ? ` — ${g.proprietaire}` : ""}
                  </p>
                  {indices.map((i) => (
                    <div key={parts[i].lot_id} className="grid grid-cols-3 items-end gap-2">
                      <span className="pb-2 text-xs font-medium text-slate-600">Lot {parts[i].lot_numero}</span>
                      <Input label="Charges" type="number" step="0.01" value={parts[i].montant_charges}
                        onChange={(e) => majPart(i, "montant_charges", e.target.value)} />
                      <Input label="Fonds travaux" type="number" step="0.01" value={parts[i].montant_fonds_travaux}
                        onChange={(e) => majPart(i, "montant_fonds_travaux", e.target.value)} />
                    </div>
                  ))}
                  {indices.length > 1 && (
                    <p className="mt-1 text-right text-xs tabular-nums text-slate-500"
                      data-sous-total-ensemble={g.cle}
                      data-montant={sommeCentimes([sousCharges, sousFt]).toFixed(2)}>
                      Sous-total {g.libelle} : {fmtEUR(sousCharges)} + {fmtEUR(sousFt)} FT = {fmtEUR(sommeCentimes([sousCharges, sousFt]))}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save}>Enregistrer</Button>
        </div>
      </div>
    </Modal>
  );
}

interface ApercuRegeneration {
  appels: { libelle: string; date_emission: string; date_echeance: string | null;
    montant_total: number; inclut_fonds_travaux: boolean; fonds_travaux_montant: number }[];
  total: number;
  fonds_travaux_total: number;
}

function RegenererAppelsModal({ exId, nbInitial, onClose, onSaved }: {
  exId: number; nbInitial: number; onClose: () => void; onSaved: () => void;
}) {
  const [nb, setNb] = useState(String(Math.min(Math.max(nbInitial, 1), 12)));
  const [apercu, setApercu] = useState<ApercuRegeneration | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let annule = false;
    setErr("");
    const n = Number(nb);
    if (!Number.isInteger(n) || n < 1 || n > 12) { setApercu(null); return; }
    api.get<ApercuRegeneration>(`/exercices/${exId}/appels/regeneration/apercu?nb_appels=${n}`)
      .then((a) => { if (!annule) setApercu(a); })
      .catch((e) => { if (!annule) { setErr(e instanceof Error ? e.message : "Erreur"); setApercu(null); } });
    return () => { annule = true; };
  }, [exId, nb]);
  async function regenerer() {
    if (!window.confirm(`Remplacer les appels existants par ${nb} nouvel(aux) appel(s) ?`)) return;
    setBusy(true); setErr("");
    try {
      await api.post(`/exercices/${exId}/appels/regenerer`, { nb_appels: Number(nb) });
      onSaved();
    } catch (e) { setErr(e instanceof Error ? e.message : "Erreur"); }
    finally { setBusy(false); }
  }
  return (
    <Modal open title="Régénérer les appels de l'exercice" onClose={onClose}>
      <div className="space-y-3 text-sm">
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{err}</p>}
        <p className="text-slate-600">
          Les appels de provisions existants de l'exercice seront supprimés puis recréés depuis le budget voté
          et la cotisation fonds de travaux. Aucun paiement ne doit être imputé sur un appel.
        </p>
        <Input label="Nombre d'appels" type="number" value={nb} onChange={(e) => setNb(e.target.value)} />
        {apercu && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-100 text-left text-slate-500">
                  <th className="pb-1 font-medium">Nouvel appel</th>
                  <th className="pb-1 font-medium">Émission</th>
                  <th className="pb-1 font-medium">Échéance</th>
                  <th className="pb-1 text-right font-medium">Charges</th>
                  <th className="pb-1 text-right font-medium">Fonds de travaux</th>
                  <th className="pb-1 text-right font-medium">Total à payer</th>
                </tr>
              </thead>
              <tbody>
                {apercu.appels.map((a, i) => (
                  <tr key={i} className="border-b border-slate-50 last:border-0">
                    <td className="py-1.5 text-slate-700">{a.libelle}</td>
                    <td className="py-1.5 text-slate-500 whitespace-nowrap">{fmtDate(a.date_emission)}</td>
                    <td className="py-1.5 text-slate-500 whitespace-nowrap">{a.date_echeance ? fmtDate(a.date_echeance) : "—"}</td>
                    <td className="py-1.5 text-right tabular-nums">{fmtEUR(a.montant_total)}</td>
                    <td className="py-1.5 text-right tabular-nums text-indigo-600">{fmtEUR(a.fonds_travaux_montant)}</td>
                    <td className="py-1.5 text-right tabular-nums font-medium">{fmtEUR(a.montant_total + a.fonds_travaux_montant)}</td>
                  </tr>
                ))}
                <tr className="font-semibold text-slate-800">
                  <td className="pt-2" colSpan={3}>Total</td>
                  <td className="pt-2 text-right tabular-nums">{fmtEUR(apercu.total)}</td>
                  <td className="pt-2 text-right tabular-nums">{fmtEUR(apercu.fonds_travaux_total)}</td>
                  <td className="pt-2 text-right tabular-nums">{fmtEUR(apercu.total + apercu.fonds_travaux_total)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={regenerer} disabled={busy || !apercu}>{busy ? "Enregistrement…" : "Regénérer"}</Button>
        </div>
      </div>
    </Modal>
  );
}

function MouvementModal({ exId, exercices, lots, contrats, documents, comptes, cles, initial, onClose, onSaved, onError }: {
  exId: number; exercices: Exercice[]; lots: Lot[]; contrats: Contrat[]; documents: DocumentFichier[]; comptes: User[];
  cles: Cle[];
  initial?: Mouvement; onClose: () => void; onSaved: () => void; onError: (e: string) => void;
}) {
  const [contratId, setContratId] = useState(initial?.contrat_id != null ? String(initial.contrat_id) : "");
  const [documentId, setDocumentId] = useState(initial?.document_id != null ? String(initial.document_id) : "");
  const [fichier, setFichier] = useState<File | null>(null);
  // Factures d'abord, puis les autres documents (les plus récents en tête).
  const docsTries = [...documents].sort((a, b) =>
    Number(b.categorie === "facture") - Number(a.categorie === "facture") || b.date_ajout.localeCompare(a.date_ajout));
  const [exerciceId, setExerciceId] = useState(String(initial?.exercice_id ?? exId));
  const [date, setDate] = useState(initial?.date ?? new Date().toISOString().slice(0, 10));
  const [libelle, setLibelle] = useState(initial?.libelle ?? "");
  // Par défaut une dépense (facture) : c'est la saisie la plus courante.
  const [type, setType] = useState(initial?.type ?? "depense");
  const [categorie, setCategorie] = useState(initial?.categorie ?? "charges");
  const [montant, setMontant] = useState(initial ? String(initial.montant) : "");
  const [lotId, setLotId] = useState(initial?.lot_id != null ? String(initial.lot_id) : "");
  const [appelId, setAppelId] = useState(initial?.appel_id != null ? String(initial.appel_id) : "");
  const [appelsLettrage, setAppelsLettrage] = useState<AppelLettrage[]>([]);
  // Paiement d'une dépense : par le compte de la copropriété (""), pas encore réglée (« a_payer »), ou de sa
  // poche par une personne (son id : avance).
  const [avanceParId, setAvanceParId] = useState(
    initial?.a_payer ? "a_payer" : initial?.avance_par_id != null ? String(initial.avance_par_id) : "");
  const [echeance, setEcheance] = useState(initial?.echeance ?? "");
  const [cleId, setCleId] = useState(initial?.cle_id != null ? String(initial.cle_id) : "");
  // Part récupérable sur le locataire (décret n° 87-713) : vide = taux de la catégorie.
  const [recup, setRecup] = useState(initial?.recuperable_pct != null ? String(initial.recuperable_pct) : "");
  const aPayer = type === "depense" && avanceParId === "a_payer";
  // Remboursement ou déduction d'une avance (créés depuis « Avances à régler ») : la personne ne se change pas ici.
  const reglementAvance = !!initial?.avance_par_id && (initial.type === "encaissement" || initial.categorie === "avance");
  const avance = type === "depense" && categorie !== "avance" && avanceParId !== "" && !aPayer;
  useEffect(() => {
    if (type !== "encaissement" || lotId === "") {
      setAppelsLettrage([]);
      return;
    }
    let vivant = true;
    api.get<AppelLettrage[]>(`/paiements/appels?lot_id=${lotId}`)
      .then((list) => {
        if (!vivant) return;
        setAppelsLettrage(list);
        setAppelId((cur) => (list.some((a) => String(a.id) === cur) ? cur : ""));
      })
      .catch(() => { if (vivant) setAppelsLettrage([]); });
    return () => { vivant = false; };
  }, [type, lotId]);
  const { enCours: busy, lancer } = useEnvoi();
  const cleEnvoi = useRef(nouvelleCle());
  async function save() {
    await lancer(async () => {
      try {
        // Nouveau fichier joint : déposé dans Documents (catégorie facture), puis rattaché.
        let docId = documentId === "" ? null : Number(documentId);
        if (fichier) {
          const doc = await uploadDocument("facture", libelle || fichier.name, fichier);
          docId = doc.id;
        }
        const corps = {
          date, libelle, type, categorie, montant: Number(montant),
          lot_id: lotId === "" ? null : Number(lotId),
          appel_id: type === "encaissement" && lotId !== "" && appelId !== "" ? Number(appelId) : null,
          exercice_id: Number(exerciceId),
          contrat_id: contratId === "" ? null : Number(contratId),
          document_id: docId,
          avance_par_id: (type === "depense" && avanceParId !== "" && !aPayer) || reglementAvance ? Number(avanceParId) : null,
          a_payer: aPayer,
          cle_id: type === "depense" && lotId === "" && categorie !== "avance" && cleId !== "" ? Number(cleId) : null,
          echeance: aPayer && echeance ? echeance : null,
          recuperable_pct: type === "depense" && recup !== "" ? Number(recup) : null,
        };
        if (initial) await api.put(`/mouvements/${initial.id}`, corps);
        else await api.post(`/exercices/${exerciceId}/mouvements`, corps, { "Idempotency-Key": cleEnvoi.current });
        onSaved();
      } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
    });
  }
  return (
    <Modal open title={initial ? "Modifier le mouvement" : "Nouveau mouvement"} onClose={onClose}>
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <Input label="Date" type="date" value={date} onChange={(e) => {
            setDate(e.target.value);
            // Nouveau mouvement : l'exercice suit l'année de la date, s'il existe.
            const ex = exercices.find((x) => x.annee === Number(e.target.value.slice(0, 4)));
            if (!initial && ex) setExerciceId(String(ex.id));
          }} />
          <Select label="Exercice" value={exerciceId} onChange={(e) => setExerciceId(e.target.value)}>
            {exercices.map((ex) => <option key={ex.id} value={ex.id}>{ex.annee}</option>)}
          </Select>
        </div>
        {(() => {
          const annee = exercices.find((ex) => String(ex.id) === exerciceId)?.annee;
          return annee && date && Number(date.slice(0, 4)) !== annee ? (
            <p className="text-xs text-amber-700">
              La date est en {date.slice(0, 4)}, mais l'exercice choisi est {annee}. Vérifiez l'exercice.
            </p>
          ) : null;
        })()}
        <Input label="Libellé" value={libelle} onChange={(e) => setLibelle(e.target.value)} placeholder="Virement lot 2 / Facture EDF" />
        <div className="grid grid-cols-2 gap-3">
          <Select label="Type" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="depense">Dépense</option>
            <option value="encaissement">Encaissement</option>
          </Select>
          <Select label="Catégorie" value={categorie} onChange={(e) => setCategorie(e.target.value)}>
            <option value="charges">Charges</option>
            <option value="fonds_travaux">Fonds de travaux</option>
            <option value="travaux">Travaux</option>
            <option value="assurance">Assurance</option>
            <option value="energie">Énergie</option>
            <option value="entretien">Entretien</option>
            <option value="autre">Autre</option>
            {initial?.categorie === "avance" && <option value="avance">Remboursement d'avance</option>}
            {initial?.categorie === "avoir" && <option value="avoir">Avoir (crédit constaté en AG)</option>}
          </Select>
        </div>
        {reglementAvance ? (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
            {initial?.type === "encaissement" ? "Avance déduite des charges" : "Remboursement de l'avance"} de{" "}
            <strong>{initial?.avance_par_nom}</strong>.
          </p>
        ) : type === "depense" && (
          <>
            <Select label="Paiement" value={avanceParId} onChange={(e) => setAvanceParId(e.target.value)}>
              <option value="">Payée par le compte de la copropriété</option>
              <option value="a_payer">À payer (pas encore réglée)</option>
              {comptes.map((c) => <option key={c.id} value={c.id}>{[c.prenom, c.nom].filter(Boolean).join(" ") || c.email} (avance)</option>)}
            </Select>
            {aPayer && (
              <>
                <Input label="Échéance (facultatif)" type="date" value={echeance} onChange={(e) => setEcheance(e.target.value)} />
                <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800">
                  La facture compte dans les charges dès maintenant, mais pas dans la banque tant qu'elle n'est pas réglée.
                  Elle apparaît sur le tableau de bord (« Factures à payer ») et les syndics reçoivent un e-mail 7 jours
                  avant l'échéance, puis si elle est dépassée.
                </p>
              </>
            )}
            {avance && (
              <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800">
                Avance : la dépense compte dans les charges, mais ne sort pas de la banque ; la copropriété doit cette somme
                à la personne (Comptes → Avances à régler). <strong>Justificatif obligatoire</strong> : rattachez la
                facture ci-dessous.
              </p>
            )}
          </>
        )}
        {type === "encaissement" && (
          <p className="text-xs text-slate-500">
            Catégorie « Fonds de travaux » ou « Travaux » : le versement ne paie que la part fonds de travaux des
            appels, et un excédent reste une avance travaux. Toute autre catégorie paie d'abord les charges.
          </p>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Input label="Montant (€)" type="number" step="0.01" value={montant} onChange={(e) => setMontant(e.target.value)} />
          <Select label="Lot (paiement ou dépense d'un seul lot)" value={lotId} onChange={(e) => setLotId(e.target.value)}>
            <option value="">Copro entière</option>
            {lots.map((l) => <option key={l.id} value={l.id}>Lot {l.numero}</option>)}
          </Select>
        </div>
        {type === "depense" && lotId === "" && categorie !== "avance" && cles.length > 0 && (
          <Select label="Répartition" value={cleId} onChange={(e) => setCleId(e.target.value)}>
            <OptionsCles cles={cles} />
          </Select>
        )}
        {type === "encaissement" && lotId !== "" && (
          <Select label="Affecter à" value={appelId} onChange={(e) => setAppelId(e.target.value)}>
            <option value="">Automatique (FIFO)</option>
            {appelsLettrage.map((a) => (
              <option key={a.id} value={a.id}>
                Appel #{a.id} — {a.libelle} ({a.exercice_annee}){a.restant_du > 0.005 ? ` — reste ${fmtEUR(a.restant_du)}` : " — soldé"}
              </option>
            ))}
          </Select>
        )}
        {type === "depense" && !["avance", "fonds_travaux"].includes(categorie) && (
          <div>
            <Input label="Récupérable sur le locataire (%)" type="number" min={0} max={100} step="1" value={recup}
              onChange={(e) => setRecup(e.target.value)}
              placeholder={`taux de la catégorie : ${["energie", "entretien"].includes(categorie) ? 100 : 0} %`} />
            <p className="mt-1 text-xs text-slate-500">
              Laissez vide pour le taux de la catégorie (énergie et entretien 100 %, le reste 0 %). Ex. contrat
              d'ascenseur : une partie seulement est récupérable (décret n° 87-713).
            </p>
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Select label="Contrat" value={contratId} onChange={(e) => setContratId(e.target.value)}>
            <option value="">— aucun —</option>
            {contrats.map((c) => <option key={c.id} value={c.id}>{c.libelle}</option>)}
          </Select>
          <Select label="Facture (document)" value={documentId} disabled={!!fichier}
            onChange={(e) => setDocumentId(e.target.value)}>
            <option value="">— aucune —</option>
            {docsTries.map((d) => (
              <option key={d.id} value={d.id}>{d.libelle}{d.categorie !== "facture" ? ` (${d.categorie})` : ""}</option>
            ))}
          </Select>
        </div>
        <label className="block text-sm">
          <span className="mb-1 block font-medium text-slate-600">ou joindre un nouveau fichier (PDF, image…)</span>
          <input type="file" className="block w-full text-sm text-slate-600"
            onChange={(e) => setFichier(e.target.files?.[0] ?? null)} />
          {fichier && (
            <span className="mt-1 block text-xs text-slate-500">
              Il sera rangé dans Documents (catégorie Facture) et rattaché à ce mouvement.
            </span>
          )}
        </label>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save} disabled={busy || (avance && documentId === "" && !fichier)}>{busy ? "Enregistrement…" : "Enregistrer"}</Button>
        </div>
      </div>
    </Modal>
  );
}

/** Un virement d'un copropriétaire réparti entre tous ses lots (plus ancienne échéance d'abord).
 * `initial` : ligne d'un relevé bancaire (date, montant, libellé) ; `onSaved` reçoit les encaissements créés. */
export function PaiementModal({ lots, initial, onClose, onSaved, onError }: {
  lots: Lot[]; initial?: { date: string; montant: number; libelle: string };
  onClose: () => void; onSaved: (crees: Mouvement[]) => void; onError: (e: string) => void;
}) {
  const proprietaires = Array.from(
    new Map(lots.filter((l) => l.proprietaire_id != null)
      .map((l) => [l.proprietaire_id as number, l.proprietaire_nom || `Compte #${l.proprietaire_id}`])).entries(),
  ).sort((a, b) => a[1].localeCompare(b[1]));
  const [proprietaireId, setProprietaireId] = useState("");
  const [appelId, setAppelId] = useState("");
  const [appelsLettrage, setAppelsLettrage] = useState<AppelLettrage[]>([]);
  const [date, setDate] = useState(initial?.date ?? new Date().toISOString().slice(0, 10));
  const [montant, setMontant] = useState(initial ? String(initial.montant) : "");
  const [libelle, setLibelle] = useState(initial?.libelle || "Virement");
  const [rep, setRep] = useState<Repartition | null>(null);
  const [parts, setParts] = useState<Record<string, string>>({});
  const { enCours: busy, lancer } = useEnvoi();
  const cleEnvoi = useRef(nouvelleCle());

  useEffect(() => {
    setAppelId("");
    if (!proprietaireId) { setAppelsLettrage([]); return; }
    let vivant = true;
    api.get<AppelLettrage[]>(`/paiements/appels?proprietaire_id=${proprietaireId}`)
      .then((list) => { if (vivant) setAppelsLettrage(list); })
      .catch(() => { if (vivant) setAppelsLettrage([]); });
    return () => { vivant = false; };
  }, [proprietaireId]);

  const montantNum = Number(montant.replace(",", "."));
  useEffect(() => {
    setRep(null);
    if (!proprietaireId || !(montantNum > 0)) return;
    const t = setTimeout(() => {
      api.get<Repartition>(`/paiements/repartition?proprietaire_id=${proprietaireId}&montant=${montantNum}${appelId ? `&appel_id=${appelId}` : ""}`)
        .then((r) => {
          setRep(r);
          setParts(Object.fromEntries(r.lots.flatMap((l) => [
            [`${l.lot_id}-c`, String(l.propose_charges)], [`${l.lot_id}-t`, String(l.propose_travaux)],
          ])));
        })
        .catch((e) => onError(e instanceof Error ? e.message : "Erreur"));
    }, 300);
    return () => clearTimeout(t);
  }, [proprietaireId, montantNum, appelId]);

  const valeur = (cle: string) => Number((parts[cle] ?? "0").replace(",", ".")) || 0;
  const total = rep
    ? Math.round(rep.lots.reduce((s, l) => s + valeur(`${l.lot_id}-c`) + valeur(`${l.lot_id}-t`), 0) * 100) / 100
    : 0;
  const juste = rep !== null && Math.abs(total - montantNum) < 0.005;

  async function save() {
    if (!rep) return;
    await lancer(async () => {
      try {
        const crees = await api.post<Mouvement[]>("/paiements", {
          proprietaire_id: Number(proprietaireId), date, montant: montantNum, libelle,
          appel_id: appelId === "" ? null : Number(appelId),
          repartition: rep.lots.map((l) => ({
            lot_id: l.lot_id, montant: valeur(`${l.lot_id}-c`), montant_travaux: valeur(`${l.lot_id}-t`),
          })),
        }, { "Idempotency-Key": cleEnvoi.current });
        onSaved(crees);
      } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
    });
  }

  return (
    <Modal open title="Paiement d'un copropriétaire (tous ses lots)" onClose={onClose}>
      <div className="space-y-3">
        <Select label="Copropriétaire" value={proprietaireId} onChange={(e) => setProprietaireId(e.target.value)}>
          <option value="">— Choisir —</option>
          {proprietaires.map(([id, nom]) => (
            <option key={id} value={id}>
              {nom} (lots {lots.filter((l) => l.proprietaire_id === id).map((l) => l.numero).join(", ")})
            </option>
          ))}
        </Select>
        <Select label="Affecter à" value={appelId} onChange={(e) => setAppelId(e.target.value)}>
          <option value="">Automatique (FIFO par échéance)</option>
          {appelsLettrage.map((a) => (
            <option key={a.id} value={a.id}>
              Appel #{a.id} — {a.libelle} ({a.exercice_annee})
              {a.date_echeance ? ` — échéance ${fmtDate(a.date_echeance)}` : ""}
              {a.restant_du > 0.005 ? ` — reste ${fmtEUR(a.restant_du)}` : " — soldé"}
            </option>
          ))}
        </Select>
        {appelId && (
          <p className="text-xs text-indigo-700">
            Le paiement est lettré sur l'appel choisi : son reste dû est soldé en priorité, le surplus suit le FIFO.
          </p>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Input label="Date de réception" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          <Input label="Montant reçu (€)" inputMode="decimal" value={montant} placeholder="0,00"
            onChange={(e) => setMontant(e.target.value)} />
        </div>
        <Input label="Libellé" value={libelle} onChange={(e) => setLibelle(e.target.value)} placeholder="Virement" />

        {rep && (
          <div className="rounded-lg border border-slate-200 p-3">
            <p className="mb-2 text-xs text-slate-500">
              Répartition proposée : les sommes dues sont soldées de la plus ancienne échéance à la plus récente
              {rep.excedent > 0 ? `, et l'excédent de ${fmtEUR(rep.excedent)} est porté en avance sur charges du lot principal` : ""}.
              Vous pouvez la corriger : la colonne « Travaux » est réservée au fonds de travaux (une avance travaux
              ne paiera jamais des charges).
            </p>
            <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-slate-500">
                  <th className="py-1">Lot</th><th className="py-1 text-right">Dû charges</th>
                  <th className="py-1 text-right">Dû travaux</th><th className="py-1 text-right">Charges</th>
                  <th className="py-1 text-right">Travaux</th>
                </tr>
              </thead>
              <tbody>
                {rep.lots.map((l) => (
                  <tr key={l.lot_id}>
                    <td className="py-1">Lot {l.lot_numero}</td>
                    <td className="py-1 text-right tabular-nums text-slate-600">{fmtEUR(l.du_charges)}</td>
                    <td className="py-1 text-right tabular-nums text-slate-600">{fmtEUR(l.du_travaux)}</td>
                    {(["c", "t"] as const).map((n) => (
                      <td key={n} className="py-1 pl-2 text-right">
                        <input inputMode="decimal"
                          className="w-24 rounded-lg border border-slate-300 bg-white px-2 py-1 text-right text-sm tabular-nums"
                          value={parts[`${l.lot_id}-${n}`] ?? ""}
                          onChange={(e) => setParts((p) => ({ ...p, [`${l.lot_id}-${n}`]: e.target.value }))} />
                      </td>
                    ))}
                  </tr>
                ))}
                <tr>
                  <td className="py-1 font-semibold" colSpan={4}>Total</td>
                  <td className={`py-1 text-right font-semibold tabular-nums ${juste ? "text-slate-800" : "text-red-700"}`}>
                    {fmtEUR(total)}
                  </td>
                </tr>
              </tbody>
            </table>
            </div>
            {!juste && (
              <p className="mt-1 text-xs text-red-700">Le total des parts doit être égal au montant reçu ({fmtEUR(montantNum || 0)}).</p>
            )}
          </div>
        )}
        <p className="text-xs text-slate-500">
          Un encaissement est enregistré par lot et par nature (charges, fonds de travaux), dans l'exercice de
          l'année de la date.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save} disabled={!juste || busy}>{busy ? "Enregistrement…" : "Enregistrer le paiement"}</Button>
        </div>
      </div>
    </Modal>
  );
}

interface Reclassement {
  simulation: boolean;
  mouvements: { id: number; date: string; libelle: string; type: string; montant: number; vers: number }[];
}


function EcheanciersModal({ exId, annee, partage, onClose, onError }: {
  exId: number; annee: number; partage: boolean; onClose: () => void; onError: (e: string) => void;
}) {
  const [destinataires, setDestinataires] = useState<EcheancierDestinataire[]>([]);
  const [choisis, setChoisis] = useState<Set<number>>(new Set());
  const [apercu, setApercu] = useState<EcheancierApercu | null>(null);
  const [apercuLot, setApercuLot] = useState<number | null>(null);
  const [joindre, setJoindre] = useState(false);
  const [historique, setHistorique] = useState<EcheancierEnvoi[]>([]);
  const [resultat, setResultat] = useState<EcheancierResultat | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [renvoyer, setRenvoyer] = useState(false);
  const cleEnvoi = useRef(nouvelleCle());

  useEffect(() => {
    api.get<EcheancierDestinataire[]>(`/echeanciers/destinataires?exercice_id=${exId}`)
      .then((liste) => {
        setDestinataires(liste);
        setChoisis(new Set(liste.map((d) => d.lot_id)));
        if (liste.length > 0) setApercuLot(liste[0].lot_id);
      }).catch((e) => setErr(e instanceof Error ? e.message : "Erreur"));
    api.get<EcheancierEnvoi[]>(`/echeanciers/historique?exercice_id=${exId}`).then(setHistorique).catch(() => signalerErreur("Impossible de charger l'historique des échéanciers"));
  }, [exId]);

  useEffect(() => {
    if (apercuLot == null) return;
    api.get<EcheancierApercu>(`/echeanciers/apercu?exercice_id=${exId}&lot_id=${apercuLot}`)
      .then(setApercu).catch(() => setApercu(null));
  }, [exId, apercuLot]);

  function basculer(lotId: number) {
    setChoisis((s) => {
      const n = new Set(s);
      if (n.has(lotId)) n.delete(lotId); else n.add(lotId);
      return n;
    });
  }

  async function envoyer() {
    setBusy(true); setErr(""); setResultat(null);
    try {
      const r = await api.post<EcheancierResultat>("/echeanciers/envoyer",
        { exercice_id: exId, lot_ids: [...choisis], joindre_situation: partage && joindre, renvoyer },
        { "Idempotency-Key": cleEnvoi.current });
      setResultat(r);
      setHistorique(await api.get<EcheancierEnvoi[]>(`/echeanciers/historique?exercice_id=${exId}`));
    } catch (e) {
      const m = e instanceof Error ? e.message : "Erreur";
      setErr(m); onError(m);
    } finally { setBusy(false); }
  }

  return (
    <Modal open title={`Envoyer les échéanciers ${annee}`} onClose={onClose}>
      <div className="space-y-4" data-modale="echeanciers">
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{err}</p>}
        <div>
          <p className="mb-2 text-sm font-medium text-slate-700">Destinataires</p>
          {destinataires.length === 0 && <p className="text-sm text-slate-500">Aucun ensemble dans cette copropriété.</p>}
          <ul className="max-h-48 space-y-1 overflow-y-auto rounded-lg border border-slate-200 p-2">
            {destinataires.map((d) => (
              <li key={d.lot_id} className="flex items-center justify-between gap-2 text-sm">
                <label className="flex items-center gap-2">
                  <input type="checkbox" data-destinataire={d.lot_id} checked={choisis.has(d.lot_id)}
                    onChange={() => basculer(d.lot_id)} />
                  <span>{d.nom} <span className="text-slate-500">({d.ensemble})</span></span>
                </label>
                <span className="flex items-center gap-2 text-xs text-slate-500">
                  {d.voie_postale
                    ? <span className="rounded bg-amber-100 px-1.5 py-0.5 font-medium text-amber-800">Voie postale</span>
                    : <span>{d.email}</span>}
                  <button type="button" className="text-indigo-600 hover:underline" onClick={() => setApercuLot(d.lot_id)}>
                    Aperçu
                  </button>
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-slate-500">
            Les copropriétaires en voie postale ne reçoivent pas d'e-mail : leur page figure dans le PDF groupé à imprimer.
          </p>
        </div>
        {partage && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" data-joindre-situation checked={joindre}
              onChange={(e) => setJoindre(e.target.checked)} />
            Joindre le tableau de situation de tous les copropriétaires (montants seuls)
          </label>
        )}
        {apercu && (
          <div className="rounded-lg border border-slate-200 p-3">
            <p className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">Aperçu de l'e-mail</p>
            <p className="text-sm font-semibold text-slate-800" data-apercu-sujet>{apercu.sujet}</p>
            <pre className="mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap text-xs text-slate-700" data-apercu-corps>{apercu.corps}</pre>
            <p className="mt-2 text-xs text-slate-500">Pièce jointe : <span data-apercu-pdf>{apercu.nom_pdf}</span></p>
            {/* Aperçu du contenu du PDF (les en-têtes X-Frame-Options: DENY / frame-ancestors
                interdisent d'afficher le PDF dans une iframe) ; lien pour ouvrir le vrai fichier. */}
            <div className="mt-2 max-h-56 overflow-auto rounded border border-slate-200" data-apercu-pdf-rendu>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-left text-slate-600">
                    <th className="px-2 py-1 font-medium">Échéance</th>
                    <th className="px-2 py-1 font-medium">Libellé</th>
                    <th className="px-2 py-1 text-right font-medium">Charges</th>
                    <th className="px-2 py-1 text-right font-medium">Fonds trav.</th>
                    <th className="px-2 py-1 text-right font-medium">Total</th>
                    <th className="px-2 py-1 text-right font-medium">Réglé</th>
                    <th className="px-2 py-1 text-right font-medium">Reste</th>
                    <th className="px-2 py-1 font-medium">Statut</th>
                  </tr>
                </thead>
                <tbody>
                  {apercu.echeancier.lignes.map((l) => (
                    <tr key={l.appel_id}
                      className={`border-b border-slate-100 ${l.nature === "arrieres" ? "bg-amber-100 font-medium" : ""}`}>
                      <td className="px-2 py-1">{fmtDate(l.echeance)}</td>
                      <td className="px-2 py-1">{l.libelle}</td>
                      <td className="px-2 py-1 text-right tabular-nums">{fmtEUR(l.charges)}</td>
                      <td className="px-2 py-1 text-right tabular-nums">{fmtEUR(l.fonds)}</td>
                      <td className="px-2 py-1 text-right tabular-nums">{fmtEUR(l.appele)}</td>
                      <td className="px-2 py-1 text-right tabular-nums">{fmtEUR(l.regle)}</td>
                      <td className="px-2 py-1 text-right tabular-nums">{fmtEUR(l.reste)}</td>
                      <td className="px-2 py-1">{l.statut_label}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="flex flex-wrap items-center justify-between gap-2 bg-slate-50 px-2 py-1 text-xs">
                <span>
                  Total appelé {fmtEUR(apercu.echeancier.totaux.appele)} · réglé {fmtEUR(apercu.echeancier.totaux.regle)}
                  {" · "}reste {fmtEUR(apercu.echeancier.totaux.reste)}
                  {apercu.echeancier.total_avoirs > 0 && ` · avoirs ${fmtEUR(apercu.echeancier.total_avoirs)}`}
                </span>
                <a className="font-medium text-indigo-600 hover:underline" target="_blank" rel="noreferrer"
                   href={`/api/echeanciers/pdf?exercice_id=${exId}&lot_id=${apercuLot ?? 0}`}>
                  Ouvrir le PDF
                </a>
              </div>
            </div>
          </div>
        )}
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input type="checkbox" data-renvoyer-echeanciers checked={renvoyer}
            onChange={(e) => setRenvoyer(e.target.checked)} />
          Renvoyer quand même (sans cette case, un destinataire déjà servi aujourd'hui pour cet exercice est sauté)
        </label>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <a className="text-xs font-medium text-indigo-600 hover:underline"
             href={`/api/echeanciers/pdf-groupe?exercice_id=${exId}`} target="_blank" rel="noreferrer">
            PDF groupé (une page par ensemble, voie postale)
          </a>
          <div className="flex gap-2">
            <Button variant="secondary" onClick={onClose}>Fermer</Button>
            <Button onClick={envoyer} disabled={busy || choisis.size === 0}>
              {busy ? "Enregistrement…" : `Envoyer à ${choisis.size} copropriétaire(s)`}
            </Button>
          </div>
        </div>
        {resultat && (
          <div className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800" data-resultat-envoi>
            {resultat.nb_envoyes} envoyé(s), {resultat.nb_erreurs} erreur(s)
            {resultat.postaux.length > 0 && ` — ${resultat.postaux.length} en voie postale : ${resultat.postaux.map((p) => p.nom).join(", ")}`}
            {resultat.sans_email.length > 0 && ` — sans adresse : ${resultat.sans_email.map((p) => p.nom).join(", ")}`}
            {resultat.nb_deja_envoyes ? ` — ${resultat.nb_deja_envoyes} déjà envoyé(s) aujourd'hui : ${(resultat.deja_envoyes ?? []).map((p) => p.nom).join(", ")}` : ""}
            {resultat.nb_erreurs > 0 && (
              <ul className="mt-1 list-disc pl-4 text-xs">
                {resultat.erreurs.map((e) => <li key={e.destinataire}>{e.destinataire} : {e.message}</li>)}
              </ul>
            )}
            <a className="ml-2 underline" href={resultat.pdf_groupe} target="_blank" rel="noreferrer">PDF groupé</a>
          </div>
        )}
        <div>
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">Historique des envois</p>
          {historique.length === 0 ? (
            <p className="text-xs text-slate-500">Aucun envoi pour cet exercice.</p>
          ) : (
            <div className="max-h-40 overflow-y-auto">
              <table className="w-full text-xs" data-historique-envois>
                <thead>
                  <tr className="border-b border-slate-200 text-left text-slate-500">
                    <th className="py-1 font-medium">Date</th>
                    <th className="py-1 font-medium">Destinataire</th>
                    <th className="py-1 font-medium">Voie</th>
                    <th className="py-1 font-medium">Statut</th>
                  </tr>
                </thead>
                <tbody>
                  {historique.map((h) => (
                    <tr key={h.id} className="border-b border-slate-100">
                      <td className="py-1">{fmtDate(h.date)}</td>
                      <td className="py-1">{h.nom}{h.destinataire ? ` <${h.destinataire}>` : ""}</td>
                      <td className="py-1">{h.voie}</td>
                      <td className="py-1">{h.statut}{h.message ? ` — ${h.message}` : ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
