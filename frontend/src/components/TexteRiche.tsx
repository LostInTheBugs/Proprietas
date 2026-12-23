import { useRef } from "react";
import { EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";

/**
 * Texte détaillé d'une résolution : sous-ensemble HTML limité (p, br, strong, em, u, ul, ol, li, h3),
 * nettoyé par le backend (services/texte_riche.py). Ici on ne fait que l'afficher.
 */
export function TexteRiche({ html, className = "" }: { html: string; className?: string }) {
  if (!html) return null;
  return <div className={`texte-riche ${className}`} dangerouslySetInnerHTML={{ __html: html }} />;
}

// Éditeur Tiptap (MIT) : barre d'outils limitée aux besoins des résolutions — gras, italique,
// souligné, listes à puces et numérotées, titre (niveau 3 seulement), paragraphe, retour à la ligne,
// tableaux simples. Tout le reste est désactivé : ni image, ni couleur, ni lien, ni titre 1/2,
// ni fusion de cellules, ni redimensionnement des colonnes.
// La fusion (mergeCells/splitCell/mergeOrSplit) est neutralisée dans les commandes de l'extension.
const TableSansFusion = Table.extend({
  addCommands() {
    return {
      ...this.parent?.(),
      mergeCells: () => () => false,
      splitCell: () => () => false,
      mergeOrSplit: () => () => false,
    } as any;
  },
});

const SPAN_MAX = 12;

/** colspan/rowspan : seul un entier de 1 à 12 compte, toute autre valeur vaut 1. */
function valeurSpan(valeur: string | null): number {
  if (valeur === null) return 1;
  const texte = valeur.trim();
  if (!/^[0-9]+$/.test(texte)) return 1;
  const nombre = parseInt(texte, 10);
  return nombre >= 1 && nombre <= SPAN_MAX ? nombre : 1;
}

/** Défusionne un tableau collé (Excel, Word, page web) selon la même règle que le backend
 * (services/texte_riche.py) : chaque cellule fusionnée garde son contenu dans la cellule
 * d'origine, les autres cases deviennent des cellules vides, puis les lignes sont complétées
 * jusqu'au nombre maximal de colonnes. */
function defusionnerTable(table: HTMLTableElement): void {
  const lignes = Array.from(table.rows);
  if (lignes.length === 0) return;
  const grille = new Map<string, HTMLTableCellElement>();
  let derniereLigne = lignes.length - 1;
  let derniereColonne = -1;
  lignes.forEach((ligne, i) => {
    let colonne = 0;
    Array.from(ligne.cells).forEach((cellule) => {
      while (grille.has(`${i}:${colonne}`)) colonne += 1;
      const cs = valeurSpan(cellule.getAttribute("colspan"));
      const rs = valeurSpan(cellule.getAttribute("rowspan"));
      for (let dr = 0; dr < rs; dr += 1) {
        for (let dc = 0; dc < cs; dc += 1) {
          const cle = `${i + dr}:${colonne + dc}`;
          if (dr === 0 && dc === 0) {
            grille.set(cle, cellule);
            cellule.removeAttribute("colspan");
            cellule.removeAttribute("rowspan");
          } else {
            grille.set(cle, document.createElement(cellule.tagName.toLowerCase()) as HTMLTableCellElement);
          }
          derniereLigne = Math.max(derniereLigne, i + dr);
          derniereColonne = Math.max(derniereColonne, colonne + dc);
        }
      }
      colonne += cs;
    });
  });
  if (derniereColonne < 0) return;
  const nbColonnes = derniereColonne + 1;
  while (lignes.length <= derniereLigne) {
    const ligne = document.createElement("tr");
    const parent = lignes[lignes.length - 1].parentElement;
    if (parent && parent.tagName === "TBODY") parent.appendChild(ligne);
    else table.appendChild(ligne);
    lignes.push(ligne);
  }
  lignes.forEach((ligne, i) => {
    const presentes: (HTMLTableCellElement | undefined)[] = [];
    for (let c = 0; c < nbColonnes; c += 1) presentes.push(grille.get(`${i}:${c}`));
    const occupees = presentes.filter((c): c is HTMLTableCellElement => c !== undefined);
    const typeVide = occupees.length > 0 && occupees.every((c) => c.tagName === "TH") ? "th" : "td";
    ligne.replaceChildren(...presentes.map((c) => c ?? document.createElement(typeVide)));
  });
}

function defusionnerTableaux(html: string): string {
  if (!/<table/i.test(html)) return html;
  const doc = new DOMParser().parseFromString(html, "text/html");
  const tables = Array.from(doc.querySelectorAll("table")).filter(
    (table) => table.parentElement?.closest("table") === null,
  );
  tables.forEach((table) => defusionnerTable(table));
  return doc.body.innerHTML;
}

const EXTENSIONS = [
  StarterKit.configure({
    heading: { levels: [3] },
    blockquote: false,
    code: false,
    codeBlock: false,
    horizontalRule: false,
    strike: false,
    link: false,
    trailingNode: false,
  }),
  TableSansFusion.configure({ resizable: false, lastColumnResizable: false }),
  TableRow,
  TableHeader,
  TableCell,
];

function BoutonOutil({ actif, titre, attribut, onClick, children }: {
  actif: boolean; titre: string; attribut: string; onClick: () => void; children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      title={titre}
      aria-label={titre}
      aria-pressed={actif}
      data-outil={attribut}
      // Le mousedown ne doit pas voler la sélection dans l'éditeur.
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      className={`rounded px-2 py-1 text-xs font-medium ${
        actif ? "bg-indigo-100 text-indigo-800" : "text-slate-600 hover:bg-slate-100"
      }`}
    >
      {children}
    </button>
  );
}

/** Éditeur visuel simple du texte détaillé (valeur = HTML nettoyé). */
export function EditeurTexteRiche({ value, onChange, label = "Texte détaillé" }: {
  value: string; onChange: (html: string) => void; label?: string;
}) {
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const editor = useEditor({
    extensions: EXTENSIONS,
    content: value || "",
    shouldRerenderOnTransaction: true,
    editorProps: {
      attributes: {
        class: "texte-riche min-h-[5.5rem] px-3 py-2 text-sm focus:outline-none",
        "aria-label": label,
        role: "textbox",
        "aria-multiline": "true",
      },
      // La fusion est désactivée : un tableau collé est défusionné dès le collage, pour que
      // l'écran montre exactement ce qui sera enregistré (même règle que le backend).
      transformPastedHTML: (html) => defusionnerTableaux(html),
    },
    onUpdate: ({ editor }) => onChangeRef.current(editor.getHTML()),
  });

  return (
    <div className="rounded-lg border border-slate-300 focus-within:border-indigo-500 focus-within:ring-1 focus-within:ring-indigo-500"
         data-editeur-texte-riche>
      <div role="toolbar" aria-label="Mise en forme" data-barre-outils
           className="flex flex-wrap items-center gap-1 border-b border-slate-200 px-1.5 py-1">
        {editor && (
          <>
            <BoutonOutil actif={editor.isActive("bold")} titre="Gras" attribut="gras"
              onClick={() => editor.chain().focus().toggleBold().run()}>
              <b>G</b>
            </BoutonOutil>
            <BoutonOutil actif={editor.isActive("italic")} titre="Italique" attribut="italique"
              onClick={() => editor.chain().focus().toggleItalic().run()}>
              <i>I</i>
            </BoutonOutil>
            <BoutonOutil actif={editor.isActive("underline")} titre="Souligné" attribut="souligne"
              onClick={() => editor.chain().focus().toggleUnderline().run()}>
              <u>S</u>
            </BoutonOutil>
            <span className="mx-1 h-4 w-px bg-slate-200" />
            <BoutonOutil actif={editor.isActive("heading", { level: 3 })} titre="Titre" attribut="titre"
              onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}>
              Titre
            </BoutonOutil>
            <BoutonOutil actif={editor.isActive("paragraph")} titre="Paragraphe" attribut="paragraphe"
              onClick={() => editor.chain().focus().setParagraph().run()}>
              ¶ Paragraphe
            </BoutonOutil>
            <span className="mx-1 h-4 w-px bg-slate-200" />
            <BoutonOutil actif={editor.isActive("bulletList")} titre="Liste à puces" attribut="liste-puces"
              onClick={() => editor.chain().focus().toggleBulletList().run()}>
              • Liste
            </BoutonOutil>
            <BoutonOutil actif={editor.isActive("orderedList")} titre="Liste numérotée" attribut="liste-numerotee"
              onClick={() => editor.chain().focus().toggleOrderedList().run()}>
              1. Liste
            </BoutonOutil>
            <BoutonOutil actif={false} titre="Retour à la ligne" attribut="retour-ligne"
              onClick={() => editor.chain().focus().setHardBreak().run()}>
              ↵ Ligne
            </BoutonOutil>
            <span className="mx-1 h-4 w-px bg-slate-200" />
            <BoutonOutil actif={editor.isActive("table")} titre="Insérer un tableau 3×3 avec ligne d'en-tête"
              attribut="tableau"
              onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}>
              Tableau
            </BoutonOutil>
            {editor.isActive("table") && (
              <>
                <BoutonOutil actif={false} titre="Ajouter une ligne" attribut="tableau-ajouter-ligne"
                  onClick={() => editor.chain().focus().addRowAfter().run()}>
                  + Ligne
                </BoutonOutil>
                <BoutonOutil actif={false} titre="Supprimer la ligne" attribut="tableau-supprimer-ligne"
                  onClick={() => editor.chain().focus().deleteRow().run()}>
                  − Ligne
                </BoutonOutil>
                <BoutonOutil actif={false} titre="Ajouter une colonne" attribut="tableau-ajouter-colonne"
                  onClick={() => editor.chain().focus().addColumnAfter().run()}>
                  + Colonne
                </BoutonOutil>
                <BoutonOutil actif={false} titre="Supprimer la colonne" attribut="tableau-supprimer-colonne"
                  onClick={() => editor.chain().focus().deleteColumn().run()}>
                  − Colonne
                </BoutonOutil>
                <BoutonOutil actif={editor.isActive("tableHeader")} titre="Basculer la ligne d'en-tête"
                  attribut="tableau-entete"
                  onClick={() => editor.chain().focus().toggleHeaderRow().run()}>
                  En-tête
                </BoutonOutil>
                <BoutonOutil actif={false} titre="Supprimer le tableau" attribut="tableau-supprimer"
                  onClick={() => editor.chain().focus().deleteTable().run()}>
                  Suppr. tableau
                </BoutonOutil>
              </>
            )}
          </>
        )}
      </div>
      <EditorContent editor={editor} />
    </div>
  );
}
