import { useEffect, useState } from "react";
import { api } from "../../api";
import { Button, Input, Modal, Select } from "../../components/ui";
import type { AG, Recap } from "../../types";
import { toLocalInput } from "../../types";
import { ListeModele, useModele } from "../../components/ResolutionsTypes";

export default function AgModal({ initial, onClose, onSaved, onError }: {
  initial?: AG; onClose: () => void; onSaved: () => void; onError: (e: string) => void;
}) {
  const [mode, setMode] = useState<"fixe" | "sondage">(initial?.mode_date ?? "fixe");
  const [date, setDate] = useState(initial?.date ?? (initial ? "" : new Date().toISOString().slice(0, 10)));
  const [heure, setHeure] = useState(initial?.heure ?? "");
  const [dateLimite, setDateLimite] = useState(
    initial?.sondage ? toLocalInput(new Date(initial.sondage.date_limite))
      : toLocalInput(new Date(Date.now() + 14 * 86400000)));
  const [propositions, setPropositions] = useState<{ date: string; debut: string; fin: string }[]>([
    { date: new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10), debut: "16:00", fin: "19:00" },
  ]);
  // Durée estimée de l'AG : une AG de cette durée doit tenir dans chaque plage proposée.
  const [duree, setDuree] = useState("60");
  const [typeAg, setTypeAg] = useState(initial?.type_ag ?? "annuelle");
  const [statut, setStatut] = useState(initial?.statut ?? "projet");
  const [lieu, setLieu] = useState(initial?.lieu ?? "");
  const [rappelJours, setRappelJours] = useState(initial ? String(initial.rappel_jours) : "21");
  const [lienVisio, setLienVisio] = useState(initial?.lien_visio ?? "");
  // Sondage encore ouvert : la date se fixe en validant un début, pas dans ce formulaire.
  const sondageOuvert = initial?.mode_date === "sondage" && initial?.sondage?.statut === "ouvert";
  // AG annuelle : résolutions types (pré-cochées : celles de chaque année) — à la création seulement.
  // AG annuelle : le modèle suit le jour de l'AG (date fixe) ou le premier jour proposé au sondage — le
  // serveur calcule les résolutions types sur ce même jour (services/sondage_ag.py, jour_modele).
  const premierJourPropose = [...propositions].map((p) => p.date).filter((d) => !!d).sort()[0] ?? "";
  const [modele, choix, setChoix] = useModele(
    typeAg === "annuelle" && !initial ? (mode === "sondage" ? premierJourPropose : date) : "");
  // Consultation écrite réservée aux petites copropriétés (art. 41-8 et 41-12) : null = inconnu.
  const [petite, setPetite] = useState<boolean | null>(null);
  useEffect(() => {
    api.get<Recap>("/recap").then((r) => setPetite(r.regime_petite_copro)).catch(() => setPetite(null));
  }, []);

  function majPlage(i: number, champs: Partial<{ date: string; debut: string; fin: string }>) {
    setPropositions((ps) => ps.map((p, j) => (j === i ? { ...p, ...champs } : p)));
  }

  /** Bornes libres à la minute : fin après le début, et plage au moins aussi longue que la durée estimée. */
  function plageValide(p: { date: string; debut: string; fin: string }) {
    if (!p.date || !p.debut || !p.fin) return false;
    const [hd, md] = p.debut.split(":").map(Number);
    const [hf, mf] = p.fin.split(":").map(Number);
    const minutes = (hf * 60 + mf) - (hd * 60 + md);
    return minutes > 0 && minutes >= Number(duree);
  }

  async function save() {
    try {
      const commun = {
        type_ag: typeAg, lieu, notes: initial?.notes ?? "", rappel_jours: Number(rappelJours) || 0,
        lien_visio: typeAg === "consultation_ecrite" ? "" : lienVisio.trim(),
      };
      if (mode === "sondage" && !initial) {
        if (!dateLimite) { onError("Indiquez la date limite des réponses."); return; }
        if (!propositions.length) { onError("Proposez au moins une plage horaire."); return; }
        if (!propositions.every(plageValide)) {
          onError("Chaque plage doit finir après son début et contenir la durée estimée de l'AG.");
          return;
        }
        const ag = await api.post<{ id: number }>("/ag", {
          ...commun, statut: "projet", mode_date: "sondage",
          sondage: {
            date_limite: dateLimite,
            duree_minutes: Number(duree),
            propositions: propositions.map((p) => ({ date: p.date, heure_debut: p.debut, heure_fin: p.fin })),
          },
        });
        if (typeAg === "annuelle" && choix.size > 0) await api.post(`/ag/${ag.id}/resolutions-types`, { codes: [...choix] });
        onSaved();
        return;
      }
      const corps = { ...commun, date: date || null, heure, statut };
      if (initial) { await api.put(`/ag/${initial.id}`, corps); onSaved(); return; }
      const ag = await api.post<{ id: number }>("/ag", corps);
      if (typeAg === "annuelle" && choix.size > 0) await api.post(`/ag/${ag.id}/resolutions-types`, { codes: [...choix] });
      onSaved();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }

  return (
    <Modal open title={initial ? "Modifier l'assemblée" : "Nouvelle assemblée"} onClose={onClose}>
      <div className="space-y-3">
        {!initial && (
          <Select label="Date de l'assemblée" value={mode} onChange={(e) => setMode(e.target.value as "fixe" | "sondage")}>
            <option value="fixe">Date fixe</option>
            <option value="sondage">Sondage de dates (la date reste à fixer)</option>
          </Select>
        )}
        {(mode === "fixe" || (initial && !sondageOuvert)) ? (
          <div className="grid grid-cols-2 gap-3">
            <Input label="Date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
            <Input label="Heure (si déjà fixée)" type="time" value={heure} onChange={(e) => setHeure(e.target.value)} />
          </div>
        ) : (
          <p className="rounded-lg bg-indigo-50 px-3 py-2 text-xs text-indigo-800">
            Date à définir : elle sera fixée en validant un début du sondage. L'AG reste en « projet » ; vous la
            convoquerez ensuite.
          </p>
        )}
        {mode === "sondage" && !initial && (
          <div className="space-y-2 rounded-lg border border-slate-200 p-3">
            <p className="text-sm font-medium text-slate-600">Propositions de dates</p>
            <Input label="Date limite des réponses (date et heure)" type="datetime-local" value={dateLimite}
              onChange={(e) => setDateLimite(e.target.value)} />
            {propositions.map((p, i) => (
              <div key={i} className="grid grid-cols-[1.4fr_1fr_1fr_auto] items-end gap-2">
                <Input label="Jour" type="date" value={p.date} onChange={(e) => majPlage(i, { date: e.target.value })} />
                <Input label="Début" type="time" value={p.debut} onChange={(e) => majPlage(i, { debut: e.target.value })} />
                <Input label="Fin" type="time" value={p.fin} onChange={(e) => majPlage(i, { fin: e.target.value })} />
                <Button variant="ghost" className="px-2 py-1 text-xs text-red-600" disabled={propositions.length === 1}
                  onClick={() => setPropositions((ps) => ps.filter((_, j) => j !== i))}>✕</Button>
              </div>
            ))}
            <Button variant="secondary" className="px-2.5 py-1.5 text-xs"
              onClick={() => setPropositions((ps) => [...ps, { date: ps[0]?.date ?? "", debut: "16:00", fin: "19:00" }])}>
              + Proposition
            </Button>
            <Input label="Durée estimée de l'AG (minutes)" type="number" min={1} value={duree}
              onChange={(e) => setDuree(e.target.value)} />
            <p className="text-xs text-slate-500">
              Début et fin libres, à la minute (16h30-19h10). Une AG de la durée estimée doit tenir dans chaque
              plage : les copropriétaires indiqueront ensuite leurs intervalles de disponibilité.
            </p>
          </div>
        )}
        <Select label="Type" value={typeAg} onChange={(e) => setTypeAg(e.target.value)}>
          <option value="annuelle">AG annuelle</option>
          <option value="extraordinaire">AG extraordinaire</option>
          <option value="consultation_ecrite" disabled={petite === false}>Consultation écrite (unanimité)</option>
        </Select>
        {petite === false && (
          <p className="text-xs text-slate-500">
            La consultation écrite est réservée aux petites copropriétés (art. 41-8 et 41-12 de la loi du
            10 juillet 1965) : voir le détail du régime sur la page Comptes.
          </p>
        )}
        {typeAg === "consultation_ecrite" && (
          <p className="text-xs text-slate-500">
            Décisions à l'unanimité des voix de tous les copropriétaires. Le budget prévisionnel et
            l'approbation des comptes ne peuvent pas être décidés par consultation écrite.
          </p>
        )}
        {typeAg === "annuelle" && !initial && modele.length > 0 && (
          <div>
            <p className="mb-1 text-sm font-medium text-slate-600">Résolutions types à l'ordre du jour</p>
            <ListeModele modele={modele} choix={choix} onChange={setChoix} />
            <p className="mt-1 text-xs text-slate-500">Textes à compléter (« …… ») avant la convocation ; tout reste modifiable.</p>
          </div>
        )}
        <Select label="Statut" value={statut} onChange={(e) => setStatut(e.target.value)} disabled={mode === "sondage" && !initial}>
          <option value="projet">Projet</option>
          <option value="convoquee">Convoquée</option>
          <option value="terminee">Terminée</option>
        </Select>
        <p className="text-xs text-slate-500">
          Projet : en préparation (ordre du jour, sondage de dates). Convoquée : date fixée, réponses et pouvoirs attendus.
          Terminée : l'assemblée a eu lieu (votes, résultats, procès-verbal).
        </p>
        <Input label="Lieu" value={lieu} onChange={(e) => setLieu(e.target.value)} placeholder="Chez M. Durand" />
        {typeAg !== "consultation_ecrite" && (
          <Input label="Lien de visioconférence (facultatif : Teams, Zoom, Jitsi…)" value={lienVisio}
            onChange={(e) => setLienVisio(e.target.value)} placeholder="https://…" />
        )}
        <Input
          label="E-mail d'information automatique (jours avant l'AG : 0 = désactivé, sinon 21 à 90)"
          type="number"
          min={0}
          max={90}
          value={rappelJours}
          onChange={(e) => setRappelJours(e.target.value)}
        />
        <p className="text-xs text-slate-500">
          ⏰ Le serveur enverra un e-mail d'information <b>{rappelJours === "0" || !rappelJours ? "— désactivé" : `${rappelJours} jours avant`}</b> l'AG.
          Délai légal de convocation : 21 jours minimum (art. 9 du décret n° 67-223). Cet e-mail ne remplace
          pas la convocation régulière (lettre recommandée électronique par défaut, LRAR si le copropriétaire a
          demandé la voie postale, ou remise contre récépissé).
        </p>
        {mode === "sondage" && (
          <p className="text-xs text-slate-500">
            Les copropriétaires indiquent leurs disponibilités jusqu'à la date limite ; vous retenez ensuite un
            début, puis vous convoquez l'assemblée.
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save}>{initial ? "Enregistrer" : "Créer"}</Button>
        </div>
      </div>
    </Modal>
  );
}
