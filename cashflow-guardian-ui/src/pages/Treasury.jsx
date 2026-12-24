import { useEffect, useMemo, useState } from 'react';
import { CheckCheck, Pencil, Plus, Repeat, Save, Trash2, Wallet } from 'lucide-react';
import {
  Alert, Badge, Button, Card, ConfirmModal, EmptyState, ErrorState, Field, Kpi, Loading, Modal, PageHeader,
  Segmented, Switch, Tabs,
} from '../components/ui';
import { AgingBars, ForecastChart } from '../components/charts';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';
import { EVENT_KIND, FREQ, TREASURY_STATUS } from '../lib/constants';
import { fdate, fdatetime, isoDay, money, toNum } from '../lib/format';
import { useFetch, useRunner } from '../lib/hooks';

const num = (v) => Number(String(v).replace(',', '.').replace(/\s/g, ''));
const BUCKETS = [['overdue', 'Échues'], ['0_7', '0-7 j'], ['8_30', '8-30 j'], ['31_60', '31-60 j'], ['61_90', '61-90 j'], ['over_90', '> 90 j']];
const SOURCE = { MANUAL: 'Solde saisi', BANK_STATEMENT: 'Dernier relevé bancaire', NONE: 'Aucun solde connu' };

/* ------------------------------------------------------------------ prévision */
function ForecastTab() {
  const [o, setO] = useState({ horizon: '30', rd: 0, pd: 0, overdue: false, rec: true });
  const { data: settings } = useFetch(() => api.get('/company/settings'), []);
  const { data: fc, loading, error, reload } = useFetch(
    () => api.get('/treasury/forecast', {
      horizon: o.horizon, receivable_delay_days: o.rd, payable_delay_days: o.pd,
      include_overdue_receivables: o.overdue, include_recurring: o.rec,
    }), [JSON.stringify(o)]);
  const { data: hz } = useFetch(() => api.get('/treasury/forecast/summary'), []);
  const set = (k, v) => setO((s) => ({ ...s, [k]: v }));

  const th = settings && { low: settings.settings.low_balance_threshold, critical: settings.settings.critical_balance_threshold };
  if (error && !fc) return <ErrorState error={error} onRetry={reload} />;
  if (!fc) return <Loading />;
  const cur = fc.currency;
  const s = fc.summary;
  const st = TREASURY_STATUS[s.status];
  const rows = fc.timeline.filter((e) => e.events.length);

  return (
    <div className="stack" style={{ opacity: loading ? 0.7 : 1 }}>
      <Card title="Hypothèses du scénario" subtitle="Ces paramètres modifient uniquement l'affichage : rien n'est enregistré.">
        <div className="toolbar" style={{ margin: 0 }}>
          <Segmented value={o.horizon} onChange={(v) => set('horizon', v)} options={[7, 30, 60, 90].map((h) => ({ value: String(h), label: `${h} jours` }))} />
          <Field label="Retard des clients (jours)"><input className="input" style={{ width: 120 }} type="number" min="0" max="365" value={o.rd} onChange={(e) => set('rd', Math.max(0, Number(e.target.value) || 0))} /></Field>
          <Field label="Délai fournisseurs (jours)"><input className="input" style={{ width: 120 }} type="number" min="0" max="365" value={o.pd} onChange={(e) => set('pd', Math.max(0, Number(e.target.value) || 0))} /></Field>
          <Switch checked={o.overdue} onChange={(v) => set('overdue', v)} label="Inclure les créances échues" />
          <Switch checked={o.rec} onChange={(v) => set('rec', v)} label="Flux récurrents" />
        </div>
      </Card>
      {[...fc.warnings].map((w) => <Alert key={w.code + w.message} tone="warn">{w.message}</Alert>)}

      <div className="grid-4">
        <Kpi label="Solde de départ" icon={Wallet} tone="navy" value={money(s.opening_balance, cur)} sub={fc.balance.known ? SOURCE[fc.balance.source] : 'Solde inconnu'} />
        <Kpi label={`Solde à ${s.horizon_days} jours`} icon={Wallet} tone="teal" value={money(s.closing_balance, cur)} sub={`Flux net ${money(s.net_flow, cur)}`} />
        <Kpi label="Solde minimum" icon={Wallet} tone={toNum(s.min_balance) < 0 ? 'red' : 'orange'} value={money(s.min_balance, cur)} sub={`Le ${fdate(s.min_balance_date)}`} />
        <Kpi label="Statut" icon={Wallet} tone={st.tone === 'green' ? 'teal' : st.tone} value={st.label} sub={s.first_negative_date ? `Premier jour négatif : ${fdate(s.first_negative_date)}` : 'Aucun jour négatif'} />
      </div>

      <Card title="Courbe du solde prévisionnel" subtitle="Solde de fin de journée, créances et dettes placées à leur échéance">
        <ForecastChart points={fc.timeline} thresholds={th} currency={cur} height={320} />
      </Card>

      {hz && (
        <Card title="Comparaison des horizons">
          <div className="grid-4">
            {Object.entries(hz.horizons).sort((a, b) => a[0] - b[0]).map(([h, x]) => (
              <div className="hz" key={h}><span>{h} jours</span><b className={toNum(x.closing_balance) < 0 ? 'neg' : ''}>{money(x.closing_balance, cur)}</b>
                <span>Minimum {money(x.min_balance, cur)}</span><div><Badge tone={TREASURY_STATUS[x.status].tone}>{TREASURY_STATUS[x.status].label}</Badge></div></div>
            ))}
          </div>
        </Card>
      )}

      <Card title="Flux prévus jour par jour" pad={false}>
        {rows.length === 0 ? <EmptyState icon={Repeat} title="Aucun flux prévu" text="Validez des factures ou créez des flux récurrents." /> : (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Date</th><th>Événements</th><th className="right">Entrées</th><th className="right">Sorties</th><th className="right">Solde</th></tr></thead>
            <tbody>{rows.map((e) => (
              <tr key={e.date}>
                <td className="num">{fdate(e.date)}</td>
                <td>{e.events.map((ev, i) => <div key={i}><Badge tone={toNum(ev.amount) < 0 ? 'orange' : 'green'}>{EVENT_KIND[ev.kind] || ev.kind}</Badge> <span>{ev.label}</span>{ev.overdue && <small className="neg"> (échu)</small>}</div>)}</td>
                <td className="right num pos">{toNum(e.inflow) ? money(e.inflow, cur) : '—'}</td>
                <td className="right num neg">{toNum(e.outflow) ? money(e.outflow, cur) : '—'}</td>
                <td className={`right num ${toNum(e.balance) < 0 ? 'neg' : ''}`}><b>{money(e.balance, cur)}</b></td>
              </tr>))}</tbody>
          </table></div>
        )}
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------------ solde réel */
function BalanceTab() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const { data: pos, error, reload } = useFetch(() => api.get('/treasury/position'), []);
  const { data: snaps, reload: reloadSnaps } = useFetch(() => api.get('/treasury/balance/snapshots'), []);
  const [amount, setAmount] = useState('');
  const [asOf, setAsOf] = useState(isoDay(0));
  const [note, setNote] = useState('');
  const [del, setDel] = useState(null);

  if (error && !pos) return <ErrorState error={error} onRetry={reload} />;
  if (!pos) return <Loading />;
  const cur = pos.currency;
  const b = pos.balance;
  const bucket = (side) => BUCKETS.map(([k, label]) => ({ label, value: toNum(side.buckets[k]) || 0, overdue: k === 'overdue' }));

  const save = async () => {
    const r = await run(() => api.post('/treasury/balance', { amount: num(amount), as_of: asOf, ...(note.trim() ? { note: note.trim() } : {}) }), 'Solde enregistré.');
    if (r.ok) { setAmount(''); setNote(''); reload(); reloadSnaps(); }
  };
  const remove = async () => {
    const r = await run(() => api.del(`/treasury/balance/snapshots/${del}`), 'Solde supprimé.');
    if (r.ok) { setDel(null); reload(); reloadSnaps(); }
  };

  return (
    <div className="stack">
      {pos.warnings.map((w) => <Alert key={w.code + w.message} tone="warn">{w.message}</Alert>)}
      <div className="g-2-1">
        <Card title="Trésorerie réelle" subtitle="Argent actuellement disponible : solde de référence plus mouvements postérieurs">
          <div className="balance-hero">
            <b className="big">{b.known ? money(b.amount, cur) : 'Non renseignée'}</b>
            <Badge tone={b.known ? 'blue' : 'gray'}>{SOURCE[b.source]}</Badge>
          </div>
          {b.known && (
            <div className="mini">
              <div><span>Solde de référence</span><b>{money(b.anchor_amount, cur)}</b></div>
              <div><span>Date de référence</span><b>{fdate(b.anchor_date)}</b></div>
              <div><span>Mouvements depuis</span><b>{money(b.movements_since_anchor, cur)}</b></div>
              <div><span>Position nette</span><b>{money(pos.net_position, cur)}</b></div>
            </div>
          )}
          <div className="mini">
            <div><span>Reçu (30 jours)</span><b className="pos">{money(pos.last_30_days.received, cur)}</b></div>
            <div><span>Payé (30 jours)</span><b className="neg">{money(pos.last_30_days.paid, cur)}</b></div>
            <div><span>Net (30 jours)</span><b>{money(pos.last_30_days.net, cur)}</b></div>
          </div>
        </Card>
        {canWrite && (
          <Card title="Saisir le solde actuel" subtitle="Utile tant qu'aucun relevé n'est importé, ou pour corriger un écart.">
            <div className="form-stack">
              <Field label="Montant (négatif si découvert)"><input className="input" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="20 000,000" /></Field>
              <Field label="Solde à la fin du jour"><input className="input" type="date" max={isoDay(0)} value={asOf} onChange={(e) => setAsOf(e.target.value)} /></Field>
              <Field label="Note (facultatif)"><input className="input" maxLength={255} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
              <Button icon={Save} loading={busy} disabled={amount === '' || Number.isNaN(num(amount)) || !asOf} onClick={save}>Enregistrer le solde</Button>
            </div>
          </Card>
        )}
      </div>

      <div className="grid-2">
        {[['Créances clients', pos.receivables, 'teal'], ['Dettes fournisseurs', pos.payables, 'orange']].map(([title, side]) => (
          <Card key={title} title={title} subtitle={`${side.count} facture(s) ouverte(s), ${side.overdue_count} échue(s)`}>
            <b style={{ fontFamily: 'Manrope', fontSize: 22, color: 'var(--navy)' }}>{money(side.total, cur)}</b>
            <AgingBars buckets={bucket(side)} currency={cur} />
          </Card>
        ))}
      </div>

      <Card title="Historique des soldes saisis" pad={false}>
        {!snaps ? <Loading /> : snaps.items.length === 0 ? <EmptyState icon={Wallet} title="Aucun solde saisi" /> : (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Date du solde</th><th className="right">Montant</th><th>Note</th><th>Saisi le</th><th /></tr></thead>
            <tbody>{snaps.items.map((s) => (
              <tr key={s.id}><td className="num">{fdate(s.as_of)}</td><td className="right num"><b>{money(s.amount, cur)}</b></td><td>{s.note || '—'}</td><td className="num">{fdatetime(s.created_at)}</td>
                <td className="right">{canWrite && <button type="button" className="icon-btn" aria-label="Supprimer" onClick={() => setDel(s.id)}><Trash2 size={16} /></button>}</td></tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>
      <ConfirmModal open={!!del} onClose={() => setDel(null)} loading={busy} danger title="Supprimer ce solde" text="Le solde de référence reviendra au précédent ou au dernier relevé bancaire." confirmLabel="Supprimer" onConfirm={remove} />
    </div>
  );
}

/* ------------------------------------------------------------------ flux récurrents */
function FlowModal({ flow, onClose, onSaved }) {
  const [run, busy] = useRunner();
  const creating = !flow.id;
  const [f, setF] = useState({ label: '', direction: 'OUTFLOW', amount: '', frequency: 'MONTHLY', start_date: isoDay(0), end_date: '', category: '', ...flow, amount: flow.amount ?? '', end_date: flow.end_date ?? '', category: flow.category ?? '' });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const valid = f.label.trim().length >= 2 && num(f.amount) > 0 && f.start_date && (!f.end_date || f.end_date >= f.start_date);

  const save = async () => {
    const body = { label: f.label.trim(), direction: f.direction, amount: num(f.amount), frequency: f.frequency, start_date: f.start_date,
      end_date: f.end_date || null, category: f.category.trim() || null };
    if (creating) { if (!body.end_date) delete body.end_date; if (!body.category) delete body.category; }
    const r = await run(() => (creating ? api.post('/recurring-flows', body) : api.patch(`/recurring-flows/${flow.id}`, body)), creating ? 'Flux créé.' : 'Flux mis à jour.');
    if (r.ok) { onSaved(); onClose(); }
  };
  return (
    <Modal open onClose={onClose} title={creating ? 'Nouveau flux récurrent' : 'Modifier le flux'} width={560}
      footer={<><Button variant="secondary" onClick={onClose}>Annuler</Button><Button loading={busy} disabled={!valid} onClick={save}>Enregistrer</Button></>}>
      <div className="g-form">
        <Field label="Libellé" className="full"><input className="input" maxLength={150} value={f.label} onChange={set('label')} placeholder="Loyer, salaires, abonnement..." /></Field>
        <Field label="Sens"><select className="select" value={f.direction} onChange={set('direction')}><option value="OUTFLOW">Sortie (dépense)</option><option value="INFLOW">Entrée (encaissement)</option></select></Field>
        <Field label="Montant"><input className="input" inputMode="decimal" value={f.amount} onChange={set('amount')} /></Field>
        <Field label="Fréquence"><select className="select" value={f.frequency} onChange={set('frequency')}>{Object.entries(FREQ).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        <Field label="Catégorie (facultatif)" hint="Les salaires, loyers et charges ne sont jamais proposés au report."><input className="input" maxLength={50} value={f.category} onChange={set('category')} /></Field>
        <Field label="Première échéance"><input className="input" type="date" value={f.start_date} onChange={set('start_date')} /></Field>
        <Field label="Date de fin (facultatif)"><input className="input" type="date" min={f.start_date} value={f.end_date} onChange={set('end_date')} /></Field>
      </div>
    </Modal>
  );
}

function RecurringTab() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const { data, error, reload } = useFetch(() => api.get('/recurring-flows'), []);
  const [modal, setModal] = useState(null);
  const [del, setDel] = useState(null);
  const toggle = async (fl) => { const r = await run(() => api.patch(`/recurring-flows/${fl.id}`, { is_active: !fl.is_active })); if (r.ok) reload(); };
  const remove = async () => { const r = await run(() => api.del(`/recurring-flows/${del}`), 'Flux supprimé.'); if (r.ok) { setDel(null); reload(); } };

  return (
    <>
      <div className="toolbar"><span className="muted">Loyers, salaires, abonnements, encaissements réguliers : ils alimentent la prévision.</span><div className="grow" />
        {canWrite && <Button icon={Plus} onClick={() => setModal({})}>Nouveau flux</Button>}</div>
      <Card pad={false}>
        {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : data.items.length === 0 ? (
          <EmptyState icon={Repeat} title="Aucun flux récurrent" text="Déclarez vos charges fixes pour obtenir une prévision réaliste." action={canWrite && <Button icon={Plus} onClick={() => setModal({})}>Ajouter un flux</Button>} />
        ) : (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Libellé</th><th>Sens</th><th>Fréquence</th><th className="right">Montant</th><th>Prochaines dates</th><th>Actif</th><th /></tr></thead>
            <tbody>{data.items.map((x) => (
              <tr key={x.id} style={{ opacity: x.is_active ? 1 : 0.55 }}>
                <td><b>{x.label}</b>{x.category && <small className="muted" style={{ display: 'block' }}>{x.category}</small>}</td>
                <td><Badge tone={x.direction === 'INFLOW' ? 'green' : 'orange'}>{x.direction === 'INFLOW' ? 'Entrée' : 'Sortie'}</Badge></td>
                <td>{FREQ[x.frequency]}</td><td className="right num"><b>{money(x.amount)}</b></td>
                <td className="num">{x.next_occurrences.map(fdate).join(' · ') || '—'}</td>
                <td>{canWrite ? <Switch checked={x.is_active} onChange={() => toggle(x)} /> : <Badge tone={x.is_active ? 'green' : 'gray'}>{x.is_active ? 'Oui' : 'Non'}</Badge>}</td>
                <td className="right">{canWrite && <><button type="button" className="icon-btn" aria-label="Modifier" onClick={() => setModal(x)}><Pencil size={16} /></button><button type="button" className="icon-btn" aria-label="Supprimer" onClick={() => setDel(x.id)}><Trash2 size={16} /></button></>}</td>
              </tr>))}</tbody>
          </table></div>
        )}
      </Card>
      {modal && <FlowModal flow={modal} onClose={() => setModal(null)} onSaved={reload} />}
      <ConfirmModal open={!!del} onClose={() => setDel(null)} loading={busy} danger title="Supprimer le flux" text="Il ne sera plus pris en compte dans les prévisions." confirmLabel="Supprimer" onConfirm={remove} />
    </>
  );
}

/* ------------------------------------------------------------------ rapprochement */
const CONF = { HIGH: { label: 'Forte', tone: 'green' }, MEDIUM: { label: 'Moyenne', tone: 'yellow' }, LOW: { label: 'Faible', tone: 'gray' } };

function ReconcileTab() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const { data, error, reload } = useFetch(() => api.get('/treasury/reconciliation/suggestions'), []);
  const [sel, setSel] = useState(new Set());
  const keyOf = (s) => `${s.transaction.id}|${s.invoice.id}`;
  useEffect(() => { if (data) setSel(new Set(data.items.filter((s) => s.confidence === 'HIGH').map(keyOf))); }, [data]);
  const chosen = useMemo(() => (data?.items || []).filter((s) => sel.has(keyOf(s))), [data, sel]);

  const toggle = (k) => setSel((s) => { const n = new Set(s); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const apply = async () => {
    const matches = chosen.map((s) => ({ transaction_id: s.transaction.id, invoice_id: s.invoice.id }));
    const r = await run(() => api.post('/treasury/reconciliation/apply', { matches }), `${matches.length} rapprochement(s) appliqué(s).`);
    if (r.ok) reload();
  };

  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return (
    <>
      <Alert tone="info" title="Rapprochement bancaire">Le système propose des associations entre vos transactions et vos factures ouvertes. Rien n'est appliqué sans votre accord : les suggestions à forte confiance sont pré-cochées.</Alert>
      <div style={{ height: 16 }} />
      <Card pad={false}>
        {data.items.length === 0 ? <EmptyState icon={CheckCheck} title="Aucune suggestion" text="Toutes les transactions utilisables sont déjà rapprochées, ou aucune facture n'est ouverte." /> : (
          <>
            <div className="table-wrap"><table className="table">
              <thead><tr>{canWrite && <th className="sel-cell" />}<th>Transaction</th><th>Facture</th><th className="right">Montant</th><th>Confiance</th></tr></thead>
              <tbody>{data.items.map((s) => {
                const k = keyOf(s);
                return (
                  <tr key={k}>
                    {canWrite && <td><input className="check" type="checkbox" checked={sel.has(k)} onChange={() => toggle(k)} aria-label="Sélectionner" /></td>}
                    <td><b>{s.transaction.description || 'Sans libellé'}</b><small className="muted" style={{ display: 'block' }}>{fdate(s.transaction.date)} · disponible {money(s.transaction.available)}</small></td>
                    <td><b>{s.invoice.number}</b> · {s.invoice.party}<small className="muted" style={{ display: 'block' }}>Reste {money(s.invoice.remaining)} · échéance {fdate(s.invoice.due_date)}</small></td>
                    <td className="right num"><b>{money(s.amount)}</b></td>
                    <td><Badge tone={CONF[s.confidence].tone} dot>{CONF[s.confidence].label}</Badge><small className="muted" style={{ display: 'block' }}>{s.reason}</small></td>
                  </tr>);
              })}</tbody>
            </table></div>
            {canWrite && <div className="pager"><span>{chosen.length} sélectionné(s)</span><Button icon={CheckCheck} loading={busy} disabled={!chosen.length} onClick={apply}>Appliquer la sélection</Button></div>}
          </>
        )}
      </Card>
    </>
  );
}

export default function Treasury() {
  const [tab, setTab] = useState('forecast');
  return (
    <>
      <PageHeader title="Trésorerie" subtitle="Trésorerie réelle, flux prévisionnels et trésorerie prévisionnelle : Solde(t) = Solde(t-1) + Entrées(t) - Sorties(t)." />
      <Tabs value={tab} onChange={setTab} tabs={[
        { value: 'forecast', label: 'Prévision' }, { value: 'balance', label: 'Solde et position' },
        { value: 'recurring', label: 'Flux récurrents' }, { value: 'reconcile', label: 'Rapprochement' }]} />
      {tab === 'forecast' && <ForecastTab />}
      {tab === 'balance' && <BalanceTab />}
      {tab === 'recurring' && <RecurringTab />}
      {tab === 'reconcile' && <ReconcileTab />}
    </>
  );
}