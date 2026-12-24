import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Check, FlaskConical, Lightbulb, Loader2, Sparkles, X } from 'lucide-react';
import {
  Alert, Badge, Button, Card, EmptyState, ErrorState, Field, Loading, Modal, PageHeader, Pagination, Switch, Tabs,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';
import { OUTCOME, RECO_KIND, RECO_STATUS } from '../lib/constants';
import { fdate, fdatetime, money, toNum } from '../lib/format';
import { useFetch, useRunner } from '../lib/hooks';

function Item({ r, cur, canWrite, onDecide }) {
  const nav = useNavigate();
  const st = RECO_STATUS[r.status];
  const s = r.simulation;
  return (
    <div className={`reco ${r.in_plan ? 'plan' : ''}`}>
      <div className="row" style={{ flexWrap: 'wrap' }}>
        <Badge tone="navy">{RECO_KIND[r.kind]}</Badge>
        {r.in_plan && <Badge tone="orange">Dans le plan</Badge>}
        <Badge tone={st.tone} dot>{st.label}</Badge>
        {!r.simulated && <Badge tone="gray">Non simulée</Badge>}
      </div>
      <h4>{r.title}</h4>
      <p>{r.llm_explanation || r.rationale}</p>
      {r.llm_explanation && <small className="muted">Justification rédigée par le modèle local à partir des faits vérifiés.</small>}
      {s && (
        <div className="ba" style={{ marginTop: 12 }}>
          <div><h4>Sans cette action</h4><b className={toNum(s.before.min_balance) < 0 ? 'neg' : ''}>{money(s.before.min_balance, cur)}</b><small className="muted" style={{ display: 'block' }}>solde minimum prévu</small></div>
          <div className="after"><h4>Avec cette action</h4><b className={toNum(s.after.min_balance) < 0 ? 'neg' : 'pos'}>{money(s.after.min_balance, cur)}</b><small className="muted" style={{ display: 'block' }}>{s.resolves ? 'le déficit est levé' : `amélioration de ${money(s.improvement, cur)}`}</small></div>
        </div>
      )}
      <div className="row" style={{ marginTop: 14, flexWrap: 'wrap' }}>
        {r.simulated && r.actions.length > 0 && <Button size="sm" variant="secondary" icon={FlaskConical} onClick={() => nav('/simulations', { state: { actions: r.actions } })}>Rejouer dans le simulateur</Button>}
        {canWrite && r.status === 'PROPOSED' && <>
          <Button size="sm" icon={Check} onClick={() => onDecide(r, 'accept')}>Accepter</Button>
          <Button size="sm" variant="danger" icon={X} onClick={() => onDecide(r, 'reject')}>Rejeter</Button>
        </>}
        {r.decided_at && <span className="muted" style={{ fontSize: 12.5 }}>Décision le {fdatetime(r.decided_at)}{r.decision_note ? ` · ${r.decision_note}` : ''}</span>}
      </div>
    </div>
  );
}

function Current() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const [explain, setExplain] = useState(false);
  const [decide, setDecide] = useState(null);
  const [note, setNote] = useState('');
  const { data, error, reload } = useFetch(
    () => api.get('/recommendations/runs/latest').then((r) => ({ run: r.run })).catch((e) => (e.status === 404 ? { run: null } : Promise.reject(e))), []);
  const r = data?.run;
  const pending = r?.explanation_status === 'PENDING';
  useEffect(() => {
    if (!pending) return undefined;
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [pending, reload]);

  const generate = async () => {
    const x = await run(() => api.post('/recommendations/generate', explain ? { explain: true } : undefined), 'Recommandations générées.');
    if (x.ok) reload();
  };
  const requestExplain = async () => { const x = await run(() => api.post(`/recommendations/runs/${r.id}/explain`), 'Justification demandée.'); if (x.ok) reload(); };
  const submit = async () => {
    const x = await run(() => api.post(`/recommendations/${decide.item.id}/${decide.kind}`, note.trim() ? { note: note.trim() } : {}),
      decide.kind === 'accept' ? 'Recommandation acceptée.' : 'Recommandation rejetée.');
    if (x.ok) { setDecide(null); setNote(''); reload(); }
  };

  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const cur = r?.situation?.currency || 'TND';
  const out = r ? OUTCOME[r.outcome] : null;
  return (
    <div className="stack">
      {canWrite && (
        <Card><div className="row-between">
          <div><b>Générer un plan d'action</b><div className="muted">Chaque proposition est testée par le simulateur, et celles qui n'améliorent rien sont écartées.</div></div>
          <div className="row"><Switch checked={explain} onChange={setExplain} label="Justification par le modèle local" /><Button icon={Lightbulb} variant="accent" loading={busy} onClick={generate}>Générer</Button></div>
        </div></Card>
      )}
      {!r ? <Card><EmptyState icon={Lightbulb} title="Aucune recommandation" text="Générez un plan à partir de vos prévisions et de vos risques." /></Card> : (
        <>
          {r.warnings.map((w) => <Alert key={w.code + w.message} tone="warn">{w.message}</Alert>)}
          <Card title="Synthèse" subtitle={`Génération du ${fdate(r.as_of)} · référence ${r.reference === 'STRESS' ? `scénario de stress (${r.situation.stress_delay_days} j de retard client)` : 'prévision de base'}`} action={<Badge tone={out.tone} dot>{out.label}</Badge>}>
            <p style={{ marginTop: 0, fontWeight: 500 }}>{r.explanation?.summary || r.summary}</p>
            {r.plan && (
              <div className="ba">
                <div><h4>Sans le plan</h4><b className="neg">{money(r.plan.before.min_balance, cur)}</b><small className="muted" style={{ display: 'block' }}>solde minimum prévu</small></div>
                <div className="after"><h4>Avec le plan ({r.plan.keys.length} action(s))</h4><b className={toNum(r.plan.after.min_balance) < 0 ? 'neg' : 'pos'}>{money(r.plan.after.min_balance, cur)}</b>
                  <small className="muted" style={{ display: 'block' }}>{r.plan.resolved ? 'le risque est levé' : `il resterait ${money(r.plan.residual_gap, cur)} à couvrir`}</small></div>
              </div>
            )}
            <p className="muted" style={{ margin: '14px 0 0', fontSize: 12.5 }}>Ce sont des simulations, pas des opérations réelles. Accepter une recommandation enregistre votre décision sans déclencher de paiement.</p>
          </Card>
          {pending && <span className="pending"><Loader2 size={16} className="spin" /> Justification en cours de rédaction…</span>}
          {canWrite && !pending && r.items.length > 0 && <div><Button size="sm" variant="secondary" icon={Sparkles} loading={busy} onClick={requestExplain}>{r.explanation ? 'Régénérer la justification' : 'Rédiger la justification (modèle local)'}</Button></div>}
          {r.explanation?.warnings?.map((w) => <Alert key={w} tone="warn">{w}</Alert>)}
          {r.items.length === 0 ? <Card><EmptyState icon={Lightbulb} title="Aucune action à proposer" text={r.summary} /></Card> :
            r.items.map((it) => <Item key={it.id} r={it} cur={cur} canWrite={canWrite} onDecide={(item, kind) => setDecide({ item, kind })} />)}
        </>
      )}
      <Modal open={!!decide} onClose={() => setDecide(null)} title={decide?.kind === 'accept' ? 'Accepter la recommandation' : 'Rejeter la recommandation'} width={480}
        footer={<><Button variant="secondary" onClick={() => setDecide(null)}>Annuler</Button><Button variant={decide?.kind === 'accept' ? 'primary' : 'danger'} loading={busy} onClick={submit}>Confirmer</Button></>}>
        <p className="muted" style={{ marginTop: 0 }}>{decide?.item.title}</p>
        <Field label="Note de décision (facultatif)"><textarea className="textarea" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      </Modal>
    </div>
  );
}

function Decisions() {
  const [status, setStatus] = useState('ACCEPTED');
  const [page, setPage] = useState(1);
  const { data, error, reload } = useFetch(() => api.get('/recommendations', { page, per_page: 10, status }), [page, status]);
  useEffect(() => setPage(1), [status]);
  return (
    <>
      <Tabs value={status} onChange={setStatus} tabs={[{ value: 'ACCEPTED', label: 'Acceptées' }, { value: 'REJECTED', label: 'Rejetées' }, { value: 'SUPERSEDED', label: 'Remplacées' }]} />
      {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : data.items.length === 0 ? <Card><EmptyState icon={Lightbulb} title="Aucune recommandation" /></Card> : (
        <div className="stack-sm">
          {data.items.map((it) => <Item key={it.id} r={it} cur="TND" canWrite={false} onDecide={() => {}} />)}
          <Card pad={false}><Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} /></Card>
        </div>
      )}
    </>
  );
}

function Runs() {
  const [page, setPage] = useState(1);
  const { data, error, reload } = useFetch(() => api.get('/recommendations/runs', { page, per_page: 12 }), [page]);
  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return (
    <Card pad={false}>
      {data.items.length === 0 ? <EmptyState icon={Lightbulb} title="Aucune génération" /> : (
        <>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Date</th><th>Référence</th><th>Résultat</th><th>Synthèse</th></tr></thead>
            <tbody>{data.items.map((x) => (
              <tr key={x.id}><td className="num">{fdate(x.as_of)}</td><td>{x.reference === 'STRESS' ? 'Stress' : 'Base'}</td>
                <td><Badge tone={OUTCOME[x.outcome].tone} dot>{OUTCOME[x.outcome].label}</Badge></td><td style={{ maxWidth: 520 }}>{x.summary}</td></tr>))}</tbody>
          </table></div>
          <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
        </>
      )}
    </Card>
  );
}

export default function Recommendations() {
  const [tab, setTab] = useState('current');
  return (
    <>
      <PageHeader title="Recommandations" subtitle="Actions proposées pour améliorer la trésorerie, testées par simulation et validées par un humain." />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: 'current', label: 'Plan actuel' }, { value: 'decisions', label: 'Décisions' }, { value: 'runs', label: 'Générations' }]} />
      {tab === 'current' && <Current />}
      {tab === 'decisions' && <Decisions />}
      {tab === 'runs' && <Runs />}
    </>
  );
}