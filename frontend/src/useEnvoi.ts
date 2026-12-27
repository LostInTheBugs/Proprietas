import { useCallback, useRef, useState } from "react";

/** Nouvelle clé d'idempotence (UUID v4) : une par ouverture de modale. */
export function nouvelleCle(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  // Contexte non sécurisé (http:// sur une adresse IP) : repli sur getRandomValues.
  const octets = new Uint8Array(16);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") crypto.getRandomValues(octets);
  else for (let i = 0; i < octets.length; i++) octets[i] = Math.floor(Math.random() * 256);
  octets[6] = (octets[6] & 0x0f) | 0x40;
  octets[8] = (octets[8] & 0x3f) | 0x80;
  const h = Array.from(octets, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** Un seul envoi à la fois : les boutons sont désactivés (« Enregistrement… ») pendant la
 *  requête et un double clic ne déclenche pas un second POST. */
export function useEnvoi() {
  const [enCours, setEnCours] = useState(false);
  const occupe = useRef(false);
  const lancer = useCallback(async <T,>(action: () => Promise<T>): Promise<T | undefined> => {
    if (occupe.current) return undefined;
    occupe.current = true;
    setEnCours(true);
    try {
      return await action();
    } finally {
      occupe.current = false;
      setEnCours(false);
    }
  }, []);
  return { enCours, lancer };
}
