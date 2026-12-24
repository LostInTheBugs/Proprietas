import { Navigate, Route, Routes } from "react-router";
import { useUser } from "./auth";
import { UserProvider } from "./auth";
import Login from "./pages/Login";
import Activation from "./pages/Activation";
import Layout from "./pages/Layout";
import Dashboard from "./pages/Dashboard";
import Lots from "./pages/Lots";
import Comptes from "./pages/Comptes";
import Banque from "./pages/Banque";
import Messages from "./pages/Messages";
import Ag from "./pages/Ag";
import Documents from "./pages/Documents";
import Contacts from "./pages/Contacts";
import Contrats from "./pages/Contrats";
import Carnet from "./pages/Carnet";
import Settings from "./pages/Settings";
import Recouvrement from "./pages/Recouvrement";
import SommesDues from "./pages/SommesDues";
import TravauxPage from "./pages/Travaux";
import Consolide from "./pages/Consolide";
import Securite from "./pages/Securite";
import Historique from "./pages/Historique";

function RequireAuth({ children }: { children: React.ReactNode }) {
  // Session en cookie httpOnly : on ne peut pas la tester en JS — on rend la
  // main à /auth/me (UserProvider). Sans profil après vérification → /login
  // (et l'intercepteur 401 d'api.ts gère l'expiration en cours de session).
  const { user, pret } = useUser();
  if (!pret) return null;
  if (!user) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

function SyndicRoute({ children }: { children: React.ReactNode }) {
  // Pages entièrement réservées au syndic (recouvrement, sécurité) : un
  // copropriétaire qui force l'URL revient au tableau de bord — l'API les
  // refuse de toute façon (défense en profondeur).
  const { user, pret } = useUser();
  if (!pret) return null;
  if (user && user.role !== "syndic") return <Navigate to="/" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <UserProvider>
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
    </UserProvider>
  );
}
