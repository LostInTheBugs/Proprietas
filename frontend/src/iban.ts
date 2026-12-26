/** Contrôle d'un IBAN dans le navigateur (format + clé modulo 97, ISO 13616).
 * Miroir de backend/app/services/comptes_bancaires.py (normaliser_iban / iban_valide) : le
 * serveur reste l'autorité (422 à l'enregistrement), ceci ne sert qu'à signaler un IBAN
 * existant non conforme déjà stocké (tâche 156). */
export function normaliserIban(valeur: string | null | undefined): string {
  return (valeur ?? "").replace(/\s+/g, "").toUpperCase();
}

export function ibanValide(valeur: string | null | undefined): boolean {
  const iban = normaliserIban(valeur);
  if (!/^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$/.test(iban) || iban.length < 15 || iban.length > 34) return false;
  const rearrange = iban.slice(4) + iban.slice(0, 4);
  let reste = 0;
  for (const c of rearrange) {
    const bloc = /[A-Z]/.test(c) ? String(c.charCodeAt(0) - 55) : c;
    for (const d of bloc) reste = (reste * 10 + Number(d)) % 97;
  }
  return reste === 1;
}

/** Vrai quand un IBAN est renseigné mais non conforme (« à corriger »). */
export function ibanNonConforme(valeur: string | null | undefined): boolean {
  return normaliserIban(valeur) !== "" && !ibanValide(valeur);
}
