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
