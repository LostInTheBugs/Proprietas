import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import type { AG, InvitationsResult, Sondage, SondageEmails, SondageProposition } from "../types";
import { fmtDate, fmtDateTime, toLocalInput } from "../types";
import { Badge, Button } from "./ui";
import { signalerErreur } from "../erreurs";

/** « 2027-01-12T17:30:00 » → « 17:30 ». */
function hm(x: string): string {
  return x.slice(11, 16);
}

/** Nombre de débuts candidats affichés d'emblée par proposition (les meilleurs). */
const DEBUTS_AFFICHES = 5;

/**
 * Sondage de dates d'une AG : plages libres à la minute, durée estimée de l'AG pour tout le sondage,
 * intervalles de disponibilité du copropriétaire connecté, débuts candidats classés (personnes, tantièmes)
 * et début retenu par le syndic (l'AG reste en « projet »).
 */
export default function SondageDates({ agId, ag, isSyndic, onAgChanged, onError }: {
  agId: number; ag: AG; isSyndic: boolean; onAgChanged: () => void; onError: (e: string) => void;
}) {
  const [sondage, setSondage] = useState<Sondage | null>(null);
  const [proprietaire, setProprietaire] = useState(false);
  const [dispos, setDispos] = useState<Record<number, { debut: string; fin: string }[]>>({});
  const [busy, setBusy] = useState(false);
  const [edition, setEdition] = useState<{ id: number | null; date: string; heure_debut: string; heure_fin: string } | null>(null);
  const [busyPlage, setBusyPlage] = useState(false);
  const [duree, setDuree] = useState("60");
  const [busyDuree, setBusyDuree] = useState(false);
  const [tousLesDebuts, setTousLesDebuts] = useState<Record<number, boolean>>({});
  const [emails, setEmails] = useState<SondageEmails | null>(null);
  const [envoiSondage, setEnvoiSondage] = useState<InvitationsResult | null>(null);
  const [busyInviter, setBusyInviter] = useState(false);
  const [busyRelance, setBusyRelance] = useState(false);
  // Repousser la date limite (même passée), puis relancer ceux qui n'ont pas répondu.
  const [limite, setLimite] = useState("");
  const [relancerApres, setRelancerApres] = useState(true);
  const [busyLimite, setBusyLimite] = useState(false);
  // Retenir une autre heure dans une plage (tâche 125) et fixer la date hors du sondage.
  const [autre, setAutre] = useState<{ id: number; heure: string } | null>(null);
  const [busyAutre, setBusyAutre] = useState(false);
  const [hors, setHors] = useState<{ date: string; heure: string } | null>(null);
  const [busyHors, setBusyHors] = useState(false);

  const load = useCallback(async () => {
    if (!ag.sondage) { setSondage(null); return; }
    const [s, moi] = await Promise.all([
      api.get<Sondage>(`/ag/${agId}/sondage`),
      api.get<{ coproprietaire: boolean }>(`/ag/${agId}/ma-reponse`),
    ]);
    setSondage(s);
    setProprietaire(moi.coproprietaire);
    setDuree(String(s.duree_minutes));
    // Date proposée : la date limite actuelle, ou dans 3 jours si elle est passée.
    setLimite(toLocalInput(new Date(Math.max(new Date(s.date_limite).getTime(), Date.now() + 3 * 86400000))));
    setDispos(Object.fromEntries(s.propositions.map((p) => [
      p.id, p.mes_intervalles.map((i) => ({ debut: hm(i.debut), fin: hm(i.fin) })),
    ])));
    setEmails(isSyndic ? await api.get<SondageEmails>(`/ag/${agId}/sondage/emails`) : null);
  }, [agId, ag.sondage, isSyndic]);
  useEffect(() => { load().catch(() => signalerErreur("Impossible de charger les e-mails du sondage")); }, [load]);

  if (!ag.sondage || !sondage) return null;

  const clos = sondage.statut === "clos";
  const limitePassee = new Date(sondage.date_limite).getTime() <= Date.now();
  const verrouille = clos || limitePassee;
  // Une réponse existe dès qu'un début candidat compte au moins une personne : le serveur refuse alors toute
  // modification des plages et de la durée (409), donc l'écran n'affiche plus les boutons.
  const reponsesExistent = sondage.propositions.some((p) =>
    p.debuts.some((d) => d.nb_disponibles > 0) || p.mes_intervalles.length > 0);
  const plagesModifiables = isSyndic && !clos && !reponsesExistent && !limitePassee;

  function majIntervalles(pid: number, i: number, champ: "debut" | "fin", valeur: string) {
    setDispos((d) => ({
      ...d,
      [pid]: (d[pid] ?? []).map((x, j) => (j === i ? { ...x, [champ]: valeur } : x)),
    }));
  }

  function ajouterIntervalle(pid: number) {
    const p = sondage?.propositions.find((x) => x.id === pid);
    setDispos((d) => ({ ...d, [pid]: [...(d[pid] ?? []), { debut: p?.heure_debut ?? "16:00", fin: p?.heure_fin ?? "19:00" }] }));
  }

  function retirerIntervalle(pid: number, i: number) {
    setDispos((d) => ({ ...d, [pid]: (d[pid] ?? []).filter((_, j) => j !== i) }));
  }

  async function enregistrer() {
    setBusy(true);
    try {
      const s = await api.put<Sondage>(`/ag/${agId}/sondage/mes-disponibilites`, {
        propositions: sondage!.propositions.map((p) => ({
          proposition_id: p.id,
          intervalles: (dispos[p.id] ?? []).map((i) => ({ debut: i.debut, fin: i.fin })),
        })),
      });
      setSondage(s);
      setDispos(Object.fromEntries(s.propositions.map((p) => [
        p.id, p.mes_intervalles.map((i) => ({ debut: hm(i.debut), fin: hm(i.fin) })),
      ])));
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur"); // 422 du serveur (hors plage, chevauchement), tel quel
    } finally {
      setBusy(false);
    }
  }

  async function retenir(p: SondageProposition, debut: string) {
    if (!confirm(`Retenir le début du ${fmtDateTime(debut)} (AG de ${sondage?.duree_minutes} min) ? `
      + "L'AG sera fixée à cette date et le sondage clos ; les copropriétaires ne pourront plus répondre.")) return;
    try {
      await api.post(`/ag/${agId}/sondage/valider`, { proposition_id: p.id, debut });
      onAgChanged();
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function retenirAutre(p: SondageProposition) {
    if (!autre || autre.id !== p.id || !autre.heure) return;
    const debut = `${p.date.slice(0, 10)}T${autre.heure}:00`;
    if (!confirm(`Retenir le début du ${fmtDateTime(debut)} dans la plage ${p.heure_debut}–${p.heure_fin} `
      + `(AG de ${sondage?.duree_minutes} min) ? L'AG sera fixée à cette date et le sondage clos ; `
      + "les copropriétaires ne pourront plus répondre.")) return;
    setBusyAutre(true);
    try {
      await api.post(`/ag/${agId}/sondage/autre-debut`, { proposition_id: p.id, debut });
      setAutre(null);
      onAgChanged();
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur"); // 422 / 409 du serveur, tels quels
    } finally {
      setBusyAutre(false);
    }
  }

  async function fixerHorsSondage() {
    if (!hors || !hors.date || !hors.heure) return;
    const debut = `${hors.date}T${hors.heure}:00`;
    if (!confirm(`Fixer la date de l'AG au ${fmtDateTime(debut)} sans passer par le sondage ? `
      + "Le sondage sera clos sans tenir compte des réponses, et les copropriétaires ne pourront plus répondre.")) return;
    setBusyHors(true);
    try {
      await api.post(`/ag/${agId}/sondage/hors-sondage`, { debut });
      setHors(null);
      onAgChanged();
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur"); // 422 / 409 du serveur, tels quels
    } finally {
      setBusyHors(false);
    }
  }

  async function enregistrerDuree() {
    setBusyDuree(true);
    try {
      const s = await api.put<Sondage>(`/ag/${agId}/sondage/duree`, { duree_minutes: Number(duree) });
      setSondage(s);
      setDuree(String(s.duree_minutes));
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur"); // 409 / 422 du serveur, tels quels
    } finally {
      setBusyDuree(false);
    }
  }

  async function inviterSondage() {
    if (!confirm(`Envoyer l'invitation à ${emails?.destinataires ?? 0} copropriétaire(s) ?`)) return;
    setBusyInviter(true);
    setEnvoiSondage(null);
    try {
      const res = await api.post<InvitationsResult>(`/ag/${agId}/sondage/inviter`);
      setEnvoiSondage(res);
      setEmails(await api.get<SondageEmails>(`/ag/${agId}/sondage/emails`));
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur"); // 409 du serveur, tel quel
    } finally {
      setBusyInviter(false);
    }
  }

  async function repousserLimite() {
    if (!limite) return;
    setBusyLimite(true);
    setEnvoiSondage(null);
    try {
      await api.put<Sondage>(`/ag/${agId}/sondage/date-limite`, { date_limite: limite });
      if (relancerApres) {
        const cibles = (await api.get<SondageEmails>(`/ag/${agId}/sondage/emails`)).relance_cibles;
        if (cibles > 0 && confirm(`Date limite modifiée. Relancer maintenant les ${cibles} copropriétaire(s) sans disponibilité saisie ?`)) {
          setEnvoiSondage(await api.post<InvitationsResult>(`/ag/${agId}/sondage/relancer`));
        }
      }
      await load();
      onAgChanged();
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur"); // 409 et 422 du serveur, tels quels
    } finally {
      setBusyLimite(false);
    }
  }

  async function relancerSondage() {
    if (!confirm(`Relancer les ${emails?.relance_cibles ?? 0} copropriétaire(s) sans disponibilité saisie ?`)) return;
    setBusyRelance(true);
    setEnvoiSondage(null);
    try {
      const res = await api.post<InvitationsResult>(`/ag/${agId}/sondage/relancer`);
      setEnvoiSondage(res);
      setEmails(await api.get<SondageEmails>(`/ag/${agId}/sondage/emails`));
    } catch (e) {
      onError(e instanceof Error ? e.message : "Erreur"); // 409 du serveur, tel quel
    } finally {
      setBusyRelance(false);
    }
  }

  function nouvellePlage() {
    const demain = new Date(Date.now() + 24 * 3600 * 1000);
    const jour = new Date(demain.getTime() - demain.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    setEdition({ id: null, date: jour, heure_debut: "18:00", heure_fin: "20:00" });
  }

  function editerPlage(p: SondageProposition) {
    setEdition({ id: p.id, date: p.date.slice(0, 10), heure_debut: p.heure_debut, heure_fin: p.heure_fin });
  }

  async function enregistrerPlage(e: FormEvent) {
    e.preventDefault();
    if (!edition) return;
    setBusyPlage(true);
    try {
      const plage = { date: edition.date, heure_debut: edition.heure_debut, heure_fin: edition.heure_fin };
      if (edition.id === null) await api.post<Sondage>(`/ag/${agId}/sondage/propositions`, plage);
      else await api.put<Sondage>(`/sondage-propositions/${edition.id}`, plage);
      setEdition(null);
      await load(); // rechargement du sondage : plages et débuts à jour
    } catch (err) {
      onError(err instanceof Error ? err.message : "Erreur"); // 409 et 422 du serveur, affichés tels quels
    } finally {
      setBusyPlage(false);
    }
  }

  async function supprimerPlage(p: SondageProposition) {
    if (!confirm(`Supprimer la plage du ${fmtDate(p.date)} (${p.heure_debut}–${p.heure_fin}) ?`)) return;
    setBusyPlage(true);
    try {
      await api.del<Sondage>(`/sondage-propositions/${p.id}`);
      await load();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Erreur");
    } finally {
      setBusyPlage(false);
    }
  }

  return (
    <div className="space-y-3">
      {/* Titre et badge portés par la carte de l'AG (h3 « Choix de la date » + badge d'en-tête) : rien ici. */}
      <p className="text-xs text-slate-500">
        Réponses jusqu'au <b>{fmtDateTime(sondage.date_limite)}</b>. AG estimée à <b>{sondage.duree_minutes} min</b> :
        un début n'est possible que si l'AG tient entièrement dans la plage.
        {clos && sondage.debut_retenu && (
          <> Début retenu : <b>{fmtDateTime(sondage.debut_retenu)}</b>
            {sondage.hors_sondage ? " — date fixée hors sondage." : " — l'AG est fixée à cette date."}</>
        )}
        {!clos && limitePassee && " La date limite est passée : les réponses ne sont plus modifiables."}
        {!verrouille && " Indiquez vos intervalles de disponibilité (ex. 17h30-19h00)."}
      </p>

      {isSyndic && (
        <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50/50 p-3">
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm">
              <span className="mb-1 block font-medium text-slate-600">Durée estimée de l'AG (minutes)</span>
              <input type="number" min={1} value={duree} disabled={!plagesModifiables}
                onChange={(e) => setDuree(e.target.value)}
                className="w-28 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
            </label>
            {plagesModifiables && (
              <Button variant="secondary" className="px-2.5 py-1.5 text-xs" disabled={busyDuree}
                onClick={enregistrerDuree}>
                {busyDuree ? "Enregistrement…" : "Enregistrer la durée"}
              </Button>
            )}
          </div>
          {!clos && (
            <div className={`flex flex-wrap items-end gap-3 ${limitePassee ? "rounded-lg border border-amber-200 bg-amber-50 p-2" : ""}`}>
              <label className="text-sm">
                <span className="mb-1 block font-medium text-slate-600">
                  {limitePassee ? "Date limite passée — nouvelle date limite" : "Date limite des réponses"}
                </span>
                <input type="datetime-local" value={limite} onChange={(e) => setLimite(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
              </label>
              <label className="flex items-center gap-1.5 text-xs text-slate-600">
                <input type="checkbox" checked={relancerApres} onChange={(e) => setRelancerApres(e.target.checked)} />
                puis relancer ceux qui n'ont pas répondu
              </label>
              <Button variant={limitePassee ? "primary" : "secondary"} className="px-2.5 py-1.5 text-xs"
                disabled={busyLimite || !limite} onClick={repousserLimite}>
                {busyLimite ? "Enregistrement…" : limitePassee ? "Repousser la date limite" : "Modifier la date limite"}
              </Button>
            </div>
          )}
          {plagesModifiables && !edition && (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-slate-500">
                Tant qu'aucune réponse n'existe, vous pouvez modifier la durée et ajouter, modifier ou supprimer les
                plages horaires. Chaque plage doit contenir une AG de cette durée.
              </p>
              <Button variant="secondary" className="px-2.5 py-1.5 text-xs" onClick={nouvellePlage}>
                + Ajouter une plage
              </Button>
            </div>
          )}
          {!plagesModifiables && !clos && (
            <p className="text-xs text-slate-500">
              🔒 Sondage figé : des copropriétaires ont déjà répondu, la durée et les plages horaires ne peuvent plus changer.
            </p>
          )}
          {edition && (
            <form onSubmit={enregistrerPlage} className="flex flex-wrap items-end gap-3">
              <label className="text-sm">
                <span className="mb-1 block font-medium text-slate-600">Date</span>
                <input type="date" required value={edition.date}
                  onChange={(e) => setEdition({ ...edition, date: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
              </label>
              <label className="text-sm">
                <span className="mb-1 block font-medium text-slate-600">Début</span>
                <input type="time" required value={edition.heure_debut}
                  onChange={(e) => setEdition({ ...edition, heure_debut: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
              </label>
              <label className="text-sm">
                <span className="mb-1 block font-medium text-slate-600">Fin</span>
                <input type="time" required value={edition.heure_fin}
                  onChange={(e) => setEdition({ ...edition, heure_fin: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
              </label>
              <Button type="submit" className="px-2.5 py-1.5 text-xs" disabled={busyPlage}>
                {busyPlage ? "Enregistrement…" : edition.id === null ? "Ajouter" : "Enregistrer"}
              </Button>
              <Button type="button" variant="ghost" className="px-2.5 py-1.5 text-xs" onClick={() => setEdition(null)}>
                Annuler
              </Button>
            </form>
          )}
        </div>
      )}

      {isSyndic && emails && (
        <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50/50 p-3">
          <p className="text-sm font-semibold text-slate-700">✉️ Invitations au sondage</p>
          <p className="text-xs text-slate-600">
            <b>{emails.destinataires}</b> copropriétaire(s) ont une adresse e-mail et recevront les plages, la durée
            estimée ({sondage.duree_minutes} min), la date limite et le lien vers l'AG.
            {emails.sans_email.length > 0 && (
              <> Sans adresse e-mail : <b>{emails.sans_email.join(", ")}</b>.</>
            )}
          </p>
          <p className="text-xs text-slate-500">
            Dernier envoi : <b>{emails.dernier_envoi ? fmtDateTime(emails.dernier_envoi) : "aucun"}</b>
            {" · "}
            Dernière relance : <b>{emails.derniere_relance ? fmtDateTime(emails.derniere_relance) : "aucune"}</b>
            {" · "}
            Relance automatique (48 h avant la date limite) :{" "}
            <b>{emails.relance_auto_envoyee ? `partie le ${fmtDateTime(emails.relance_auto_envoyee)}`
              : emails.relance_auto_prevue ? `prévue le ${fmtDateTime(emails.relance_auto_prevue)}${emails.dernier_envoi ? "" : " (si l'invitation est partie)"}`
              : "—"}</b>
          </p>
          {!verrouille ? (
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="secondary" className="px-2.5 py-1.5 text-xs"
                disabled={busyInviter || emails.destinataires === 0} onClick={inviterSondage}>
                {busyInviter ? "Envoi…" : "Inviter par email"}
              </Button>
              <Button variant="secondary" className="px-2.5 py-1.5 text-xs"
                disabled={busyRelance || emails.relance_cibles === 0} onClick={relancerSondage}>
                {busyRelance ? "Envoi…" : `Relancer ceux qui n'ont pas répondu (${emails.relance_cibles})`}
              </Button>
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              {clos ? "Sondage clos : l'invitation et la relance ne partent plus."
                : "Date limite passée : repoussez-la ci-dessus pour relancer ceux qui n'ont pas répondu."}
            </p>
          )}
          {envoiSondage && (
            <p className="rounded-lg bg-indigo-50 px-3 py-2 text-xs text-indigo-800">
              {envoiSondage.envoyes} email(s) envoyé(s)
              {envoiSondage.sans_email > 0 && ` · ${envoiSondage.sans_email} copropriétaire(s) sans adresse email`}
              {envoiSondage.erreurs.length > 0 && (
                <span className="block text-red-700">Échecs : {envoiSondage.erreurs.join(" · ")}</span>
              )}
            </p>
          )}
        </div>
      )}

      {sondage.propositions.map((p) => {
        const affiches = tousLesDebuts[p.id] ? p.debuts : p.debuts.slice(0, DEBUTS_AFFICHES);
        const reste = p.debuts.length - affiches.length;
        return (
          <div key={p.id} className="rounded-lg border border-slate-200">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-t-lg bg-slate-50 px-3 py-2">
              <p className="text-sm font-semibold text-slate-700">
                {fmtDate(p.date)} · {p.heure_debut}–{p.heure_fin}
                <span className="ml-2 text-xs font-normal text-slate-500">
                  {p.debuts.length} début{p.debuts.length > 1 ? "s" : ""} possible{p.debuts.length > 1 ? "s" : ""} ·
                  AG de {sondage.duree_minutes} min
                </span>
              </p>
              {isSyndic && !clos && (
                <div className="flex flex-wrap items-center gap-1">
                  {plagesModifiables && (
                    <>
                      <Button variant="ghost" className="px-1.5 py-0.5 text-xs" disabled={busyPlage}
                        onClick={() => editerPlage(p)}>
                        Modifier la plage
                      </Button>
                      <Button variant="ghost" className="px-1.5 py-0.5 text-xs" disabled={busyPlage}
                        onClick={() => supprimerPlage(p)}>
                        Supprimer
                      </Button>
                    </>
                  )}
                  <Button variant="ghost" className="px-1.5 py-0.5 text-xs"
                    onClick={() => setAutre({ id: p.id, heure: p.debuts[0] ? hm(p.debuts[0].debut) : p.heure_debut })}>
                    Autre heure…
                  </Button>
                </div>
              )}
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="px-3 py-2 font-medium">Début possible</th>
                    <th className="px-3 py-2 text-center font-medium">Personnes</th>
                    <th className="px-3 py-2 text-center font-medium">Tantièmes</th>
                    {isSyndic && !clos && <th className="px-3 py-2" />}
                  </tr>
                </thead>
                <tbody>
                  {affiches.map((d) => (
                    <tr key={d.debut} className={`border-b border-slate-50 last:border-0 ${d.meilleur ? "bg-indigo-50" : ""}`}>
                      <td className="whitespace-nowrap px-3 py-2 text-slate-700">
                        {hm(d.debut)}–{hm(d.fin)}
                        {d.meilleur && <span className="ml-2"><Badge color="indigo">Meilleur début</Badge></span>}
                      </td>
                      <td className="px-3 py-2 text-center tabular-nums text-slate-700">{d.nb_disponibles}</td>
                      <td className="px-3 py-2 text-center tabular-nums text-slate-700">{d.tantiemes_disponibles} ‰</td>
                      {isSyndic && !clos && (
                        <td className="px-2 py-2 text-right">
                          <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => retenir(p, d.debut)}>
                            Retenir ce début
                          </Button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {reste > 0 && (
              <div className="px-3 py-1.5">
                <Button variant="ghost" className="px-1.5 py-0.5 text-xs"
                  onClick={() => setTousLesDebuts((t) => ({ ...t, [p.id]: true }))}>
                  Voir les {reste} autres débuts possibles
                </Button>
              </div>
            )}

            {isSyndic && !clos && autre?.id === p.id && (
              <form onSubmit={(e) => { e.preventDefault(); retenirAutre(p); }}
                className="flex flex-wrap items-end gap-2 border-t border-slate-100 px-3 py-2">
                <label className="text-sm">
                  <span className="mb-1 block font-medium text-slate-600">
                    Autre début ({p.heure_debut}–{p.heure_fin}, AG de {sondage.duree_minutes} min)
                  </span>
                  <input type="time" required value={autre.heure} min={p.heure_debut} max={p.heure_fin}
                    onChange={(e) => setAutre({ id: p.id, heure: e.target.value })}
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
                </label>
                <Button type="submit" className="px-2.5 py-1.5 text-xs" disabled={busyAutre}>
                  {busyAutre ? "Enregistrement…" : "Retenir cette heure"}
                </Button>
                <Button type="button" variant="ghost" className="px-2.5 py-1.5 text-xs" onClick={() => setAutre(null)}>
                  Annuler
                </Button>
              </form>
            )}

            {proprietaire && !verrouille && (
              <div className="space-y-2 border-t border-slate-100 px-3 py-2">
                <p className="text-xs font-medium text-slate-600">Mes intervalles de disponibilité</p>
                {(dispos[p.id] ?? []).map((iv, i) => (
                  <div key={i} className="flex flex-wrap items-center gap-2">
                    <input type="time" value={iv.debut} onChange={(e) => majIntervalles(p.id, i, "debut", e.target.value)}
                      className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
                    <span className="text-xs text-slate-500">à</span>
                    <input type="time" value={iv.fin} onChange={(e) => majIntervalles(p.id, i, "fin", e.target.value)}
                      className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
                    <Button variant="ghost" className="px-1.5 py-0.5 text-xs text-red-600"
                      onClick={() => retirerIntervalle(p.id, i)}>
                      ✕
                    </Button>
                  </div>
                ))}
                <Button variant="secondary" className="px-2.5 py-1 text-xs" onClick={() => ajouterIntervalle(p.id)}>
                  + Ajouter un intervalle
                </Button>
                {(dispos[p.id] ?? []).length === 0 && (
                  <p className="text-xs text-slate-500">Aucun intervalle : vous serez compté indisponible sur cette plage.</p>
                )}
              </div>
            )}
          </div>
        );
      })}

      {isSyndic && !clos && (
        hors ? (
          <form onSubmit={(e) => { e.preventDefault(); fixerHorsSondage(); }}
            className="flex flex-wrap items-end gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3">
            <p className="text-xs text-amber-800">
              Date fixée hors sondage (accord obtenu en direct) : le sondage sera clos et les copropriétaires ne
              pourront plus répondre.
            </p>
            <label className="text-sm">
              <span className="mb-1 block font-medium text-slate-600">Date de l'AG</span>
              <input type="date" required value={hors.date}
                onChange={(e) => setHors({ ...hors, date: e.target.value })}
                className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
            </label>
            <label className="text-sm">
              <span className="mb-1 block font-medium text-slate-600">Heure</span>
              <input type="time" required value={hors.heure}
                onChange={(e) => setHors({ ...hors, heure: e.target.value })}
                className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
            </label>
            <Button type="submit" className="px-2.5 py-1.5 text-xs" disabled={busyHors}>
              {busyHors ? "Enregistrement…" : "Fixer la date"}
            </Button>
            <Button type="button" variant="ghost" className="px-2.5 py-1.5 text-xs" onClick={() => setHors(null)}>
              Annuler
            </Button>
          </form>
        ) : (
          <div>
            <Button variant="ghost" className="px-1.5 py-0.5 text-xs text-slate-600"
              onClick={() => setHors({ date: (sondage.propositions[0]?.date ?? "").slice(0, 10), heure: "18:30" })}>
              Fixer la date sans le sondage…
            </Button>
          </div>
        )
      )}

      {proprietaire && !verrouille && (
        <div className="flex items-center gap-2">
          <Button variant="secondary" className="px-2.5 py-1.5 text-xs" disabled={busy} onClick={enregistrer}>
            {busy ? "Enregistrement…" : "Enregistrer mes disponibilités"}
          </Button>
          <span className="text-xs text-slate-500">
            Vos intervalles doivent rester dans la plage et ne pas se chevaucher ; le jeu complet remplace vos réponses
            précédentes.
          </span>
        </div>
      )}
      {!proprietaire && !isSyndic && (
        <p className="text-xs text-slate-500">Seuls les copropriétaires de l'immeuble peuvent répondre au sondage.</p>
      )}
    </div>
  );
}
