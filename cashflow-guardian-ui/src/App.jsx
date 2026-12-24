import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Compass } from 'lucide-react';
import Layout from './components/Layout';
import { Loading } from './components/ui';
import { useAuth } from './context/AuthContext';
import Dashboard from './pages/Dashboard';
import DocumentDetail from './pages/DocumentDetail';
import Documents from './pages/Documents';
import { Invoices, Parties, Transactions } from './pages/Ledger';
import Login from './pages/Login';
import Recommendations from './pages/Recommendations';
import Register from './pages/Register';
import Risks from './pages/Risks';
import Settings from './pages/Settings';
import Simulations from './pages/Simulations';
import Treasury from './pages/Treasury';

function Protected({ children }) {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center' }}><Loading text="Chargement de votre espace…" /></div>;
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />;
  return children;
}

function PublicOnly({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center' }}><Loading /></div>;
  return user ? <Navigate to="/dashboard" replace /> : children;
}

function NotFound() {
  return (
    <div className="state" style={{ minHeight: '60vh' }}>
      <div className="state-icon"><Compass size={26} /></div>
      <b>Page introuvable</b>
      <span>Cette adresse n'existe pas ou a été déplacée.</span>
      <Link to="/dashboard">Retour au tableau de bord</Link>
    </div>
  );
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<PublicOnly><Login /></PublicOnly>} />
      <Route path="/register" element={<PublicOnly><Register /></PublicOnly>} />
      <Route element={<Protected><Layout /></Protected>}>
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/treasury" element={<Treasury />} />
        <Route path="/risks" element={<Risks />} />
        <Route path="/simulations" element={<Simulations />} />
        <Route path="/recommendations" element={<Recommendations />} />
        <Route path="/documents" element={<Documents />} />
        <Route path="/documents/:id" element={<DocumentDetail />} />
        <Route path="/invoices" element={<Invoices />} />
        <Route path="/transactions" element={<Transactions />} />
        <Route path="/parties" element={<Parties />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}