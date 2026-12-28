import { useEffect, useRef, useState } from "react";
import { api, envoyerFormulaire } from "../api";
import { cheminDossier, fmtDateTime } from "../types";
import type { Document, Dossier } from "../types";
import { Badge, Button, Card, Empty, Input, Modal, Select } from "../components/ui";
import { useCles } from "../components/Cles";
import { signalerErreur } from "../erreurs";

/** Messages groupés du syndic aux copropriétaires : information par e-mail, un envoi par personne.
 *  Pièces jointes : fichiers téléversés depuis l'ordinateur et/ou documents déjà dans Documents. */

interface Personne { personne_id: number; nom: string }
interface Apercu {
  destinataires: { id: number; nom: string; email: boolean }[]; sans_email: string[]; cle_nom: string;
  exemple: { pour: string; sujet: string; corps: string } | null;
}
interface PieceResume { nom: string; taille: number; document_id: number | null }
interface Envoi {
  id: number; envoye_le: string; sujet: string; corps: string; cible: string; cle_nom: string;
  destinataires: string[]; nb_envoyes: number; erreurs: string[]; pieces_jointes: PieceResume[];
}
interface PieceJointe {
  cle: string;
  nom: string;
  taille: number | null;   // null : document de Documents dont la taille n'a pas été relevée
  fichier?: File;          // fichier téléversé depuis l'ordinateur
  document_id?: number;    // document déjà présent dans Documents
}

const MAX_PIECES = 10;
const MAX_TOTAL = 10 * 1024 * 1024;
// Extensions refusées côté écran pour un retour immédiat ; la liste du serveur (services/pieces_jointes.py) fait foi.
const EXT_REFUSEES = new Set(["exe", "com", "bat", "cmd", "msi", "msp", "scr", "pif", "cpl", "dll", "sys",
  "js", "jse", "mjs", "cjs", "vbs", "vbe", "wsf", "wsh", "hta", "jar", "ps1", "psm1", "psd1", "sh", "bash",
  "zsh", "ksh", "py", "pyw", "pl", "rb", "php", "asp", "aspx", "jsp", "cgi", "lnk", "reg", "scf", "inf",
  "gadget", "app", "apk", "dmg", "deb", "rpm", "run", "bin", "elf", "class"]);
const CAT_LABELS: Record<string, string> = {
  contrat: "Contrat", assurance: "Assurance", facture: "Facture", devis: "Devis",
  diagnostic: "Diagnostic", pv: "PV d'AG", convocation: "Convocation", autre: "Autre",
};

function fmtTaille(octets: number): string {
  if (octets < 1024) return `${octets} o`;
  if (octets < 1024 * 1024) return `${(octets / 1024).toFixed(1).replace(".", ",")} Ko`;
  return `${(octets / (1024 * 1024)).toFixed(1).replace(".", ",")} Mo`;
}

const normaliser = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const texteTaille = (p: PieceJointe) => (p.taille != null ? fmtTaille(p.taille) : "taille inconnue");

/** Nom du fichier joint pour un document de Documents : libellé + extension du fichier stocké. */
function nomDocument(d: Document): string {
  const base = (d.libelle || "document").trim() || "document";
  const point = (d.fichier || "").lastIndexOf(".");
  const ext = point > 0 ? d.fichier.slice(point) : "";
  return ext && !base.toLowerCase().endsWith(ext.toLowerCase()) ? base + ext : base;
}

export default function Messages() {
  const [cles] = useCles();
  const [personnes, setPersonnes] = useState<Personne[]>([]);
  const [historique, setHistorique] = useState<Envoi[]>([]);
  const [sujet, setSujet] = useState("");
  const [corps, setCorps] = useState("Bonjour {prenom},\n\n");
  const [cible, setCible] = useState("tous");
  const [cleId, setCleId] = useState("");
  const [ids, setIds] = useState<number[]>([]);
  const [apercu, setApercu] = useState<Apercu | null>(null);
  const [pieces, setPieces] = useState<PieceJointe[]>([]);
  const [enregistrerDocuments, setEnregistrerDocuments] = useState(false);
  const [modalDocs, setModalDocs] = useState(false);
  const [docs, setDocs] = useState<Document[]>([]);
  const [chargementDocs, setChargementDocs] = useState(false);
  const [rechercheDoc, setRechercheDoc] = useState("");
  const [catDoc, setCatDoc] = useState("");
  const [dossierDoc, setDossierDoc] = useState("");
  const [dossiers, setDossiers] = useState<Dossier[]>([]);
  const [choisis, setChoisis] = useState<number[]>([]);
  const fichierRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);

  const charger = () => { api.get<Envoi[]>("/messages").then(setHistorique).catch(() => signalerErreur("Impossible de charger l'historique des messages")); };
  useEffect(() => {
    charger();
    // Copropriétaires : la liste des présences d'AG n'est pas toujours là ; on part des lots.
    api.get<{ proprietaire_id: number | null; proprietaire_nom?: string }[]>("/lots").then((lots) => {
      const m = new Map<number, string>();
      lots.forEach((l) => { if (l.proprietaire_id != null) m.set(l.proprietaire_id, l.proprietaire_nom || `Compte #${l.proprietaire_id}`); });
      setPersonnes([...m.entries()].map(([personne_id, nom]) => ({ personne_id, nom })).sort((a, b) => a.nom.localeCompare(b.nom)));
    }).catch(() => signalerErreur("Impossible de charger les lots"));
  }, []);

  const totalPieces = pieces.reduce((s, p) => s + (p.taille ?? 0), 0);

  const corpsRequete = () => ({ sujet, corps, cible, cle_id: cible === "cle" && cleId ? Number(cleId) : null,
    ids: cible === "selection" ? ids : [] });

  function messageErreurTaille(total: number) {
    return `Les pièces jointes dépassent 10 Mo au total (${(total / (1024 * 1024)).toFixed(1).replace(".", ",")} Mo) : `
      + "retirez une pièce ou envoyez-les en plusieurs messages.";
  }

  function ajouterFichiers(liste: FileList | null) {
    if (!liste || liste.length === 0) return;
    setApercu(null); setError("");
    const nouveaux = [...pieces];
    let total = nouveaux.reduce((s, p) => s + (p.taille ?? 0), 0);
    for (const f of Array.from(liste)) {
      const ext = f.name.includes(".") ? f.name.split(".").pop()!.toLowerCase() : "";
      if (EXT_REFUSEES.has(ext)) {
        setError(`« ${f.name} » est un exécutable ou un script : ce type de fichier est refusé.`);
        continue;
      }
      if (nouveaux.length >= MAX_PIECES) {
        setError(`${MAX_PIECES} pièces jointes au plus par message.`);
        break;
      }
      if (total + f.size > MAX_TOTAL) { setError(messageErreurTaille(total + f.size)); break; }
      nouveaux.push({ cle: `f-${Date.now()}-${nouveaux.length}-${f.name}`, nom: f.name, taille: f.size, fichier: f });
      total += f.size;
    }
    setPieces(nouveaux);
  }

  async function ouvrirDocuments() {
    setModalDocs(true); setRechercheDoc(""); setCatDoc(""); setDossierDoc(""); setChoisis([]);
    setChargementDocs(true);
    api.get<{ dossiers: Dossier[] }>("/dossiers").then((r) => setDossiers(r.dossiers)).catch(() => signalerErreur("Impossible de charger les dossiers"));
    try { setDocs(await api.get<Document[]>("/documents")); }
    catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
    finally { setChargementDocs(false); }
  }

  const docsFiltres = docs.filter((d) =>
    (!catDoc || d.categorie === catDoc)
    && (!dossierDoc || (dossierDoc === "__aucun__"
      ? d.dossier_id == null : d.dossier_id === Number(dossierDoc)))
    && (!rechercheDoc.trim() || normaliser(d.libelle).includes(normaliser(rechercheDoc.trim()))));

  function ajouterDocuments() {
    setError("");
    const nouveaux = [...pieces];
    let total = nouveaux.reduce((s, p) => s + (p.taille ?? 0), 0);
    for (const id of choisis) {
      const d = docs.find((x) => x.id === id);
      if (!d || nouveaux.some((p) => p.document_id === id)) continue;
      if (nouveaux.length >= MAX_PIECES) { setError(`${MAX_PIECES} pièces jointes au plus par message.`); break; }
      const taille = d.taille ?? null;
      if (taille != null && total + taille > MAX_TOTAL) { setError(messageErreurTaille(total + taille)); break; }
      nouveaux.push({ cle: `d-${d.id}`, nom: nomDocument(d), taille, document_id: d.id });
      total += taille ?? 0;
    }
    setPieces(nouveaux); setModalDocs(false); setApercu(null);
  }

  function retirerPiece(cle: string) {
    setPieces((actuelles) => actuelles.filter((p) => p.cle !== cle));
    setApercu(null);
  }

  async function voir() {
    setError(""); setInfo("");
    try { setApercu(await api.post<Apercu>("/messages/apercu", corpsRequete())); }
    catch (e) { setError(e instanceof Error ? e.message : "Erreur"); }
  }
  async function envoyer() {
    if (!apercu) return;
    const n = apercu.destinataires.filter((d) => d.email).length;
    if (!confirm(`Envoyer ce message à ${n} copropriétaire(s) ?`)) return;
    setBusy(true); setError("");
    try {
      // Formulaire multipart : le serveur accepte aussi le JSON, mais les pièces jointes passent par là.
      const form = new FormData();
      form.append("sujet", sujet);
      form.append("corps", corps);
      form.append("cible", cible);
      if (cible === "cle" && cleId) form.append("cle_id", cleId);
      if (cible === "selection") ids.forEach((id) => form.append("ids", String(id)));
      pieces.forEach((p) => {
        if (p.fichier) form.append("fichiers", p.fichier);
        else if (p.document_id != null) form.append("document_ids", String(p.document_id));
      });
      if (enregistrerDocuments && pieces.some((p) => p.fichier)) form.append("enregistrer_documents", "1");
      const r = await envoyerFormulaire<{ nb_envoyes: number; erreurs: string[] }>("/messages", form);
      setInfo(`${r.nb_envoyes} message(s) envoyé(s)` + (r.erreurs.length ? ` ; échec pour : ${r.erreurs.join(" ; ")}` : "."));
      setApercu(null); setSujet(""); setCorps("Bonjour {prenom},\n\n");
      setPieces([]); setEnregistrerDocuments(false); charger();
    } catch (e) { setError(e instanceof Error ? e.message : "Erreur"); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-800">Messages aux copropriétaires</h1>
        <p className="text-sm text-slate-500">
          Information par e-mail (travaux, coupure, rappel…), un envoi par personne : personne ne voit l'adresse des autres.
          Une convocation ou une notification officielle passe par lettre recommandée.
        </p>
      </div>
      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {info && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{info}</p>}

      <Card title="Nouveau message">
        <div className="space-y-3 text-sm">
          <div className="grid gap-3 sm:grid-cols-2">
            <Select label="Destinataires" value={cible} onChange={(e) => { setCible(e.target.value); setApercu(null); }}>
              <option value="tous">Tous les copropriétaires</option>
              {cles.length > 0 && <option value="cle">Les copropriétaires d'une clé de répartition</option>}
              <option value="selection">Une sélection</option>
            </Select>
            {cible === "cle" && (
              <Select label="Clé" value={cleId} onChange={(e) => { setCleId(e.target.value); setApercu(null); }}>
                <option value="">— Choisir —</option>
                {cles.map((c) => <option key={c.id} value={c.id}>{c.nom}</option>)}
              </Select>
            )}
          </div>
          {cible === "selection" && (
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {personnes.map((p) => (
                <label key={p.personne_id} className="flex items-center gap-1.5 text-slate-700">
                  <input type="checkbox" checked={ids.includes(p.personne_id)}
                    onChange={(e) => { setApercu(null); setIds(e.target.checked ? [...ids, p.personne_id] : ids.filter((x) => x !== p.personne_id)); }} />
                  {p.nom}
                </label>
              ))}
            </div>
          )}
          <Input label="Sujet" value={sujet} onChange={(e) => { setSujet(e.target.value); setApercu(null); }} />
          <label className="block">
            <span className="mb-1 block font-medium text-slate-600">Message</span>
            <textarea value={corps} rows={8} onChange={(e) => { setCorps(e.target.value); setApercu(null); }}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
          </label>
          <p className="text-xs text-slate-500">
            Remplacés pour chacun : <code>{"{prenom}"}</code>, <code>{"{nom}"}</code>, <code>{"{lots}"}</code>. Un pied rappelle
            qu'il s'agit d'une information.
          </p>

          <div className="space-y-2 rounded-lg border border-slate-200 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-slate-600">Pièces jointes</span>
              <div className="flex flex-wrap items-center gap-2">
                <input ref={fichierRef} type="file" multiple className="hidden" data-testid="input-fichiers"
                  onChange={(e) => { ajouterFichiers(e.target.files); e.target.value = ""; }} />
                <Button type="button" variant="secondary" onClick={() => fichierRef.current?.click()}>
                  Joindre un fichier
                </Button>
                <Button type="button" variant="secondary" onClick={ouvrirDocuments}>
                  Choisir dans Documents
                </Button>
              </div>
            </div>
            <p className="text-xs text-slate-500">
              {MAX_PIECES} pièces au plus, 10 Mo au total par message. Les exécutables et scripts
              (exe, bat, cmd, js, vbs, msi, scr, ps1, sh, jar…) sont refusés.
            </p>
            {pieces.length > 0 && (
              <>
                <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                  {pieces.map((p) => (
                    <li key={p.cle} className="flex items-center justify-between gap-2 px-3 py-2" data-piece={p.nom}>
                      <span className="min-w-0 truncate text-slate-700">{p.nom}</span>
                      <span className="flex shrink-0 items-center gap-2 text-xs text-slate-500">
                        {p.document_id != null && <Badge color="indigo">Documents</Badge>}
                        {texteTaille(p)}
                        <button type="button" onClick={() => retirerPiece(p.cle)} title={`Retirer ${p.nom}`}
                          aria-label={`Retirer ${p.nom}`}
                          className="rounded px-1.5 py-0.5 font-medium text-red-600 hover:bg-red-50">✕</button>
                      </span>
                    </li>
                  ))}
                </ul>
                <p className="text-xs text-slate-600">
                  {pieces.length} pièce(s) jointe(s) — {fmtTaille(totalPieces)} sur 10 Mo au maximum.
                </p>
              </>
            )}
            {pieces.some((p) => p.fichier) && (
              <label className="flex items-center gap-2 text-slate-700">
                <input type="checkbox" checked={enregistrerDocuments}
                  onChange={(e) => setEnregistrerDocuments(e.target.checked)} />
                Enregistrer aussi dans Documents
                <span className="text-xs text-slate-500">
                  (les fichiers téléversés sont ajoutés à Documents : pdf, images, Office, OpenDocument)
                </span>
              </label>
            )}
          </div>

          {apercu && (
            <div className="space-y-2 rounded-lg border border-slate-200 p-3">
              <p className="text-xs text-slate-600">
                {apercu.destinataires.filter((d) => d.email).length} destinataire(s) :{" "}
                {apercu.destinataires.filter((d) => d.email).map((d) => d.nom).join(", ")}
              </p>
              {apercu.sans_email.length > 0 && (
                <p className="text-xs text-amber-700">Sans adresse e-mail (non prévenus) : {apercu.sans_email.join(", ")}</p>
              )}
              {pieces.length > 0 && (
                <p className="text-xs text-slate-600">
                  Pièces jointes ({pieces.length}) : {pieces.map((p) => `${p.nom} (${texteTaille(p)})`).join(", ")}
                </p>
              )}
              {apercu.exemple && (
                <div className="rounded bg-slate-50 p-2 text-xs text-slate-700">
                  <p className="mb-1 text-slate-500">Exemple, pour {apercu.exemple.pour} :</p>
                  <p className="font-semibold">{apercu.exemple.sujet}</p>
                  <pre className="whitespace-pre-wrap font-sans">{apercu.exemple.corps}</pre>
                </div>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={voir} disabled={!sujet.trim() || !corps.trim()}>Aperçu</Button>
            <Button onClick={envoyer} disabled={!apercu || busy || !apercu.destinataires.some((d) => d.email)}>
              {busy ? "Enregistrement…" : "Envoyer"}
            </Button>
          </div>
        </div>
      </Card>

      <Card title="Messages envoyés">
        {historique.length === 0 ? <Empty text="Aucun message envoyé." /> : (
          <ul className="divide-y divide-slate-100 text-sm">
            {historique.map((m) => (
              <li key={m.id} className="space-y-1 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-slate-500">{fmtDateTime(m.envoye_le)}</span>
                  <span className="font-medium text-slate-800">{m.sujet}</span>
                  <Badge color="slate">{m.cible === "cle" ? `clé ${m.cle_nom}` : m.cible === "selection" ? "sélection" : "tous"}</Badge>
                  <Badge color={m.erreurs.length ? "amber" : "green"}>{m.nb_envoyes} envoyé(s){m.erreurs.length ? `, ${m.erreurs.length} échec(s)` : ""}</Badge>
                </div>
                <p className="text-xs text-slate-500">À : {m.destinataires.join(", ")}</p>
                {m.pieces_jointes?.length > 0 && (
                  <p className="text-xs text-slate-500">
                    Pièces jointes : {m.pieces_jointes.map((p) => `${p.nom} (${fmtTaille(p.taille)})`).join(", ")}
                  </p>
                )}
                {m.erreurs.length > 0 && <p className="text-xs text-amber-700">{m.erreurs.join(" ; ")}</p>}
                <details className="text-xs text-slate-600"><summary className="cursor-pointer">Message</summary>
                  <pre className="mt-1 whitespace-pre-wrap font-sans">{m.corps}</pre></details>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Modal open={modalDocs} title="Choisir dans Documents" onClose={() => setModalDocs(false)} wide>
        <div className="space-y-3 text-sm">
          <div className="flex flex-wrap gap-2">
            <Input label="Rechercher" value={rechercheDoc} onChange={(e) => setRechercheDoc(e.target.value)}
              placeholder="Nom du document" className="min-w-48 flex-1" />
            <Select label="Catégorie" value={catDoc} onChange={(e) => setCatDoc(e.target.value)} className="w-44">
              <option value="">Toutes</option>
              {Object.entries(CAT_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
            <Select label="Dossier" value={dossierDoc} onChange={(e) => setDossierDoc(e.target.value)} className="w-56">
              <option value="">Tous les dossiers</option>
              <option value="__aucun__">Sans dossier</option>
              {[...dossiers].sort((a, b) => cheminDossier(a, dossiers).localeCompare(cheminDossier(b, dossiers)))
                .map((d) => <option key={d.id} value={String(d.id)}>{cheminDossier(d, dossiers)}</option>)}
            </Select>
          </div>
          {chargementDocs ? <p className="text-slate-500">Chargement…</p> : docsFiltres.length === 0 ? (
            <Empty text="Aucun document dans cette copropriété." />
          ) : (
            <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
              {docsFiltres.map((d) => {
                const deja = pieces.some((p) => p.document_id === d.id);
                return (
                  <li key={d.id}>
                    <label className={`flex items-center gap-2 px-3 py-2 ${deja ? "opacity-50" : "cursor-pointer hover:bg-slate-50"}`}>
                      <input type="checkbox" disabled={deja} checked={deja || choisis.includes(d.id)}
                        onChange={(e) => setChoisis(e.target.checked ? [...choisis, d.id] : choisis.filter((x) => x !== d.id))} />
                      <span className="min-w-0 flex-1 truncate text-slate-800">{nomDocument(d)}</span>
                      <Badge color="indigo">{CAT_LABELS[d.categorie] ?? d.categorie}</Badge>
                      <span className="shrink-0 text-xs text-slate-500">{d.taille != null ? fmtTaille(d.taille) : "—"}</span>
                      {deja && <span className="shrink-0 text-xs text-slate-500">déjà joint</span>}
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-slate-500">{choisis.length} sélectionné(s)</span>
            <div className="flex gap-2">
              <Button type="button" variant="secondary" onClick={() => setModalDocs(false)}>Annuler</Button>
              <Button type="button" onClick={ajouterDocuments} disabled={choisis.length === 0}>Ajouter</Button>
            </div>
          </div>
        </div>
      </Modal>
    </div>
  );
}
