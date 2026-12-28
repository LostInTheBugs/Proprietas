import { Suspense, lazy } from "react";
import { Navigate, Route, Routes } from "react-router";
import { useUser } from "./auth";
import { UserProvider } from "./auth";

// Découpe par route (tâche 163, lot G) : chaque page est un chunk chargé à la demande
// (React.lazy + Suspense). Avant, un seul bundle de ~1,2 Mo était téléchargé dès /login
// alors que le tableau de bord n'en utilise qu'une partie. Le chunk principal garde React,
// le routeur, le client API et les composants communs.
const Login = lazy(() => import("./pages/Login"));
const Activation = lazy(() => import("./pages/Activation"));
const Layout = lazy(() => import("./pages/Layout"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Lots = lazy(() => import("./pages/Lots"));
const Comptes = lazy(() => import("./pages/Comptes"));
const Banque = lazy(() => import("./pages/Banque"));
const Messages = lazy(() => import("./pages/Messages"));
const Ag = lazy(() => import("./pages/Ag"));
const Documents = lazy(() => import("./pages/Documents"));
const Contacts = lazy(() => import("./pages/Contacts"));
const Contrats = lazy(() => import("./pages/Contrats"));
const Carnet = lazy(() => import("./pages/Carnet"));
const Settings = lazy(() => import("./pages/Settings"));
const Recouvrement = lazy(() => import("./pages/Recouvrement"));
const SommesDues = lazy(() => import("./pages/SommesDues"));
const TravauxPage = lazy(() => import("./pages/Travaux"));
const Consolide = lazy(() => import("./pages/Consolide"));
const Securite = lazy(() => import("./pages/Securite"));
const Historique = lazy(() => import("./pages/Historique"));

/** Écran d'attente pendant le chargement du chunk d'une route. */
function Chargement() {
  return <p className="p-8 text-center text-sm text-slate-500" role="status">Chargement…</p>;
}

function RequireAuth({ children }: { children: React.ReactNode }) {
  // Session en cookie httpOnly : on ne peut pas la tester en JS — on rend la
  // main à /auth/me (UserProvider). Sans profil après vérification → /login
  // (et l'intercepteur 401 d'api.ts gère l'expiration en cours de session).
  const { user, pret } = useUser();
  if (!pret) return <Chargement />;
  if (!user) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

function SyndicRoute({ children }: { children: React.ReactNode }) {
  // Pages entièrement réservées au syndic (recouvrement, sécurité) : un
  // copropriétaire qui force l'URL revient au tableau de bord — l'API les
  // refuse de toute façon (défense en profondeur).
  const { user, pret } = useUser();
  if (!pret) return <Chargement />;
  if (user && user.role !== "syndic") return <Navigate to="/" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <UserProvider>
      <Suspense fallback={<Chargement />}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/activation/:jeton" element={<Activation />} />
          <Route
            path="/"
            element={
              <RequireAuth>
                <Layout />
              </RequireAuth>
            }
          >
            <Route index element={<Dashboard />} />
            <Route path="lots" element={<Lots />} />
            <Route path="comptes" element={<Comptes />} />
            <Route path="banque" element={<SyndicRoute><Banque /></SyndicRoute>} />
            <Route path="messages" element={<SyndicRoute><Messages /></SyndicRoute>} />
            <Route path="ag" element={<Ag />} />
            <Route path="ag/historique" element={<Ag />} />
            <Route path="ag/:agId" element={<Ag />} />
            <Route path="ag/:agId/:etape" element={<Ag />} />
            <Route path="documents" element={<Documents />} />
            <Route path="contacts" element={<Contacts />} />
            <Route path="contrats" element={<Contrats />} />
            <Route path="carnet" element={<Carnet />} />
            <Route path="recouvrement" element={<SyndicRoute><Recouvrement /></SyndicRoute>} />
            <Route path="sommes-dues" element={<SommesDues />} />
            <Route path="relances" element={<Navigate to="/recouvrement" replace />} />
            <Route path="travaux" element={<TravauxPage />} />
            <Route path="consolide" element={<Consolide />} />
            <Route path="historique" element={<SyndicRoute><Historique /></SyndicRoute>} />
            <Route path="securite" element={<SyndicRoute><Securite /></SyndicRoute>} />
            <Route path="settings" element={<Settings />} />
          </Route>
        </Routes>
      </Suspense>
    </UserProvider>
  );
}
