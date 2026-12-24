import { useEffect, useState } from 'react';
import { CheckCircle2, ChevronDown, ChevronRight, Eye, Loader2, ShieldAlert, Sparkles } from 'lucide-react';
import {
  Alert, Badge, Button, Card, EmptyState, ErrorState, Field, Loading, Modal, PageHeader, Pagination, Switch, Tabs,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';
import { ALERT_STATUS, RISK_TYPES, SEVERITY } from '../lib/constants';
import { fdate, fdatetime, fmtValue, keyLabel } from '../lib/format';
import { useFetch, useRunner } from '../lib/hooks';

const SKIP = new Set(['id', 'ref_id', 'document_id', 'assessment_id', 'kind']);

function Pairs({ obj, currency }) {
  return (
    <div className="chips">
      {Object.entries(obj).filter(([k, v]) => !SKIP.has(k) && v !== null && typeof v !== 'object').map(([k, v]) => (
        <span className="chip" key={k}>{keyLabel(k)} : <b>{fmtValue(k, v, currency)}</b></span>
      ))}
    </div>
  );
}

function RiskItem({ risk, currency, actions, status }) {
  const [open, setOpen] = useState(false);
  const sev = SEVERITY[risk.severity];
  const Chev = open ? ChevronDown : ChevronRight;
  return (
    <div className="accordion">
      <button type="button" className="accordion-head" onClick={() => setOpen((v) => !v)}>
        <span className={`sev-bar sev-${risk.severity}`} />
        <div className="t"><b>{risk.title}</b><small>{(risk.type || risk.risk_type) && RISK_TYPES[risk.type || risk.risk_type]}{status ? ` · ${ALERT_STATUS[status].label}` : ''}</small></div>
        <Badge tone={sev.tone} dot>{sev.label}</Badge><Chev size={18} className="muted" />
      </button>
      {open && (
        <div className="accordion-body">
          <p style={{ margin: '12px 0 6px' }}>{risk.message}</p>
          {risk.rule && <div className="rule"><b>Règle appliquée :</b> {risk.rule}</div>}
          {risk.metrics && Object.keys(risk.metrics).length > 0 && (<><h4 style={{ fontSize: 13, marginTop: 12 }}>Indicateurs</h4><Pairs obj={risk.metrics} currency={currency} /></>)}
          {risk.evidence?.length > 0 && (
            <>
              <h4 style={{ fontSize: 13, marginTop: 12 }}>Éléments concernés</h4>
              <div className="evidence">{risk.evidence.map((e, i) => <Pairs key={i} obj={e} currency={currency} />)}</div>
            </>
          )}
          {actions && <div className="row" style={{ marginTop: 14 }}>{actions}</div>}
        </div>
      )}
    </div>
  );
}

function Explanation({ a, canWrite, onRequest, busy }) {
  const e = a.explanation;
  const pending = a.explanation_status === 'PENDING';
  return (
    <Card title="Explication de l'agent d'investigation" subtitle="Le niveau de risque est calculé par des règles ; l'agent explique et recoupe les faits."
      action={canWrite && !pending && <Button size="sm" variant="secondary" icon={Sparkles} loading={busy} onClick={onRequest}>{e ? 'Régénérer' : 'Générer'}</Button>}>
      {pending && <span className="pending"><Loader2 size={16} className="spin" /> Analyse en cours, cette page se met à jour automatiquement.</span>}
      {!pending && !e && <p className="muted" style={{ margin: 0 }}>Aucune explication générée pour cette analyse.</p>}
      {!pending && e?.error && <Alert tone="danger">{e.error}</Alert>}
      {!pending && e?.summary && (
        <>
          <p style={{ marginTop: 0, fontWeight: 500 }}>{e.summary}</p>
          {e.explanations.map((x) => (
            <div className="list-item" key={x.fingerprint}>
              <div><b>{x.title}</b><p style={{ margin: '4px 0 0', color: '#3C4F68' }}>{x.text}</p></div>
              <Badge tone={x.source === 'llm' ? 'blue' : 'gray'}>{x.source === 'llm' ? 'Modèle local' : 'Règles'}</Badge>
            </div>
          ))}
          {e.warnings?.length > 0 && <div style={{ marginTop: 12 }}>{e.warnings.map((w) => <Alert key={w} tone="warn">{w}</Alert>)}</div>}
        </>
      )}
    </Card>
  );
}

function Latest() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const [explain, setExplain] = useState(false);
  const { data, error, reload } = useFetch(
    () => api.get('/risks/assessments/latest').then((r) => ({ a: r.assessment })).catch((e) => (e.status === 404 ? { a: null } : Promise.reject(e))), []);
  const a = data?.a;
  const pending = a?.explanation_status === 'PENDING';
  useEffect(() => {
    if (!pending) return undefined;
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [pending, reload]);

  const analyze = async () => {
    const r = await run(() => api.post('/risks/analyze', explain ? { explain: true } : undefined), 'Analyse terminée.');
    if (r.ok) reload();
  };
  const requestExplain = async () => {
    const r = await run(() => api.post(`/risks/assessments/${a.id}/explain`), "Explication demandée.");
    if (r.ok) reload();
  };

  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const level = a ? SEVERITY[a.level] : null;
  return (
    <div className="stack">
      {canWrite && (
        <Card><div className="row-between">
          <div><b>Lancer une nouvelle analyse</b><div className="muted">Recalcule tous les détecteurs à partir des données du jour.</div></div>
          <div className="row"><Switch checked={explain} onChange={setExplain} label="Avec explication de l'agent" /><Button icon={ShieldAlert} loading={busy} onClick={analyze}>Analyser</Button></div>
        </div></Card>
      )}
      {!a ? <Card><EmptyState icon={ShieldAlert} title="Aucune analyse" text="Lancez une première analyse pour détecter les risques de trésorerie." /></Card> : (
        <>
          {a.warnings.map((w) => <Alert key={w.code + w.message} tone="warn">{w.message}</Alert>)}
          <div className="grid-3">
            <Card title="Niveau global"><div className="level-big" style={{ margin: 0 }}><div className={`level-dot bg-${level.tone}`}><ShieldAlert size={26} /></div>
              <div><div style={{ fontFamily: 'Manrope', fontSize: 24, fontWeight: 800, color: 'var(--navy)' }}>{level.label}</div><span className="muted">Analyse du {fdate(a.as_of)}</span></div></div></Card>
            <Card title="Score de risque"><div className="score">{a.score}<span className="muted" style={{ fontSize: 16 }}> / 100</span></div><div className="progress" style={{ marginTop: 10 }}><i style={{ width: `${a.score}%`, background: a.score >= 60 ? 'var(--red)' : a.score >= 25 ? 'var(--orange)' : 'var(--teal)' }} /></div></Card>
            <Card title="Risques détectés"><div className="score">{a.risk_count}</div><span className="muted">sur un horizon de {a.horizon_days} jours</span></Card>
          </div>
          <Card title="Risques de cette analyse" subtitle="Ouvrez un risque pour voir la règle déclenchée, les chiffres et les factures concernées.">
            {a.risks.length === 0 ? <Alert tone="success">Aucun risque détecté.</Alert> : a.risks.map((r) => <RiskItem key={r.fingerprint} risk={r} currency={a.balance?.currency || 'TND'} />)}
          </Card>
          {a.stress && <Card title="Scénario de stress" subtitle={`Tous les clients paient avec ${a.stress_delay_days} jour(s) de retard`}>
            <div className="mini" style={{ margin: 0, padding: 0, border: 0 }}>
              <div><span>Solde minimum simulé</span><b className={Number(a.stress.min_balance) < 0 ? 'neg' : ''}>{fmtValue('x', a.stress.min_balance, '')}</b></div>
              <div><span>Premier jour négatif</span><b>{a.stress.first_negative_date ? fdate(a.stress.first_negative_date) : 'Aucun'}</b></div>
            </div></Card>}
          <Explanation a={a} canWrite={canWrite} onRequest={requestExplain} busy={busy} />
        </>
      )}
    </div>
  );
}

function Alerts() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const [view, setView] = useState('active');
  const [severity, setSeverity] = useState('');
  const [page, setPage] = useState(1);
  const [act, setAct] = useState(null);
  const [note, setNote] = useState('');
  const { data, error, reload } = useFetch(() => api.get('/risks', {
    page, per_page: 10, severity, active: view === 'active' ? 'true' : '', status: view === 'resolved' ? 'RESOLVED' : '' }), [page, severity, view]);
  useEffect(() => setPage(1), [severity, view]);

  const submit = async () => {
    const r = await run(() => api.post(`/risks/${act.alert.id}/${act.kind}`, note.trim() ? { note: note.trim() } : {}),
      act.kind === 'acknowledge' ? 'Alerte prise en compte.' : 'Alerte résolue.');
    if (r.ok) { setAct(null); setNote(''); reload(); }
  };
  return (
    <>
      <div className="toolbar">
        <Tabs value={view} onChange={setView} tabs={[{ value: 'active', label: 'Actives' }, { value: 'resolved', label: 'Résolues' }, { value: 'all', label: 'Toutes' }]} />
        <div className="grow" />
        <select className="select" value={severity} onChange={(e) => setSeverity(e.target.value)} style={{ marginBottom: 20 }}>
          <option value="">Toutes les gravités</option>{['HIGH', 'MEDIUM', 'LOW'].map((s) => <option key={s} value={s}>{SEVERITY[s].label}</option>)}
        </select>
      </div>
      {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : data.items.length === 0 ? (
        <Card><EmptyState icon={CheckCircle2} title="Aucune alerte" text="Aucune alerte ne correspond à ce filtre." /></Card>
      ) : (
        <>
          {data.items.map((al) => (
            <RiskItem key={al.id} risk={al} status={al.status} currency="TND" actions={canWrite && (<>
              {al.status === 'OPEN' && <Button size="sm" variant="secondary" icon={Eye} onClick={() => setAct({ kind: 'acknowledge', alert: al })}>Prendre en compte</Button>}
              {al.status !== 'RESOLVED' && <Button size="sm" icon={CheckCircle2} onClick={() => setAct({ kind: 'resolve', alert: al })}>Marquer comme résolue</Button>}
              <span className="muted" style={{ fontSize: 12.5 }}>Détectée le {fdatetime(al.first_detected_at)}{al.reopen_count ? ` · rouverte ${al.reopen_count} fois` : ''}{al.note ? ` · Note : ${al.note}` : ''}</span>
            </>)} />
          ))}
          <Card pad={false}><Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} /></Card>
        </>
      )}
      <Modal open={!!act} onClose={() => setAct(null)} title={act?.kind === 'acknowledge' ? "Prendre l'alerte en compte" : "Résoudre l'alerte"} width={480}
        footer={<><Button variant="secondary" onClick={() => setAct(null)}>Annuler</Button><Button loading={busy} onClick={submit}>Confirmer</Button></>}>
        <Field label="Note (facultatif)"><textarea className="textarea" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Ex. : le client a été relancé." /></Field>
      </Modal>
    </>
  );
}

function History() {
  const [page, setPage] = useState(1);
  const { data, error, reload } = useFetch(() => api.get('/risks/assessments', { page, per_page: 12 }), [page]);
  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return (
    <Card pad={false}>
      {data.items.length === 0 ? <EmptyState icon={ShieldAlert} title="Aucun historique" /> : (
        <>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Date</th><th>Niveau</th><th>Score</th><th>Risques</th><th>Solde connu</th><th>Explication</th></tr></thead>
            <tbody>{data.items.map((a) => (
              <tr key={a.id}><td className="num">{fdate(a.as_of)}</td><td><Badge tone={SEVERITY[a.level].tone} dot>{SEVERITY[a.level].label}</Badge></td>
                <td className="num">{a.score}</td><td>{a.risk_count}</td><td>{a.balance_known ? 'Oui' : 'Non'}</td>
                <td>{{ DONE: 'Générée', PENDING: 'En cours', FAILED: 'Échec', NONE: '—' }[a.explanation_status]}</td></tr>))}</tbody>
          </table></div>
          <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
        </>
      )}
    </Card>
  );
}

export default function Risks() {
  const [tab, setTab] = useState('latest');
  const { data: sum } = useFetch(() => api.get('/risks/summary'), [tab]);
  return (
    <>
      <PageHeader title="Risques" subtitle="Détection par règles métier et statistiques robustes, avec explication traçable." />
      <Tabs value={tab} onChange={setTab} tabs={[
        { value: 'latest', label: 'Dernière analyse' },
        { value: 'alerts', label: 'Alertes', count: sum?.active_alerts?.total },
        { value: 'history', label: 'Historique' }]} />
      {tab === 'latest' && <Latest />}
      {tab === 'alerts' && <Alerts />}
      {tab === 'history' && <History />}
    </>
  );
}