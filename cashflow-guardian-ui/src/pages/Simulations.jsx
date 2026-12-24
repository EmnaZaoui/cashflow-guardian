import { useEffect, useMemo, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { FlaskConical, Play, Plus, Save, Trash2, X } from 'lucide-react';
import {
  Alert, Badge, Button, Card, ConfirmModal, EmptyState, ErrorState, Field, Loading, PageHeader, Switch, Tabs,
} from '../components/ui';
import { SimChart } from '../components/charts';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';
import { TREASURY_STATUS, VERDICT } from '../lib/constants';
import { fdate, fdatetime, isoDay, money, toNum } from '../lib/format';
import { useFetch, useRunner } from '../lib/hooks';

const num = (v) => Number(String(v).replace(',', '.').replace(/\s/g, ''));
const TYPES = [
  ['CUSTOMER_DELAY', 'Un client paie avec du retard'], ['PAY_INVOICE_NOW', 'Une facture fournisseur est payée immédiatement'],
  ['COLLECT_INVOICE', 'Un client règle une facture (même en retard)'], ['EXPENSE_INCREASE', 'Les dépenses augmentent'],
  ['EXCEPTIONAL_EXPENSE', 'Une dépense exceptionnelle apparaît'], ['EXCEPTIONAL_INCOME', 'Une entrée exceptionnelle apparaît'],
  ['SUPPLIER_DELAY', 'Un délai de paiement fournisseur est négocié'], ['DEFER_RECURRING_FLOW', 'Une dépense récurrente est reportée'],
];

function buildAction(a) {
  const out = { type: a.type };
  const put = (k, v) => { if (v !== '' && v !== undefined && v !== null && v !== false) out[k] = v; };
  ['party_id', 'invoice_id', 'flow_id', 'on_date', 'label'].forEach((k) => put(k, a[k]));
  ['delay_days', 'percent', 'amount'].forEach((k) => a[k] !== '' && a[k] !== undefined && put(k, num(a[k])));
  if (a.type === 'EXPENSE_INCREASE') out.scope = a.scope || 'RECURRING';
  if (a.first_only) out.first_only = true;
  return out;
}
function validAction(a) {
  const n = (v) => v !== '' && v !== undefined && num(v) > 0;
  switch (a.type) {
    case 'CUSTOMER_DELAY': return n(a.delay_days);
    case 'PAY_INVOICE_NOW': case 'COLLECT_INVOICE': return !!a.invoice_id;
    case 'EXPENSE_INCREASE': return n(a.percent);
    case 'EXCEPTIONAL_EXPENSE': case 'EXCEPTIONAL_INCOME': return n(a.amount);
    case 'SUPPLIER_DELAY': return n(a.delay_days) && !!(a.party_id || a.invoice_id);
    case 'DEFER_RECURRING_FLOW': return n(a.delay_days) && !!a.flow_id;
    default: return false;
  }
}

function ActionForm({ index, a, onChange, onRemove, lists }) {
  const set = (k) => (e) => onChange({ ...a, [k]: e.target.value });
  const invs = (dir) => lists.invoices.filter((i) => i.direction === dir);
  const invOption = (i) => <option key={i.id} value={i.id}>{i.invoice_number} · {i.party.name} · reste {money(i.remaining)}</option>;
  const days = <Field label="Nombre de jours"><input className="input" type="number" min="1" max="365" value={a.delay_days ?? ''} onChange={set('delay_days')} /></Field>;
  const amount = (label, hint) => <Field label={label} hint={hint}><input className="input" inputMode="decimal" value={a.amount ?? ''} onChange={set('amount')} /></Field>;
  const date = (label) => <Field label={label}><input className="input" type="date" min={isoDay(0)} value={a.on_date ?? ''} onChange={set('on_date')} /></Field>;
  return (
    <div className="builder-action">
      <div className="head">
        <span className="n">{index + 1}</span>
        <select className="select" value={a.type} onChange={(e) => onChange({ type: e.target.value })}>{TYPES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <button type="button" className="icon-btn" aria-label="Retirer l'action" onClick={onRemove}><X size={17} /></button>
      </div>
      <div className="g-form">
        {a.type === 'CUSTOMER_DELAY' && (<>{days}
          <Field label="Client" hint="Par défaut : le client aux plus grosses créances."><select className="select" value={a.party_id ?? ''} onChange={set('party_id')}><option value="">Client principal</option>{lists.customers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field></>)}
        {a.type === 'PAY_INVOICE_NOW' && (<>
          <Field label="Facture fournisseur" className="full"><select className="select" value={a.invoice_id ?? ''} onChange={set('invoice_id')}><option value="">Choisir…</option>{invs('PAYABLE').map(invOption)}</select></Field>
          {amount('Montant (facultatif)', 'Vide : tout le reste à payer.')}</>)}
        {a.type === 'COLLECT_INVOICE' && (<>
          <Field label="Facture client" className="full"><select className="select" value={a.invoice_id ?? ''} onChange={set('invoice_id')}><option value="">Choisir…</option>{invs('RECEIVABLE').map(invOption)}</select></Field>
          {amount('Montant (facultatif)', 'Vide : tout le reste dû.')}{date("Date d'encaissement")}</>)}
        {a.type === 'EXPENSE_INCREASE' && (<>
          <Field label="Hausse (%)"><input className="input" inputMode="decimal" value={a.percent ?? ''} onChange={set('percent')} /></Field>
          <Field label="Périmètre"><select className="select" value={a.scope ?? 'RECURRING'} onChange={set('scope')}><option value="RECURRING">Dépenses récurrentes</option><option value="ALL">Toutes les sorties</option></select></Field></>)}
        {(a.type === 'EXCEPTIONAL_EXPENSE' || a.type === 'EXCEPTIONAL_INCOME') && (<>
          {amount('Montant')}{date('Date')}<Field label="Libellé" className="full"><input className="input" maxLength={100} value={a.label ?? ''} onChange={set('label')} /></Field></>)}
        {a.type === 'SUPPLIER_DELAY' && (<>{days}
          <Field label="Fournisseur"><select className="select" value={a.party_id ?? ''} onChange={(e) => onChange({ ...a, party_id: e.target.value, invoice_id: '', amount: '' })}><option value="">Choisir…</option>{lists.suppliers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          <Field label="ou une facture précise" className="full"><select className="select" value={a.invoice_id ?? ''} onChange={(e) => onChange({ ...a, invoice_id: e.target.value, party_id: '' })}><option value="">Toutes les factures du fournisseur</option>{invs('PAYABLE').map(invOption)}</select></Field>
          {a.invoice_id && amount('Montant reporté (facultatif)', 'Vide : toute la facture. Sinon, report partiel.')}</>)}
        {a.type === 'DEFER_RECURRING_FLOW' && (<>{days}
          <Field label="Flux récurrent" className="full"><select className="select" value={a.flow_id ?? ''} onChange={set('flow_id')}><option value="">Choisir…</option>{lists.flows.filter((f) => f.direction === 'OUTFLOW' && f.is_active).map((f) => <option key={f.id} value={f.id}>{f.label} · {money(f.amount)}</option>)}</select></Field>
          <div className="full"><Switch checked={!!a.first_only} onChange={(v) => onChange({ ...a, first_only: v })} label="Seulement la prochaine échéance" /></div></>)}
      </div>
    </div>
  );
}

function Result({ r }) {
  const cur = r.currency;
  const v = VERDICT[r.comparison.verdict];
  const Sum = ({ s, title, after }) => (
    <div className={after ? 'after' : ''}>
      <h4>{title}</h4>
      <div className="kv" style={{ gridTemplateColumns: '1fr 1fr' }}>
        <div><span>Solde minimum</span><b className={toNum(s.min_balance) < 0 ? 'neg' : ''}>{money(s.min_balance, cur)}</b></div>
        <div><span>Date du minimum</span><b>{fdate(s.min_balance_date)}</b></div>
        <div><span>Solde final</span><b>{money(s.closing_balance, cur)}</b></div>
        <div><span>1er jour négatif</span><b>{s.first_negative_date ? fdate(s.first_negative_date) : 'Aucun'}</b></div>
      </div>
      <div style={{ marginTop: 10 }}><Badge tone={TREASURY_STATUS[s.status].tone} dot>{TREASURY_STATUS[s.status].label}</Badge></div>
    </div>
  );
  const delta = toNum(r.comparison.min_balance_delta);
  return (
    <div className="stack">
      <div className={`verdict verdict-${v.tone === 'green' ? 'green' : v.tone === 'red' ? 'red' : 'gray'}`}>
        <div><h3>{v.label}</h3><span className="muted">Variation du solde minimum : </span><span className={delta >= 0 ? 'delta-pos' : 'delta-neg'}>{delta > 0 ? '+' : ''}{money(delta, cur)}</span></div>
        {r.saved && <Badge tone="blue">Scénario enregistré</Badge>}
      </div>
      {[...r.warnings, ...r.notes.map((n) => ({ code: n.info, message: n.info }))].map((w) => <Alert key={w.code + w.message} tone="info">{w.message}</Alert>)}
      <div className="ba"><Sum s={r.before} title="Avant" /><Sum s={r.after} title="Après" after /></div>
      <Card title="Conséquences"><ul className="impact">{r.impact.map((m) => <li key={m}>{m}</li>)}</ul></Card>
      <Card title="Courbe du solde, avant et après"><SimChart rows={r.timeline} currency={cur} /></Card>
      <Card title="Effet de chaque action">
        {r.changes.map((c, i) => <div className="list-item" key={i}><div><b>{c.description}</b><small>{c.affected_flows} flux concerné(s)</small></div><b className="num">{money(c.amount, cur)}</b></div>)}
      </Card>
    </div>
  );
}

function Builder() {
  const loc = useLocation();
  const { data: inv } = useFetch(() => Promise.all([api.get('/invoices', { per_page: 100, direction: 'RECEIVABLE' }), api.get('/invoices', { per_page: 100, direction: 'PAYABLE' })]), []);
  const { data: parties } = useFetch(() => api.get('/parties', { per_page: 100 }), []);
  const { data: flows } = useFetch(() => api.get('/recurring-flows', { is_active: 'true' }), []);
  const [run, busy] = useRunner();
  const [actions, setActions] = useState(() => (loc.state?.actions?.length ? loc.state.actions.map((a) => ({ scope: 'RECURRING', ...a })) : [{ type: 'CUSTOMER_DELAY', delay_days: 15 }]));
  const [horizon, setHorizon] = useState('');
  const [overdue, setOverdue] = useState(false);
  const [save, setSave] = useState(false);
  const [name, setName] = useState('');
  const [result, setResult] = useState(null);

  const lists = useMemo(() => ({
    invoices: (inv ? [...inv[0].items, ...inv[1].items] : []).filter((i) => i.status !== 'PAID'),
    customers: (parties?.items || []).filter((p) => p.kind === 'CUSTOMER'),
    suppliers: (parties?.items || []).filter((p) => p.kind === 'SUPPLIER'),
    flows: flows?.items || [],
  }), [inv, parties, flows]);

  const ready = actions.length > 0 && actions.every(validAction);
  const submit = async () => {
    const body = { actions: actions.map(buildAction), include_overdue_receivables: overdue, save };
    if (horizon) body.horizon = Number(horizon);
    if (save && name.trim()) body.name = name.trim();
    const r = await run(() => api.post('/simulations', body), save ? 'Scénario calculé et enregistré.' : undefined);
    if (r.ok) setResult(r.result.simulation);
  };
  if (!inv || !parties || !flows) return <Loading />;
  return (
    <div className="split">
      <div className="stack">
        <Card title="Hypothèses du scénario" subtitle="Jusqu'à 10 actions, appliquées dans l'ordre. Aucune donnée réelle n'est modifiée.">
          {actions.map((a, i) => <ActionForm key={i} index={i} a={a} lists={lists} onChange={(x) => setActions(actions.map((y, j) => (j === i ? x : y)))} onRemove={() => setActions(actions.filter((_, j) => j !== i))} />)}
          {actions.length < 10 && <Button variant="secondary" icon={Plus} onClick={() => setActions([...actions, { type: 'EXCEPTIONAL_EXPENSE' }])}>Ajouter une hypothèse</Button>}
        </Card>
        <Card title="Paramètres du calcul">
          <div className="form-stack">
            <Field label="Horizon"><select className="select" value={horizon} onChange={(e) => setHorizon(e.target.value)}><option value="">Horizon par défaut de l'entreprise</option>{[7, 30, 60, 90].map((h) => <option key={h} value={h}>{h} jours</option>)}</select></Field>
            <Switch checked={overdue} onChange={setOverdue} label="Inclure les créances échues dans la base" />
            <Switch checked={save} onChange={setSave} label="Enregistrer ce scénario" />
            {save && <Field label="Nom du scénario (facultatif)"><input className="input" maxLength={150} value={name} onChange={(e) => setName(e.target.value)} placeholder="Ex. : Retard du client principal" /></Field>}
            <Button icon={save ? Save : Play} loading={busy} disabled={!ready} onClick={submit}>{save ? 'Calculer et enregistrer' : 'Lancer la simulation'}</Button>
          </div>
        </Card>
      </div>
      <div className="sticky">{result ? <Result r={result} /> : <Card><EmptyState icon={FlaskConical} title="Aucun résultat" text="Définissez vos hypothèses puis lancez la simulation : le solde avant et après s'affiche ici." /></Card>}</div>
    </div>
  );
}

function Saved() {
  const { user, canWrite } = useAuth();
  const [run, busy] = useRunner();
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(null);
  const [del, setDel] = useState(null);
  const { data, error, reload } = useFetch(() => api.get('/simulations', { page, per_page: 12 }), [page]);
  const { data: detail, loading } = useFetch(() => (open ? api.get(`/simulations/${open}`) : Promise.resolve(null)), [open]);
  const remove = async () => { const r = await run(() => api.del(`/simulations/${del}`), 'Scénario supprimé.'); if (r.ok) { setDel(null); if (open === del) setOpen(null); reload(); } };
  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return (
    <div className="split">
      <Card title="Scénarios enregistrés" pad={false}>
        {data.items.length === 0 ? <EmptyState icon={FlaskConical} title="Aucun scénario enregistré" text="Cochez « Enregistrer ce scénario » lors d'une simulation." /> : (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Scénario</th><th>Résultat</th><th className="right">Solde min.</th><th /></tr></thead>
            <tbody>{data.items.map((s) => (
              <tr key={s.id} className="click" onClick={() => setOpen(s.id)}>
                <td><b>{s.name}</b><small className="muted" style={{ display: 'block' }}>{fdatetime(s.created_at)} · {s.horizon_days} jours</small></td>
                <td>{s.verdict && <Badge tone={VERDICT[s.verdict].tone}>{VERDICT[s.verdict].label}</Badge>}</td>
                <td className="right num">{money(s.min_balance_before, null, 0)} vers <b>{money(s.min_balance_after, null, 0)}</b></td>
                <td className="right">{(canWrite || s.created_by_id === user.id) && <button type="button" className="icon-btn" aria-label="Supprimer" onClick={(e) => { e.stopPropagation(); setDel(s.id); }}><Trash2 size={16} /></button>}</td>
              </tr>))}</tbody>
          </table></div>
        )}
      </Card>
      <div className="sticky">{!open ? <Card><EmptyState icon={FlaskConical} title="Sélectionnez un scénario" text="Son résultat figé à la date de calcul s'affichera ici." /></Card>
        : loading || !detail ? <Loading /> : <Result r={detail.simulation.result} />}</div>
      <ConfirmModal open={!!del} onClose={() => setDel(null)} loading={busy} danger title="Supprimer le scénario" text="Cette action est définitive." confirmLabel="Supprimer" onConfirm={remove} />
    </div>
  );
}

export default function Simulations() {
  const loc = useLocation();
  const [tab, setTab] = useState('new');
  return (
    <>
      <PageHeader title="Simulations" subtitle="Testez une hypothèse : le système recalcule les flux prévisionnels et en mesure les conséquences." />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: 'new', label: 'Nouveau scénario' }, { value: 'saved', label: 'Scénarios enregistrés' }]} />
      {tab === 'new' ? <Builder key={loc.key} /> : <Saved />}
    </>
  );
}