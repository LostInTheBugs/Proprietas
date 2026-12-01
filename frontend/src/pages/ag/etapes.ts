import type { AG } from "../../types";

/** Onglet d'une assemblée : dans l'URL (`/ag/5/date`), dans cet ordre d'affichage. */
export type Etape = "date" | "ordre-du-jour" | "convocation" | "seance";

export const ETAPES: { cle: Etape; libelle: string }[] = [
  { cle: "date", libelle: "Date" },
  { cle: "ordre-du-jour", libelle: "Ordre du jour" },
  { cle: "convocation", libelle: "Convocation" },
  { cle: "seance", libelle: "Séance" },
];

export function estEtape(v: string | undefined): v is Etape {
  return ETAPES.some((e) => e.cle === v);
}

/** Sondage encore ouvert et dans les délais. */
export function sondageEnCours(ag: AG) {
  if (ag.sondage?.statut !== "ouvert") return false;
  return new Date(ag.sondage.date_limite).getTime() > Date.now();
}

/** Séance : l'AG a lieu aujourd'hui ou a eu lieu (vote en ligne possible), hors consultation écrite. */
export function enSeance(ag: AG) {
  const d = new Date();
  const aujourdhui = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return ag.type_ag !== "consultation_ecrite" && ag.date != null && ag.date <= aujourdhui;
}

/**
 * Onglet ouvert quand l'URL ne dit pas lequel (`/ag` ou `/ag/5`).
 *
 * Sondage ouvert : l'étape en cours est la date. Le syndic doit retenir un début, même une fois la
 * date limite dépassée ; un copropriétaire, lui, ne peut plus y répondre et atterrit sur l'ordre du
 * jour. AG le jour même ou passée (hors consultation écrite) : la séance. Sinon l'ordre du jour.
 */
export function etapeParDefaut(ag: AG, isSyndic: boolean): Etape {
  if (ag.sondage?.statut === "ouvert") {
    if (isSyndic || sondageEnCours(ag)) return "date";
    return "ordre-du-jour";
  }
  if (enSeance(ag)) return "seance";
  return "ordre-du-jour";
}

export function libelleTypeAg(ag: AG) {
  if (ag.type_ag === "consultation_ecrite") return "Consultation écrite";
  if (ag.type_ag === "extraordinaire") return "AG extraordinaire";
  return "AG annuelle";
}

/** À venir : sans date d'abord (sondage en cours), puis date croissante. */
export function trierAVenir(ags: AG[]) {
  return [...ags].sort((a, b) => {
    if (!a.date && !b.date) return a.id - b.id;
    if (!a.date) return -1;
    if (!b.date) return 1;
    if (a.date !== b.date) return a.date < b.date ? -1 : 1;
    return a.id - b.id;
  });
}

/** Historique : date décroissante (la plus récente d'abord), les AG sans date à la fin. */
export function trierHistorique(ags: AG[]) {
  return [...ags].sort((a, b) => {
    if (!a.date && !b.date) return b.id - a.id;
    if (!a.date) return 1;
    if (!b.date) return -1;
    if (a.date !== b.date) return a.date > b.date ? -1 : 1;
    return b.id - a.id;
  });
}

// Objet de la résolution : le budget prévisionnel et l'approbation des comptes sont exclus de la
// consultation écrite (art. 41-12 de la loi du 10 juillet 1965).
export const NATURES: Record<string, string> = {
  autre: "Autre décision",
  budget: "Vote du budget prévisionnel",
  approbation_comptes: "Approbation des comptes",
  syndic: "Désignation du syndic",
  conseil: "Élection du conseil syndical",
};
export const HORS_CONSULTATION = ["budget", "approbation_comptes"];
