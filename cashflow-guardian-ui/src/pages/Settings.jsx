import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Building2, Check, KeyRound, Pencil, Plus, Save, SlidersHorizontal, Users } from 'lucide-react';
import {
  Alert, Badge, Button, Card, ErrorState, Field, Loading, Modal, PageHeader, Pagination, Tabs,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';
import { ROLES } from '../lib/constants';
import { fdatetime, passwordChecks } from '../lib/format';
import { useFetch, useRunner } from '../lib/hooks';

const emptyToNull = (v) => (typeof v === 'string' ? v.trim() || null : v);

function CompanyTab() {
  const { isAdmin, refresh } = useAuth();
  const [run, busy] = useRunner();
  const { data, error, reload } = useFetch(() => api.get('/company'), []);
  const [f, setF] = useState(null);
  useEffect(() => {
    if (data) setF(Object.fromEntries(['name', 'legal_name', 'tax_id', 'address', 'phone'].map((k) => [k, data.company[k] ?? ''])));
  }, [data]);
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!f) return <Loading />;

  const save = async () => {
    const body = {};
    Object.keys(f).forEach((k) => {
      const v = k === 'name' ? f[k].trim() : emptyToNull(f[k]);
      if (v !== (data.company[k] ?? null)) body[k] = v;
    });
    if (!Object.keys(body).length) return;
    const r = await run(() => api.patch('/company', body), 'Entreprise mise à jour.');
    if (r.ok) { reload(); refresh(); }
  };
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <Card title="Profil de l'entreprise" subtitle={isAdmin ? undefined : "Seul un administrateur peut modifier ces informations."}>
      <div className="g-form">
        <Field label="Nom commercial"><input className="input" disabled={!isAdmin} maxLength={150} value={f.name} onChange={set('name')} /></Field>
        <Field label="Raison sociale"><input className="input" disabled={!isAdmin} maxLength={200} value={f.legal_name} onChange={set('legal_name')} /></Field>
        <Field label="Matricule fiscal" hint="Sert à distinguer les factures émises des factures reçues."><input className="input" disabled={!isAdmin} maxLength={50} value={f.tax_id} onChange={set('tax_id')} /></Field>
        <Field label="Téléphone"><input className="input" disabled={!isAdmin} maxLength={30} value={f.phone} onChange={set('phone')} /></Field>
        <Field label="Adresse" className="full"><input className="input" disabled={!isAdmin} maxLength={255} value={f.address} onChange={set('address')} /></Field>
      </div>
      {isAdmin && <div style={{ marginTop: 18 }}><Button icon={Save} loading={busy} disabled={f.name.trim().length < 2} onClick={save}>Enregistrer</Button></div>}
    </Card>
  );
}

function FinanceTab() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const { data, error, reload } = useFetch(() => api.get('/company/settings'), []);
  const [f, setF] = useState(null);
  useEffect(() => {
    if (data) {
      const s = data.settings;
      setF({ currency: s.currency, low: s.low_balance_threshold, critical: s.critical_balance_threshold, horizon: String(s.forecast_horizon_days), overdue: String(s.overdue_alert_days) });
    }
  }, [data]);
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!f) return <Loading />;

  const num = (v) => Number(String(v).replace(',', '.'));
  const invalid = Number.isNaN(num(f.low)) || Number.isNaN(num(f.critical)) || num(f.critical) > num(f.low) || !/^[A-Za-z]{3}$/.test(f.currency);
  const save = async () => {
    const body = {
      currency: f.currency.toUpperCase(), low_balance_threshold: num(f.low), critical_balance_threshold: num(f.critical),
      forecast_horizon_days: Number(f.horizon), overdue_alert_days: Number(f.overdue),
    };
    const r = await run(() => api.patch('/company/settings', body), 'Paramètres financiers enregistrés.');
    if (r.ok) reload();
  };
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <Card title="Paramètres financiers" subtitle="Ces valeurs pilotent les alertes, les prévisions et la détection des risques.">
      <div className="g-form">
        <Field label="Devise" hint="Code à 3 lettres (TND, EUR...)."><input className="input" disabled={!canWrite} maxLength={3} value={f.currency} onChange={set('currency')} /></Field>
        <Field label="Horizon de prévision par défaut">
          <select className="select" disabled={!canWrite} value={f.horizon} onChange={set('horizon')}>{[7, 30, 60, 90].map((h) => <option key={h} value={h}>{h} jours</option>)}</select>
        </Field>
        <Field label="Seuil d'alerte (risque moyen)" hint="Un solde prévu sous ce seuil déclenche une alerte."><input className="input" disabled={!canWrite} inputMode="decimal" value={f.low} onChange={set('low')} /></Field>
        <Field label="Seuil critique (risque élevé)" hint="Doit être inférieur ou égal au seuil d'alerte."><input className="input" disabled={!canWrite} inputMode="decimal" value={f.critical} onChange={set('critical')} /></Field>
        <Field label="Tolérance avant retard (jours)" hint="Délai de grâce avant de considérer une facture comme échue."><input className="input" type="number" min="0" max="90" disabled={!canWrite} value={f.overdue} onChange={set('overdue')} /></Field>
      </div>
      {num(f.critical) > num(f.low) && <div style={{ marginTop: 14 }}><Alert tone="warn">Le seuil critique doit être inférieur ou égal au seuil d'alerte.</Alert></div>}
      {canWrite && <div style={{ marginTop: 18 }}><Button icon={Save} loading={busy} disabled={invalid} onClick={save}>Enregistrer</Button></div>}
    </Card>
  );
}

function SecurityTab() {
  const { user } = useAuth();
  const [run, busy] = useRunner();
  const [cur, setCur] = useState('');
  const [next, setNext] = useState('');
  const [again, setAgain] = useState('');
  const checks = passwordChecks(next);
  const ok = checks.every((c) => c.ok) && next === again && cur.length > 0;
  const save = async () => {
    const r = await run(() => api.post('/auth/change-password', { current_password: cur, new_password: next }), 'Mot de passe modifié.');
    if (r.ok) { setCur(''); setNext(''); setAgain(''); }
  };
  return (
    <div className="grid-2">
      <Card title="Mon compte">
        <div className="kv">
          <div><span>Nom</span><b>{user.first_name} {user.last_name}</b></div><div><span>E-mail</span><b>{user.email}</b></div>
          <div><span>Rôle</span><b>{ROLES[user.role]}</b></div><div><span>Dernière connexion</span><b>{fdatetime(user.last_login_at)}</b></div>
        </div>
      </Card>
      <Card title="Changer le mot de passe">
        <div className="form-stack">
          <Field label="Mot de passe actuel"><input className="input" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} /></Field>
          <Field label="Nouveau mot de passe">
            <input className="input" type="password" autoComplete="new-password" maxLength={128} value={next} onChange={(e) => setNext(e.target.value)} />
            <div className="pw-rules">{checks.map((c) => <span key={c.label} className={c.ok ? 'ok' : ''}><Check size={13} style={{ verticalAlign: -2 }} /> {c.label}</span>)}</div>
          </Field>
          <Field label="Confirmer le nouveau mot de passe"><input className="input" type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} /></Field>
          {again && next !== again && <Alert tone="warn">Les deux mots de passe ne correspondent pas.</Alert>}
          <div><Button icon={KeyRound} loading={busy} disabled={!ok} onClick={save}>Modifier le mot de passe</Button></div>
        </div>
      </Card>
    </div>
  );
}

function UserModal({ target, onClose, onSaved }) {
  const { user: me } = useAuth();
  const [run, busy] = useRunner();
  const creating = !target.id;
  const [f, setF] = useState({ email: '', first_name: '', last_name: '', role: 'FINANCIAL_MANAGER', password: '', is_active: true, ...target });
  const self = target.id === me.id;
  const checks = passwordChecks(f.password);
  const valid = f.first_name.trim() && f.last_name.trim() && (!creating || (/\S+@\S+\.\S+/.test(f.email) && checks.every((c) => c.ok)));

  const save = async () => {
    const r = await run(async () => {
      if (creating) {
        return api.post('/users', { email: f.email.trim(), first_name: f.first_name.trim(), last_name: f.last_name.trim(), role: f.role, password: f.password });
      }
      const body = {};
      if (f.first_name.trim() !== target.first_name) body.first_name = f.first_name.trim();
      if (f.last_name.trim() !== target.last_name) body.last_name = f.last_name.trim();
      if (f.role !== target.role) body.role = f.role;
      if (f.is_active !== target.is_active) body.is_active = f.is_active;
      return Object.keys(body).length ? api.patch(`/users/${target.id}`, body) : null;
    }, creating ? 'Utilisateur créé.' : 'Utilisateur mis à jour.');
    if (r.ok) { onSaved(); onClose(); }
  };
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <Modal open onClose={onClose} title={creating ? 'Nouvel utilisateur' : "Modifier l'utilisateur"} width={540}
      footer={<><Button variant="secondary" onClick={onClose}>Annuler</Button><Button loading={busy} disabled={!valid} onClick={save}>{creating ? 'Créer' : 'Enregistrer'}</Button></>}>
      <div className="g-form">
        <Field label="Prénom"><input className="input" maxLength={80} value={f.first_name} onChange={set('first_name')} /></Field>
        <Field label="Nom"><input className="input" maxLength={80} value={f.last_name} onChange={set('last_name')} /></Field>
        <Field label="Adresse e-mail" className="full"><input className="input" type="email" disabled={!creating} value={f.email} onChange={set('email')} /></Field>
        <Field label="Rôle" className="full" hint={self ? 'Vous ne pouvez pas modifier votre propre rôle.' : 'Le dirigeant consulte et simule. Le responsable financier gère aussi les données.'}>
          <select className="select" disabled={self} value={f.role} onChange={set('role')}>{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        </Field>
        {creating && (
          <Field label="Mot de passe initial" className="full">
            <input className="input" type="text" autoComplete="off" maxLength={128} value={f.password} onChange={set('password')} />
            <div className="pw-rules">{checks.map((c) => <span key={c.label} className={c.ok ? 'ok' : ''}><Check size={13} style={{ verticalAlign: -2 }} /> {c.label}</span>)}</div>
          </Field>
        )}
        {!creating && (
          <Field label="Statut du compte" className="full" hint={self ? 'Vous ne pouvez pas désactiver votre propre compte.' : "Un compte désactivé perd l'accès immédiatement, son historique est conservé."}>
            <select className="select" disabled={self} value={String(f.is_active)} onChange={(e) => setF({ ...f, is_active: e.target.value === 'true' })}>
              <option value="true">Actif</option><option value="false">Désactivé</option>
            </select>
          </Field>
        )}
      </div>
    </Modal>
  );
}

function UsersTab() {
  const [page, setPage] = useState(1);
  const [role, setRole] = useState('');
  const [modal, setModal] = useState(null);
  const { data, error, reload } = useFetch(() => api.get('/users', { page, per_page: 15, role }), [page, role]);
  useEffect(() => setPage(1), [role]);
  return (
    <>
      <div className="toolbar">
        <select className="select" value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="">Tous les rôles</option>{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <div className="grow" /><Button icon={Plus} onClick={() => setModal({})}>Nouvel utilisateur</Button>
      </div>
      <Card pad={false}>
        {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Utilisateur</th><th>Rôle</th><th>Statut</th><th>Dernière connexion</th><th /></tr></thead>
                <tbody>{data.items.map((u) => (
                  <tr key={u.id}>
                    <td><b>{u.first_name} {u.last_name}</b><small className="muted" style={{ display: 'block' }}>{u.email}</small></td>
                    <td><Badge tone="navy">{ROLES[u.role]}</Badge></td>
                    <td><Badge tone={u.is_active ? 'green' : 'gray'} dot>{u.is_active ? 'Actif' : 'Désactivé'}</Badge></td>
                    <td className="num">{fdatetime(u.last_login_at)}</td>
                    <td className="right"><button type="button" className="icon-btn" aria-label="Modifier" onClick={() => setModal(u)}><Pencil size={16} /></button></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
          </>
        )}
      </Card>
      {modal && <UserModal target={modal} onClose={() => setModal(null)} onSaved={reload} />}
    </>
  );
}

export default function Settings() {
  const { isAdmin } = useAuth();
  const [params, setParams] = useSearchParams();
  const tabs = [
    { value: 'company', label: 'Entreprise', icon: Building2 },
    { value: 'finance', label: 'Paramètres financiers', icon: SlidersHorizontal },
    { value: 'security', label: 'Mon compte', icon: KeyRound },
    ...(isAdmin ? [{ value: 'users', label: 'Utilisateurs', icon: Users }] : []),
  ];
  const tab = tabs.some((t) => t.value === params.get('tab')) ? params.get('tab') : 'company';
  return (
    <>
      <PageHeader title="Paramètres" subtitle="Entreprise, seuils d'alerte, sécurité et gestion des accès." />
      <Tabs tabs={tabs} value={tab} onChange={(v) => setParams({ tab: v })} />
      {tab === 'company' && <CompanyTab />}
      {tab === 'finance' && <FinanceTab />}
      {tab === 'security' && <SecurityTab />}
      {tab === 'users' && isAdmin && <UsersTab />}
    </>
  );
}