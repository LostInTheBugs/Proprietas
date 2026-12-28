import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router";
import { api, clearToken } from "../api";
import { useUser } from "../auth";
import type { Copro } from "../types";
import { UpdatesBanner, VersionTag } from "../components/Updates";
import { BandeauErreurs, signalerErreur } from "../erreurs";

const NAV: { to: string; label: string; icon: string; syndic?: boolean }[] = [
  { to: "/", label: "Tableau de bord", icon: "▦" },
  { to: "/lots", label: "Lots & occupants", icon: "⌂" },
  { to: "/comptes", label: "Comptes", icon: "€" },
  { to: "/banque", label: "Banque", icon: "🏦", syndic: true },
  { to: "/historique", label: "Historique", icon: "🕰", syndic: true },
  { to: "/ag", label: "Assemblées", icon: "🗳" },
  { to: "/documents", label: "Documents", icon: "▤" },
  { to: "/messages", label: "Messages", icon: "✉", syndic: true },
  { to: "/contacts", label: "Contacts", icon: "👥" },
  { to: "/contrats", label: "Contrats", icon: "📄" },
  { to: "/carnet", label: "Carnet d'entretien", icon: "🔧" },
  { to: "/recouvrement", label: "Recouvrement", icon: "💶", syndic: true },
  { to: "/sommes-dues", label: "Suivi des sommes dues", icon: "💳" },
  { to: "/travaux", label: "Travaux", icon: "🔨" },
  { to: "/consolide", label: "Consolidé", icon: "🗂" },
  { to: "/securite", label: "Sécurité", icon: "🔐", syndic: true },
  { to: "/settings", label: "Réglages", icon: "⚙" },
];

interface CoproLien {
  id: number;
  nom: string;
  ville: string;
  principale: boolean;
  active: boolean;
}

export default function Layout() {
  const { user } = useUser();
  const [copros, setCopros] = useState<CoproLien[]>([]);
  const [menuOpen, setMenuOpen] = useState(false);
  const [creation, setCreation] = useState(false);
  const [nvNom, setNvNom] = useState("");
  const [nvVille, setNvVille] = useState("");
  const [busy, setBusy] = useState(false);
  const [alerteExposition, setAlerteExposition] = useState(false);
  const [navMobile, setNavMobile] = useState(false);
  const refBoutonMenu = useRef<HTMLButtonElement>(null);
  const nav = useNavigate();

  useEffect(() => {
    api.get<CoproLien[]>("/auth/coproprietes").then(setCopros).catch(() => signalerErreur("Impossible de charger la liste des copropriétés"));
  }, []);

  useEffect(() => {
    // Bandeau « exposition internet non déclarée » — réservé au syndic (seul à pouvoir agir).
    if (user?.role !== "syndic") return;
    api.get<{ exposed_unprotected: boolean }>("/instance")
      .then((i) => setAlerteExposition(!!i.exposed_unprotected))
      .catch(() => signalerErreur("Impossible de charger l'état de l'instance"));
  }, [user?.role]);

  // Panneau de navigation mobile : Échap ferme, le défilement de la page est gelé tant qu'il est ouvert.
  useEffect(() => {
    if (!navMobile) return;
    function surTouche(e: KeyboardEvent) {
      if (e.key === "Escape") fermerNavMobile();
    }
    document.addEventListener("keydown", surTouche);
    const avant = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", surTouche);
      document.body.style.overflow = avant;
    };
  }, [navMobile]);

  const active = copros.find((c) => c.active);

  function fermerNavMobile() {
    setNavMobile(false);
    // Le focus revient au bouton ☰ qui a ouvert le panneau.
    refBoutonMenu.current?.focus();
  }

  async function switcher(id: number) {
    setBusy(true);
    try {
      await api.post(`/auth/switch-copro/${id}`);
      window.location.reload();
    } catch {
      setBusy(false);
    }
  }

  async function creer() {
    if (!nvNom.trim() || busy) return;
    setBusy(true);
    try {
      await api.post("/auth/coproprietes", {
        nom: nvNom.trim(),
        ville: nvVille.trim(),
      });
      window.location.reload();
    } catch (e) {
      setBusy(false);
      alert(e instanceof Error ? e.message : "Erreur");
    }
  }

  async function logout() {
    await api.post("/auth/logout").catch(() => { /* conservé : la déconnexion navigue vers /login juste après ; un bandeau serait démonté avec la page */ });
    clearToken(); // nettoyage d'un éventuel jeton hérité
    nav("/login");
  }

  // Contenu commun à la barre latérale (≥ 768 px) et au panneau mobile : une seule source.
  const contenuLateral = (
    <>
      <div className="relative px-5 py-4">
        <button
          onClick={() => setMenuOpen(!menuOpen)}
          className="flex w-full items-center gap-2.5 text-left"
          title="Changer de copropriété"
        >
          <img src="/proprietas-icon.png" alt="" className="h-9 w-auto shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-bold text-slate-800">Proprietas</p>
            <p className="truncate text-xs text-slate-500">{active?.nom ?? "…"}</p>
          </div>
          <span className="text-xs text-slate-400">▾</span>
        </button>
        {menuOpen && (
          <div className="absolute left-3 right-3 top-[4.2rem] z-20 rounded-xl border border-slate-200 bg-white p-2 shadow-lg">
            {copros.map((c) => (
              <button
                key={c.id}
                onClick={() => switcher(c.id)}
                className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm ${
                  c.active ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-700 hover:bg-slate-50"
                }`}
              >
                <span className="w-4 text-center">🏢</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{c.nom}</span>
                  {c.ville && <span className="block truncate text-xs text-slate-400">{c.ville}</span>}
                </span>
                {c.active && <span className="text-xs text-indigo-500">✓</span>}
              </button>
            ))}
            {user?.role === "syndic" && !creation && (
              <button
                onClick={() => setCreation(true)}
                className="mt-1 flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm text-slate-500 hover:bg-slate-50"
              >
                <span className="w-4 text-center">＋</span> Nouvelle copropriété
              </button>
            )}
            {creation && (
              <div className="mt-1 space-y-1.5 rounded-lg border border-dashed border-slate-300 p-2">
                <input
                  autoFocus
                  value={nvNom}
                  onChange={(e) => setNvNom(e.target.value)}
                  placeholder="Nom (ex. Résidence Les Tilleuls)"
                  className="w-full rounded-lg border border-slate-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-400"
                />
                <input
                  value={nvVille}
                  onChange={(e) => setNvVille(e.target.value)}
                  placeholder="Ville (optionnel)"
                  className="w-full rounded-lg border border-slate-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-400"
                />
                <div className="flex gap-1.5">
                  <button
                    onClick={creer}
                    disabled={busy || !nvNom.trim()}
                    className="flex-1 rounded-lg bg-indigo-600 px-2 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    {busy ? "…" : "Créer"}
                  </button>
                  <button
                    onClick={() => setCreation(false)}
                    className="rounded-lg bg-slate-100 px-2 py-1.5 text-xs text-slate-600 hover:bg-slate-200"
                  >
                    Annuler
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      <nav className="flex-1 space-y-0.5 px-3 py-2">
        {NAV.filter((item) => !item.syndic || user?.role === "syndic").map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            onClick={fermerNavMobile}
            className={({ isActive }) =>
              `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                isActive
                  ? "bg-indigo-50 text-indigo-700"
                  : "text-slate-600 hover:bg-slate-50 hover:text-slate-800"
              }`
            }
          >
            <span className="w-5 text-center text-base leading-none">{item.icon}</span>
            {item.label}
          </NavLink>
        ))}
      </nav>
      <div className="border-t border-slate-100 px-5 py-3.5">
        <p className="truncate text-sm font-medium text-slate-700">{user?.nom ?? "…"}</p>
        <p className="truncate text-xs text-slate-500">
          {user ? (user.role === "syndic" ? "Syndic bénévole" : "Copropriétaire") : "…"}
        </p>
        <button onClick={logout} className="mt-2 text-xs font-medium text-slate-500 hover:text-red-600">
          Se déconnecter
        </button>
        <VersionTag />
      </div>
    </>
  );

  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-56 shrink-0 flex-col border-r border-slate-200 bg-white md:flex">
        {contenuLateral}
      </aside>

      {navMobile && (
        <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="Menu de navigation">
          {/* Fond assombri : un clic dessus referme le panneau. */}
          <div className="absolute inset-0 bg-slate-900/50" onClick={fermerNavMobile} aria-hidden="true" />
          <div
            id="panneau-navigation-mobile"
            className="absolute inset-y-0 left-0 flex w-72 max-w-[85%] flex-col border-r border-slate-200 bg-white shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
              <p className="text-sm font-bold text-slate-800">Navigation</p>
              <button
                type="button"
                onClick={fermerNavMobile}
                aria-label="Fermer le menu"
                className="rounded-lg px-2 py-1 text-lg leading-none text-slate-500 hover:bg-slate-100 hover:text-slate-800"
              >
                ✕
              </button>
            </div>
            <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">{contenuLateral}</div>
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-2.5 md:hidden">
          <img src="/proprietas-icon.png" alt="" className="h-8 w-auto shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-bold text-slate-800">Proprietas</p>
            <p className="truncate text-xs text-slate-500">{active?.nom ?? "…"}</p>
          </div>
          <button
            ref={refBoutonMenu}
            type="button"
            onClick={() => setNavMobile(true)}
            aria-label="Ouvrir le menu de navigation"
            aria-expanded={navMobile}
            aria-controls="panneau-navigation-mobile"
            className="rounded-lg px-2 py-1 text-xl leading-none text-slate-700 hover:bg-slate-100"
          >
            ☰
          </button>
        </header>
        <UpdatesBanner />
        {alerteExposition && (
          <div className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-800 md:px-8">
            ⚠️ Cette application est joignable depuis internet sans que les protections aient été
            vérifiées.{" "}
            <NavLink to="/securite" className="font-medium underline hover:text-amber-900">
              Ouvrir Sécurité → Accès depuis internet
            </NavLink>
          </div>
        )}
        <main className="flex-1 overflow-x-hidden px-4 py-6 md:px-8">
          <BandeauErreurs />
          <Outlet />
        </main>
      </div>
    </div>
  );
}
