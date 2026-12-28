import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, uploadDocument } from "../api";
import { useUser } from "../auth";
import type { Document, Dossier, DossiersArbre } from "../types";
import { cheminDossier, fmtDate } from "../types";
import { Badge, Button, Card, Empty, Input, Modal, Select } from "../components/ui";
import { signalerErreur } from "../erreurs";

const CAT_LABELS: Record<string, string> = {
  contrat: "Contrat",
  assurance: "Assurance",
  facture: "Facture",
  devis: "Devis",
  diagnostic: "Diagnostic",
  pv: "PV d'AG",
  convocation: "Convocation",
  autre: "Autre",
};

type Selection = "tous" | "aucun" | number;

export default function Documents() {
  const { user } = useUser();
  const isSyndic = user?.role === "syndic";
  const [docs, setDocs] = useState<Document[]>([]);
  const [dossiers, setDossiers] = useState<Dossier[]>([]);
  const [sansDossier, setSansDossier] = useState(0);
  const [total, setTotal] = useState(0);
  const [selection, setSelection] = useState<Selection>("tous");
  const [recherche, setRecherche] = useState("");
  const [categorie, setCategorie] = useState("autre");
  const [libelle, setLibelle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [survol, setSurvol] = useState<number | "aucun" | null>(null);
  const [modalNom, setModalNom] = useState<{ mode: "creer" | "renommer"; nom: string } | null>(null);
  const [modalSuppr, setModalSuppr] = useState<Dossier | null>(null);
  const [modalDeplacer, setModalDeplacer] = useState<Document | null>(null);
  const [cibleDeplacer, setCibleDeplacer] = useState("");
  const [erreurModal, setErreurModal] = useState("");

  async function load() {
    const [arbre, liste] = await Promise.all([
      api.get<DossiersArbre>("/dossiers"),
      api.get<Document[]>("/documents"),
    ]);
    setDossiers(arbre.dossiers);
    setSansDossier(arbre.sans_dossier);
    setTotal(arbre.total);
    setDocs(liste);
  }
  useEffect(() => { load().catch(() => signalerErreur("Impossible de charger les documents")); }, []);

  const parId = useMemo(() => new Map(dossiers.map((d) => [d.id, d])), [dossiers]);
  const dossierCourant = typeof selection === "number" ? parId.get(selection) ?? null : null;
  const triParChemin = useMemo(
    () => [...dossiers].sort((a, b) => cheminDossier(a, dossiers).localeCompare(cheminDossier(b, dossiers))),
    [dossiers],
  );

  const enfantsDe = (parentId: number | null) =>
    dossiers
      .filter((d) => (d.parent_id ?? null) === parentId)
      .sort((a, b) => (a.ordre - b.ordre) || a.nom.localeCompare(b.nom));

  // Recherche : sur tous les dossiers (le chemin du dossier est affiché sur chaque résultat).
  const docsAffiches = useMemo(() => {
    const q = recherche.trim().toLowerCase();
    if (q) return docs.filter((d) => d.libelle.toLowerCase().includes(q));
    if (selection === "tous") return docs;
    if (selection === "aucun") return docs.filter((d) => d.dossier_id == null);
    return docs.filter((d) => d.dossier_id === selection);
  }, [docs, recherche, selection]);

  function cheminDe(d: Document): string {
    const dossier = d.dossier_id != null ? parId.get(d.dossier_id) : undefined;
    return dossier ? cheminDossier(dossier, dossiers) : "Sans dossier";
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError("");
    setInfo("");
    try {
      const doc: Document = await uploadDocument(categorie, libelle || file.name, file,
        typeof selection === "number" ? selection : null);
      if (doc.emplacement === "attente")
        setInfo("Le drive de la copropriété ne répond pas : le document est gardé sur le serveur et sera rangé sur le drive dès son retour.");
      setFile(null);
      setLibelle("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload échoué");
    } finally {
      setBusy(false);
    }
  }

  async function deplacer(ids: number[], dossierId: number | null) {
    setError("");
    try {
      await api.post("/documents/deplacer", { document_ids: ids, dossier_id: dossierId });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Déplacement impossible");
    }
  }

  async function validerNom() {
    if (!modalNom) return;
    const nom = modalNom.nom.trim();
    if (!nom) { setErreurModal("Le nom du dossier est obligatoire."); return; }
    setErreurModal("");
    try {
      if (modalNom.mode === "creer") {
        const cree = await api.post<Dossier>("/dossiers", { nom, parent_id: typeof selection === "number" ? selection : null });
        setSelection(cree.id);
      } else if (dossierCourant) {
        await api.patch<Dossier>(`/dossiers/${dossierCourant.id}`, { nom });
      }
      setModalNom(null);
      await load();
    } catch (err) {
      setErreurModal(err instanceof Error ? err.message : "Enregistrement impossible");
    }
  }

  async function supprimerDossier(option: "parent" | "divers" | null) {
    if (!modalSuppr) return;
    setErreurModal("");
    try {
      await api.del(`/dossiers/${modalSuppr.id}${option ? `?deplacer_vers=${option}` : ""}`);
      setModalSuppr(null);
      setSelection("tous");
      await load();
    } catch (err) {
      setErreurModal(err instanceof Error ? err.message : "Suppression impossible");
    }
  }

  // Fichier sur le drive : s'il est introuvable ou si le drive est éteint, on l'explique ici plutôt que
  // d'ouvrir une page d'erreur brute.
  async function telechargerDuDrive(d: Document) {
    setError("");
    try {
      const res = await fetch(`/api/documents/${d.id}/download`, { credentials: "include" });
      if (!res.ok) {
        const detail = await res.json().then((j) => j?.detail).catch(() => null);
        throw new Error(`${d.libelle} : ${typeof detail === "string" ? detail : "téléchargement impossible"}`);
      }
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = d.fichier.split("/").pop() || d.libelle;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Téléchargement impossible");
    }
  }

  function renderArbre(parentId: number | null, profondeur: number): ReactNode {
    return enfantsDe(parentId).map((d) => (
      <div key={d.id}>
        <div
          data-dossier-ligne={d.id}
          className={`flex items-center rounded-lg pr-1 ${selection === d.id ? "bg-indigo-50" : "hover:bg-slate-50"} ${survol === d.id ? "ring-2 ring-indigo-400" : ""}`}
          style={{ paddingLeft: 8 + profondeur * 14 }}
          onDragOver={(e) => { if (isSyndic) { e.preventDefault(); setSurvol(d.id); } }}
          onDragLeave={() => setSurvol((s) => (s === d.id ? null : s))}
          onDrop={(e) => {
            e.preventDefault();
            setSurvol(null);
            const id = Number(e.dataTransfer.getData("text/document-id"));
            if (id) deplacer([id], d.id);
          }}
        >
          <button
            type="button"
            data-dossier-id={d.id}
            onClick={() => { setSelection(d.id); setRecherche(""); }}
            className="flex min-w-0 flex-1 items-center gap-1.5 py-1.5 text-left text-sm"
          >
            <span className="min-w-0 flex-1 truncate text-slate-700">{d.nom}</span>
            <span className="shrink-0 rounded-full bg-slate-100 px-1.5 text-xs text-slate-600" data-nb-documents={d.nb_documents}>
              {d.nb_documents}
            </span>
          </button>
        </div>
        {renderArbre(d.id, profondeur + 1)}
      </div>
    ));
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-slate-800">Documents</h1>
          <p className="text-sm text-slate-500">
            Contrats, assurances, factures, devis, diagnostics, PV d'AG… rangés en dossiers.
          </p>
        </div>
        {isSyndic && (
          <a
            href={`/api/export/registre`}
            className="rounded-lg bg-white px-3 py-2 text-sm font-medium text-indigo-600 shadow-sm ring-1 ring-slate-200 hover:bg-indigo-50"
          >
            Export registre des copropriétés ↓
          </a>
        )}
      </div>

      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {info && <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">{info}</p>}

      {isSyndic && (
        <Card title={dossierCourant ? `Ajouter un document dans « ${cheminDossier(dossierCourant, dossiers)} »` : "Ajouter un document"}>
          <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
            <Select label="Catégorie" value={categorie} onChange={(e) => setCategorie(e.target.value)} className="w-44">
              {Object.entries(CAT_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
            <Input label="Libellé" value={libelle} onChange={(e) => setLibelle(e.target.value)} placeholder={file?.name ?? "Contrat assurance 2026"} className="min-w-56 flex-1" />
            <div className="w-full min-w-0 text-sm sm:w-auto sm:flex-1">
              <span className="mb-1 block font-medium text-slate-600">Fichier</span>
              <input
                id="document-fichier"
                type="file"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="sr-only"
              />
              <label
                htmlFor="document-fichier"
                className="flex w-full min-w-0 cursor-pointer items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50"
              >
                <span className="shrink-0 rounded-md bg-indigo-50 px-2 py-1 text-sm font-medium text-indigo-700">Choisir un fichier</span>
                <span className="min-w-0 flex-1 truncate" data-nom-fichier>{file?.name ?? "Aucun fichier choisi"}</span>
              </label>
            </div>
            <Button type="submit" disabled={busy || !file}>{busy ? "Envoi…" : "Uploader"}</Button>
          </form>
          {!dossierCourant && (
            <p className="mt-2 text-xs text-slate-500">
              Sans dossier sélectionné, le document est rangé dans le dossier par défaut de sa catégorie (PV → Assemblées, facture → Factures, devis → Devis…).
            </p>
          )}
        </Card>
      )}

      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        <aside className="w-full shrink-0 md:w-64" data-testid="arbre-dossiers">
          <div className="rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
            <button
              type="button"
              data-dossier="tous"
              onClick={() => { setSelection("tous"); setRecherche(""); }}
              className={`flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-sm ${selection === "tous" ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-700 hover:bg-slate-50"}`}
            >
              <span className="min-w-0 flex-1 truncate">Tous les documents</span>
              <span className="shrink-0 rounded-full bg-slate-100 px-1.5 text-xs text-slate-600" data-nb-documents={total}>{total}</span>
            </button>
            {sansDossier > 0 && (
              <div
                className={`flex items-center rounded-lg ${selection === "aucun" ? "bg-indigo-50" : "hover:bg-slate-50"} ${survol === "aucun" ? "ring-2 ring-indigo-400" : ""}`}
                onDragOver={(e) => { if (isSyndic) { e.preventDefault(); setSurvol("aucun"); } }}
                onDragLeave={() => setSurvol((s) => (s === "aucun" ? null : s))}
                onDrop={(e) => {
                  e.preventDefault();
                  setSurvol(null);
                  const id = Number(e.dataTransfer.getData("text/document-id"));
                  if (id) deplacer([id], null);
                }}
              >
                <button
                  type="button"
                  data-dossier="aucun"
                  onClick={() => { setSelection("aucun"); setRecherche(""); }}
                  className={`flex min-w-0 flex-1 items-center gap-1.5 px-2 py-1.5 text-left text-sm ${selection === "aucun" ? "font-medium text-indigo-700" : "text-slate-600"}`}
                >
                  <span className="min-w-0 flex-1 truncate">Sans dossier</span>
                  <span className="shrink-0 rounded-full bg-slate-100 px-1.5 text-xs text-slate-600" data-nb-documents={sansDossier}>{sansDossier}</span>
                </button>
              </div>
            )}
            {renderArbre(null, 0)}
            {isSyndic && (
              <div className="mt-2 flex flex-wrap gap-1 border-t border-slate-100 pt-2 text-xs">
                <button
                  type="button"
                  data-action="nouveau-dossier"
                  onClick={() => { setErreurModal(""); setModalNom({ mode: "creer", nom: "" }); }}
                  className="rounded-lg px-2 py-1 font-medium text-indigo-600 hover:bg-indigo-50"
                >
                  ＋ {dossierCourant ? "Sous-dossier" : "Nouveau dossier"}
                </button>
                {dossierCourant && (
                  <>
                    <button
                      type="button"
                      data-action="renommer"
                      onClick={() => { setErreurModal(""); setModalNom({ mode: "renommer", nom: dossierCourant.nom }); }}
                      className="rounded-lg px-2 py-1 font-medium text-slate-600 hover:bg-slate-100"
                    >
                      Renommer
                    </button>
                    <button
                      type="button"
                      data-action="supprimer"
                      onClick={() => { setErreurModal(""); setModalSuppr(dossierCourant); }}
                      className="rounded-lg px-2 py-1 font-medium text-red-600 hover:bg-red-50"
                    >
                      Supprimer
                    </button>
                  </>
                )}
              </div>
            )}
          </div>
        </aside>

        <section className="min-w-0 flex-1 space-y-3">
          <div className="flex flex-wrap items-end gap-2">
            <Input
              label="Rechercher"
              value={recherche}
              onChange={(e) => setRecherche(e.target.value)}
              placeholder="Rechercher dans tous les dossiers…"
              className="min-w-48 flex-1"
            />
            <p className="pb-2 text-sm text-slate-500">
              {recherche.trim()
                ? `${docsAffiches.length} résultat(s) dans tous les dossiers`
                : dossierCourant
                  ? `Dossier « ${cheminDossier(dossierCourant, dossiers)} » — ${docsAffiches.length} document(s)`
                  : selection === "aucun"
                    ? `Documents sans dossier — ${docsAffiches.length}`
                    : `Tous les documents — ${docsAffiches.length}`}
            </p>
          </div>

          {docsAffiches.length === 0 ? (
            <Empty text={recherche.trim() ? "Aucun document ne correspond à la recherche." : "Aucun document dans ce dossier."} />
          ) : (
            <ul className="space-y-2">
              {docsAffiches.map((d) => (
                <li
                  key={d.id}
                  data-doc-id={d.id}
                  draggable={isSyndic}
                  onDragStart={(e) => { e.dataTransfer.setData("text/document-id", String(d.id)); }}
                  className="flex flex-wrap items-start justify-between gap-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium text-slate-800">{d.libelle}</p>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2">
                      <Badge color="indigo">{CAT_LABELS[d.categorie] ?? d.categorie}</Badge>
                      <span className="text-xs text-slate-500">{fmtDate(d.date_ajout)}</span>
                      {d.emplacement === "drive" && <span title={d.fichier}><Badge color="green">Drive</Badge></span>}
                      {d.emplacement === "attente" && (
                        <span title="Le drive ne répondait pas au dépôt : le fichier est sur le serveur, il sera rangé sur le drive dès son retour.">
                          <Badge color="amber">En attente du drive</Badge>
                        </span>
                      )}
                      <span className="text-xs text-slate-500" data-chemin-dossier>{cheminDe(d)}</span>
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-1">
                    {d.emplacement === "drive" ? (
                      <button onClick={() => telechargerDuDrive(d)} title="Télécharger depuis le drive"
                        className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50">
                        ↓
                      </button>
                    ) : (
                      <a
                        href={`/api/documents/${d.id}/download`}
                        className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50"
                      >
                        ↓
                      </a>
                    )}
                    {isSyndic && (
                      <>
                        <button
                          type="button"
                          data-action="deplacer"
                          onClick={() => {
                            setCibleDeplacer(d.dossier_id != null ? String(d.dossier_id) : "");
                            setModalDeplacer(d);
                          }}
                          className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-100"
                        >
                          Déplacer vers…
                        </button>
                        <button
                          type="button"
                          data-action="supprimer-document"
                          onClick={async () => { await api.del(`/documents/${d.id}`); load(); }}
                          className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50"
                        >
                          ✕
                        </button>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <Modal open={modalNom !== null} title={modalNom?.mode === "creer" ? (dossierCourant ? "Nouveau sous-dossier" : "Nouveau dossier") : "Renommer le dossier"} onClose={() => setModalNom(null)}>
        <div className="space-y-3 text-sm">
          {modalNom?.mode === "creer" && (
            <p className="text-slate-600">
              {dossierCourant ? `Dans « ${cheminDossier(dossierCourant, dossiers)} ».` : "À la racine des documents."}
            </p>
          )}
          <Input
            label="Nom du dossier"
            value={modalNom?.nom ?? ""}
            onChange={(e) => setModalNom((m) => (m ? { ...m, nom: e.target.value } : m))}
            placeholder="Travaux 2026"
          />
          {erreurModal && <p className="rounded-lg bg-red-50 px-3 py-2 text-red-700">{erreurModal}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setModalNom(null)}>Annuler</Button>
            <Button type="button" onClick={validerNom}>{modalNom?.mode === "creer" ? "Créer" : "Renommer"}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={modalSuppr !== null} title="Supprimer le dossier" onClose={() => setModalSuppr(null)}>
        {modalSuppr && (
          <div className="space-y-3 text-sm">
            <p className="text-slate-700">
              Dossier <span className="font-medium">{modalSuppr.nom}</span> — {modalSuppr.nb_documents} document(s).
            </p>
            <p className="text-slate-500">
              Un dossier vide se supprime directement. S'il contient des documents ou des sous-dossiers,
              choisissez où déplacer son contenu.
            </p>
            {erreurModal && <p className="rounded-lg bg-red-50 px-3 py-2 text-red-700">{erreurModal}</p>}
            <div className="flex flex-wrap justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setModalSuppr(null)}>Annuler</Button>
              <button
                type="button"
                data-action="supprimer-vide"
                onClick={() => supprimerDossier(null)}
                className="rounded-lg px-3 py-2 text-sm font-medium text-red-600 ring-1 ring-red-200 hover:bg-red-50"
              >
                Supprimer
              </button>
              <button
                type="button"
                data-action="supprimer-parent"
                onClick={() => supprimerDossier("parent")}
                className="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50"
              >
                Déplacer vers le parent et supprimer
              </button>
              <button
                type="button"
                data-action="supprimer-divers"
                onClick={() => supprimerDossier("divers")}
                className="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50"
              >
                Déplacer vers Divers et supprimer
              </button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={modalDeplacer !== null} title="Déplacer vers…" onClose={() => setModalDeplacer(null)}>
        {modalDeplacer && (
          <div className="space-y-3 text-sm">
            <p className="text-slate-600">
              Document : <span className="font-medium text-slate-800">{modalDeplacer.libelle}</span>
            </p>
            <Select label="Dossier de destination" value={cibleDeplacer} onChange={(e) => setCibleDeplacer(e.target.value)}>
              <option value="">Sans dossier (racine)</option>
              {triParChemin.map((d) => (
                <option key={d.id} value={String(d.id)}>{cheminDossier(d, dossiers)}</option>
              ))}
            </Select>
            <div className="flex flex-wrap justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setModalDeplacer(null)}>Annuler</Button>
              <Button
                type="button"
                onClick={async () => {
                  await deplacer([modalDeplacer.id], cibleDeplacer === "" ? null : Number(cibleDeplacer));
                  setModalDeplacer(null);
                }}
              >
                Déplacer
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
