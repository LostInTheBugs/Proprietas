import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { fmtDate } from "../types";

/** Page publique d'activation d'un compte invité (services/invitations_acces.py) : l'invité choisit son mot de passe,
 *  puis se connecte normalement avec son adresse e-mail. */

interface Invitation { prenom: string; nom: string; email: string; copropriete: string; expire_le: string }

export default function Activation() {
  const { jeton = "" } = useParams();
  const [inv, setInv] = useState<Invitation | null>(null);
  const [erreur, setErreur] = useState("");
  const [mdp, setMdp] = useState("");
  const [mdp2, setMdp2] = useState("");
  const [busy, setBusy] = useState(false);
  const [fini, setFini] = useState(false);

  useEffect(() => {
    api.get<Invitation>(`/auth/activation/${encodeURIComponent(jeton)}`).then(setInv)
      .catch((e) => setErreur(e instanceof Error ? e.message : "Lien invalide."));
  }, [jeton]);

  async function activer(e: React.FormEvent) {
    e.preventDefault();
    setErreur("");
    if (mdp.length < 8) { setErreur("Choisissez un mot de passe d'au moins 8 caractères."); return; }
    if (mdp !== mdp2) { setErreur("Les deux mots de passe ne sont pas identiques."); return; }
    setBusy(true);
    try {
      await api.post("/auth/activation", { jeton, mot_de_passe: mdp });
      setFini(true);
    } catch (e2) {
      setErreur(e2 instanceof Error ? e2.message : "Erreur");
    } finally {
      setBusy(false);
    }
  }

  const champ = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500";
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 p-4">
      <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-lg font-bold text-slate-800">Activer mon compte</h1>
        {fini ? (
          <div className="mt-4 space-y-4">
            <p className="text-sm text-slate-700">
              Votre compte est activé. Connectez-vous avec votre adresse e-mail <b>{inv?.email}</b> et le mot de passe
              que vous venez de choisir.
            </p>
            <Link to="/login" className="inline-block rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
              Se connecter
            </Link>
          </div>
        ) : inv ? (
          <form onSubmit={activer} className="mt-4 space-y-3">
            <p className="text-sm text-slate-700">
              Bonjour {inv.prenom || inv.nom}, choisissez votre mot de passe pour accéder à la copropriété
              {inv.copropriete ? <> <b>« {inv.copropriete} »</b></> : null}.
            </p>
            <p className="text-xs text-slate-500">
              Identifiant : <b>{inv.email}</b> · lien valable jusqu'au {fmtDate(inv.expire_le)}.
            </p>
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-slate-600">Mot de passe (8 caractères au moins)</span>
              <input type="password" autoComplete="new-password" value={mdp} onChange={(e) => setMdp(e.target.value)} className={champ} />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-slate-600">Confirmez le mot de passe</span>
              <input type="password" autoComplete="new-password" value={mdp2} onChange={(e) => setMdp2(e.target.value)} className={champ} />
            </label>
            {erreur && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{erreur}</p>}
            <button type="submit" disabled={busy}
              className="w-full rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
              {busy ? "Activation…" : "Activer mon compte"}
            </button>
          </form>
        ) : erreur ? (
          <div className="mt-4 space-y-4">
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">{erreur}</p>
            <Link to="/login" className="text-sm font-medium text-indigo-600 hover:underline">Aller à la page de connexion</Link>
          </div>
        ) : (
          <p className="mt-4 text-sm text-slate-500">Chargement…</p>
        )}
      </div>
    </div>
  );
}
