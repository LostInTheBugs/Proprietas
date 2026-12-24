import type { AppelLot } from "./types";

/** Un ensemble de lots (lot principal + annexes, services/ensembles.py) sur les parts d'un appel. */
export interface GroupeAppel {
  cle: number;             // id du lot principal, ou du lot seul
  libelle: string;         // « Lot 10 » ou « Lot 10 (+ 3, 5) »
  proprietaire: string;    // nom du propriétaire de l'ensemble (celui du lot principal)
  parts: AppelLot[];
  charges: number;
  fonds: number;
  total: number;           // charges + fonds de travaux, au centime près
}

/** Somme en centimes entiers puis retour en euros : les tuiles additionnent exactement les parts. */
export function sommeCentimes(valeurs: number[]): number {
  return valeurs.reduce((s, v) => s + Math.round((Number(v) || 0) * 100), 0) / 100;
}

function trierNumeros(a: string, b: string): number {
  const na = Number(a);
  const nb = Number(b);
  if (a.trim() !== "" && b.trim() !== "" && Number.isFinite(na) && Number.isFinite(nb)) return na - nb;
  return a.localeCompare(b, "fr", { numeric: true });
}

function cleDe(p: AppelLot): number {
  return p.lot_principal_id ?? p.lot_id;
}

/** Regroupe les parts d'un appel par ensemble, dans l'ordre où les ensembles apparaissent. */
export function grouperParts(parts: AppelLot[]): GroupeAppel[] {
  const groupes = new Map<number, { numeroPrincipal: string; parts: AppelLot[] }>();
  for (const p of parts) {
    const cle = cleDe(p);
    const g = groupes.get(cle) ?? { numeroPrincipal: p.lot_principal_numero || "", parts: [] };
    g.parts.push(p);
    if (!g.numeroPrincipal) g.numeroPrincipal = p.lot_principal_numero || p.lot_numero;
    groupes.set(cle, g);
  }
  return Array.from(groupes.entries()).map(([cle, g]) => {
    const annexes = g.parts
      .filter((p) => p.lot_principal_id != null)
      .map((p) => p.lot_numero)
      .sort(trierNumeros);
    const libelle = annexes.length > 0
      ? `Lot ${g.numeroPrincipal} (+ ${annexes.join(", ")})`
      : `Lot ${g.numeroPrincipal}`;
    const proprietaire = g.parts.map((p) => p.proprietaire_nom || "").find((n) => n.length > 0) ?? "";
    const charges = sommeCentimes(g.parts.map((p) => p.montant_charges));
    const fonds = sommeCentimes(g.parts.map((p) => p.montant_fonds_travaux));
    return {
      cle, libelle, proprietaire, parts: g.parts, charges, fonds,
      total: sommeCentimes([charges, fonds]),
    };
  });
}
