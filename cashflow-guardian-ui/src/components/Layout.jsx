import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  ArrowLeftRight, Building2, ChevronDown, FileText, FlaskConical, Landmark, LayoutDashboard, Lightbulb, LogOut,
  Menu, Receipt, Settings, ShieldAlert, UserCog, Users, X,
} from 'lucide-react';
import { Brand } from './Brand';
import { Badge } from './ui';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';
import { ROLES, SEVERITY } from '../lib/constants';
import { initials } from '../lib/format';
import { useFetch } from '../lib/hooks';

const NAV = [
  { section: 'Pilotage', items: [
    { to: '/dashboard', label: 'Tableau de bord', icon: LayoutDashboard },
    { to: '/treasury', label: 'Trésorerie', icon: Landmark },
    { to: '/risks', label: 'Risques', icon: ShieldAlert, badge: 'risks' },
    { to: '/simulations', label: 'Simulations', icon: FlaskConical },
    { to: '/recommendations', label: 'Recommandations', icon: Lightbulb },
  ] },
  { section: 'Données', items: [
    { to: '/documents', label: 'Documents', icon: FileText, badge: 'docs' },
    { to: '/invoices', label: 'Factures', icon: Receipt },
    { to: '/transactions', label: 'Transactions', icon: ArrowLeftRight },
    { to: '/parties', label: 'Fournisseurs et clients', icon: Users },
  ] },
  { section: 'Administration', items: [{ to: '/settings', label: 'Paramètres', icon: Settings }] },
];

const TITLES = Object.fromEntries(NAV.flatMap((s) => s.items.map((i) => [i.to, i.label])));

export default function Layout() {
  const { user, company, logout } = useAuth();
  const loc = useLocation();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const [menu, setMenu] = useState(false);
  const menuRef = useRef(null);

  const { data } = useFetch(
    () => Promise.all([
      api.get('/risks/summary').catch(() => null),
      api.get('/documents', { status: 'PENDING_REVIEW', per_page: 1 }).catch(() => null),
    ]),
    [loc.pathname]
  );
  const risks = data?.[0];
  const badges = { risks: risks?.active_alerts?.total || 0, docs: data?.[1]?.total || 0 };

  useEffect(() => setOpen(false), [loc.pathname]);
  useEffect(() => {
    const h = (e) => menuRef.current && !menuRef.current.contains(e.target) && setMenu(false);
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, []);

  const title = loc.pathname.startsWith('/documents/') ? 'Détail du document' : TITLES[loc.pathname] || 'CashFlow Guardian';
  const level = risks?.level ? SEVERITY[risks.level] : null;

  return (
    <div className="app">
      <aside className={`sidebar ${open ? 'open' : ''}`}>
        <div className="sb-brand"><Brand light tile="rgba(255,255,255,.1)" /></div>
        <nav className="sb-nav">
          {NAV.map((s) => (
            <div key={s.section}>
              <div className="sb-section">{s.section}</div>
              {s.items.map(({ to, label, icon: Icon, badge }) => (
                <NavLink key={to} to={to} className={({ isActive }) => `sb-link ${isActive ? 'active' : ''}`}>
                  <Icon size={19} />
                  <span>{label}</span>
                  {badge && badges[badge] > 0 && <b className="sb-badge">{badges[badge]}</b>}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sb-foot">
          <div className="sb-company"><Building2 size={18} /><div><b>{company?.name}</b><span>{company?.country} · {company?.tax_id || 'MF non renseigné'}</span></div></div>
        </div>
      </aside>
      {open && <div className="sb-overlay" onClick={() => setOpen(false)} />}

      <div className="main">
        <header className="topbar">
          <button className="icon-btn menu-btn" onClick={() => setOpen((v) => !v)} aria-label="Menu" type="button">{open ? <X size={20} /> : <Menu size={20} />}</button>
          <h2 className="topbar-title">{title}</h2>
          <div className="grow" />
          {level && (
            <Link to="/risks" className="risk-pill" title="Niveau de risque global">
              <ShieldAlert size={15} /> Risque <Badge tone={level.tone} dot>{level.label}</Badge>
            </Link>
          )}
          <div className="user-menu" ref={menuRef}>
            <button className="user-btn" onClick={() => setMenu((v) => !v)} type="button">
              <span className="avatar">{initials(user)}</span>
              <span className="user-meta"><b>{user?.first_name} {user?.last_name}</b><i>{ROLES[user?.role]}</i></span>
              <ChevronDown size={15} />
            </button>
            {menu && (
              <div className="menu">
                <div className="menu-head"><b>{user?.first_name} {user?.last_name}</b><span>{user?.email}</span></div>
                <button type="button" onClick={() => { setMenu(false); nav('/settings?tab=security'); }}><UserCog size={16} /> Mon compte</button>
                <button type="button" onClick={() => { setMenu(false); logout(); nav('/login'); }}><LogOut size={16} /> Se déconnecter</button>
              </div>
            )}
          </div>
        </header>
        <main className="content"><Outlet /></main>
      </div>
    </div>
  );
}