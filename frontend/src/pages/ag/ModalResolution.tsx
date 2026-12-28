import { Suspense, lazy, useEffect, useState } from "react";
import { api } from "../../api";
import { Button, Input, Modal, Select } from "../../components/ui";
import type { Exercice, Majorite, Resolution } from "../../types";
import { useCles } from "../../components/Cles";
import { useMandats } from "../../components/Mandats";
import { HORS_CONSULTATION, NATURES } from "./etapes";
// Éditeur Tiptap (gros morceau) : chargé à la demande, à l'ouverture de la modale (lot G, tâche 163).
const EditeurTexteRiche = lazy(() => import("../../components/EditeurTexteRiche")
  .then((m) => ({ default: m.EditeurTexteRiche })));
import { signalerErreur } from "../../erreurs";

export default function ResolutionModal({ agId, initial, majorites, consultation, onClose, onSaved, onError }: {
  agId: number; initial?: Resolution; majorites: Record<string, Majorite>; consultation: boolean;
  onClose: () => void; onSaved: () => void; onError: (e: string) => void;
}) {
  const [numero, setNumero] = useState(initial ? String(initial.numero) : "1");
  const [libelle, setLibelle] = useState(initial?.libelle ?? "");
  const [texte, setTexte] = useState(initial?.texte ?? "");
  // Consultation écrite : unanimité imposée (art. 41-12).
  const [majorite, setMajorite] = useState(initial?.majorite ?? (consultation ? "unanimite" : "art24"));
  const [nature, setNature] = useState(initial?.nature ?? "autre");
  // Approbation des comptes : l'exercice approuvé (reporté sur l'exercice si la résolution est adoptée).
  const [exercices, setExercices] = useState<Exercice[]>([]);
  const [exerciceId, setExerciceId] = useState(initial?.exercice_id != null ? String(initial.exercice_id) : "");
  const [cles] = useCles();
  const [cleId, setCleId] = useState(initial?.cle_id != null ? String(initial.cle_id) : "");
  const [effacerVotes, setEffacerVotes] = useState(false);
  const [mandats] = useMandats();
  const [mandatMois, setMandatMois] = useState(initial?.mandat_mois != null ? String(initial.mandat_mois) : "36");
  const [mandatIds, setMandatIds] = useState<number[]>(initial?.mandat_personnes ?? []);
  const estMandat = nature === "syndic" || nature === "conseil";
  useEffect(() => {
    api.get<Exercice[]>("/exercices").then(setExercices).catch(() => signalerErreur("Impossible de charger les exercices"));
  }, []);
  async function save() {
    try {
      const corps = {
        numero: Number(numero), libelle, texte, majorite, nature,
        exercice_id: nature === "approbation_comptes" && exerciceId ? Number(exerciceId) : null,
        cle_id: nature === "autre" && cleId ? Number(cleId) : null,
        mandat_mois: estMandat && mandatMois ? Number(mandatMois) : null,
        mandat_personnes: estMandat && mandatIds.length ? mandatIds : null,
      };
      if (initial) await api.put(`/resolutions/${initial.id}${effacerVotes ? "?effacer_votes=true" : ""}`, corps);
      else await api.post(`/ag/${agId}/resolutions`, corps);
      onSaved();
    } catch (e) { onError(e instanceof Error ? e.message : "Erreur"); }
  }
  return (
    <Modal open title={initial ? `Modifier la résolution n° ${initial.numero}` : "Nouvelle résolution"} onClose={onClose}>
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-3">
          <Input label="N°" type="number" value={numero} onChange={(e) => setNumero(e.target.value)} />
          <Select label="Majorité requise" value={majorite} onChange={(e) => setMajorite(e.target.value)} className="col-span-2"
            disabled={consultation}>
            {Object.entries(majorites).map(([k, m]) => (
              <option key={k} value={k}>{m.label}</option>
            ))}
          </Select>
        </div>
        <Select label="Objet" value={nature} onChange={(e) => setNature(e.target.value)}>
          {Object.entries(NATURES).map(([k, l]) => (
            <option key={k} value={k} disabled={consultation && HORS_CONSULTATION.includes(k)}>{l}</option>
          ))}
        </Select>
        {nature === "approbation_comptes" && (
          <Select label="Exercice dont les comptes sont approuvés" value={exerciceId}
            onChange={(e) => setExerciceId(e.target.value)}>
            <option value="">— choisir —</option>
            {exercices.map((e) => (
              <option key={e.id} value={e.id}>{e.annee}{e.comptes_approuves_le ? " (déjà approuvés)" : ""}</option>
            ))}
          </Select>
        )}
        {estMandat && (
          <div className="space-y-2 rounded-lg border border-slate-200 p-2">
            <Input label="Durée du mandat (mois, 36 au plus)" type="number" min={1} max={36} value={mandatMois}
              onChange={(e) => setMandatMois(e.target.value)} />
            <span className="block text-sm font-medium text-slate-600">{nature === "syndic" ? "Syndic désigné" : "Membres élus"}</span>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
              {(mandats?.personnes ?? []).map((p) => (
                <label key={p.id} className="flex items-center gap-1.5 text-slate-700">
                  <input type={nature === "syndic" ? "radio" : "checkbox"} name="resolution-mandat" checked={mandatIds.includes(p.id)}
                    onChange={(e) => setMandatIds(nature === "syndic" ? (e.target.checked ? [p.id] : [])
                      : e.target.checked ? [...mandatIds, p.id] : mandatIds.filter((x) => x !== p.id))} />
                  {p.nom}
                </label>
              ))}
            </div>
            <p className="text-xs text-slate-500">
              Adoptée, la résolution enregistre le mandat à partir du jour de l'AG (carte « Syndic et conseil syndical »).
              Sans durée ou sans personne, rien n'est enregistré.
            </p>
          </div>
        )}
        {nature === "autre" && cles.length > 0 && (
          <Select label="Votants" value={cleId} onChange={(e) => setCleId(e.target.value)}>
            <option value="">Tous les copropriétaires (tantièmes généraux)</option>
            {cles.map((c) => <option key={c.id} value={c.id}>Seuls les lots de la clé « {c.nom} » (ses millièmes)</option>)}
          </Select>
        )}
        {nature === "autre" && cleId && (
          <p className="text-xs text-slate-500">
            Dépenses d'une partie de l'immeuble ou d'un équipement : si le règlement de copropriété le prévoit, seuls les
            copropriétaires qui y participent votent, avec leurs millièmes de la clé (loi du 10 juillet 1965, art. 24,
            dernier alinéa).
          </p>
        )}
        {consultation && (
          <p className="text-xs text-slate-500">
            Consultation écrite : unanimité de tous les copropriétaires ; le budget prévisionnel et
            l'approbation des comptes exigent une assemblée générale (art. 41-12).
          </p>
        )}
        <Input label="Libellé" value={libelle} onChange={(e) => setLibelle(e.target.value)} placeholder="Approbation des comptes de l'exercice précédent" />
        <div className="block text-sm">
          <span className="mb-1 block font-medium text-slate-600">Texte détaillé (optionnel)</span>
          <Suspense fallback={<p className="text-xs text-slate-500">Chargement de l'éditeur…</p>}>
            <EditeurTexteRiche value={texte} onChange={setTexte} label="Texte détaillé de la résolution" />
          </Suspense>
        </div>
        {majorite && majorites[majorite] && (
          <p className="text-xs text-slate-500">{majorites[majorite].description}</p>
        )}
        {initial && initial.statut !== "a_voter" && (
          <p className="rounded bg-amber-50 px-2 py-1 text-xs text-amber-800">
            Résolution déjà votée : corriger le libellé ou le texte garde le résultat ; changer l'objet, l'exercice, la
            majorité ou la clé l'efface (à recalculer) et retire une approbation des comptes qu'elle avait reportée. Les
            votes saisis sont gardés et comptent au recalcul, sauf si vous cochez la case ci-dessous.
          </p>
        )}
        {initial && (
          <label className="flex items-center gap-2 text-xs text-slate-700">
            <input type="checkbox" checked={effacerVotes} onChange={(e) => setEffacerVotes(e.target.checked)} />
            Effacer aussi les votes saisis (en séance et par correspondance) : ils seront à ressaisir.
          </label>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Annuler</Button>
          <Button onClick={save}>{initial ? "Enregistrer" : "Ajouter"}</Button>
        </div>
      </div>
    </Modal>
  );
}
