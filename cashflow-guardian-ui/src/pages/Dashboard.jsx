import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowDownToLine, ArrowUpFromLine, CalendarRange, FileDown, FileText, FlaskConical, Hourglass, Landmark,
  Lightbulb, Receipt, ShieldAlert, Wallet,
} from 'lucide-react';
import {
  Alert, Badge, Button, Card, EmptyState, ErrorState, Kpi, Loading, PageHeader, Segmented,
} from '../components/ui';
import { AgingBars, CategoryDonut, FlowsChart, ForecastChart } from '../components/charts';
import { useToast } from '../context/ToastContext';
import { api, downloadBlob } from '../lib/api';
import { DOC_STATUS, EVENT_KIND, OUTCOME, RECO_KIND, SEVERITY, TREASURY_STATUS, VERDICT } from '../lib/constants';
import { fdate, isoDay, money, toNum } from '../lib/format';
import { useFetch } from '../lib/hooks';

const PRESETS = [
  { value: '7', label: '7 jours' }, { value: '30', label: '30 jours' }, { value: '90', label: '90 jours' },
  { value: '365', label: '12 mois' }, { value: 'custom', label: 'Personnalisée' },
];
const BUCKETS = [['overdue', 'Échues'], ['0_7', '0-7 j'], ['8_30', '8-30 j'], ['31_60', '31-60 j'], ['61_90', '61-90 j'], ['over_90', '> 90 j']];

function InvoiceSide({ title, side, currency, icon, tone }) {
  const buckets = BUCKETS.map(([k, label]) => ({ label, value: toNum(side.buckets[k]) || 0, overdue: k === 'overdue' }));
  return (
    <Card title={title} subtitle={`${side.count} facture(s) ouverte(s)`} action={<Link to={`/invoices?direction=${title.startsWith('Créances') ? 'RECEIVABLE' : 'PAYABLE'}`}>Voir tout</Link>}>
      <div className="row" style={{ marginBottom: 6 }}>
        <div className={`kpi-icon tone-${tone}`} style={{ width: 40, height: 40 }}>{icon}</div>
        <div>
          <b style={{ fontFamily: 'Manrope', fontSize: 22, color: 'var(--navy)' }}>{money(side.total, currency)}</b>
          <div className="muted" style={{ fontSize: 12.5 }}>
            dont <b style={{ color: side.overdue_count ? 'var(--orange)' : 'inherit' }}>{money(side.overdue_total, currency)}</b> échus ({side.overdue_count})
          </div>
        </div>
      </div>
      <AgingBars buckets={buckets} currency={currency} />
      {side.overdue.length > 0 && (
        <>
          <h4 style={{ fontSize: 13, margin: '10px 0 8px', color: 'var(--orange)' }}>Échues</h4>
          {side.overdue.slice(0, 4).map((i) => (
            <div className="list-item" key={i.id}>
              <div><b>{i.party.name}</b><small>{i.number} · échue depuis {i.days_overdue} j</small></div>
              <b className="num">{money(i.remaining, currency)}</b>
            </div>
          ))}
        </>
      )}
      {side.upcoming.length > 0 && (
        <>
          <h4 style={{ fontSize: 13, margin: '12px 0 8px' }}>Prochaines échéances</h4>
          {side.upcoming.slice(0, 4).map((i) => (
            <div className="list-item" key={i.id}>
              <div><b>{i.party.name}</b><small>{i.number} · dans {i.days_until_due} j ({fdate(i.due_date)})</small></div>
              <b className="num">{money(i.remaining, currency)}</b>
            </div>
          ))}
        </>
      )}
      {!side.overdue.length && !side.upcoming.length && <p className="muted" style={{ margin: '12px 0 0' }}>Aucune facture en attente.</p>}
    </Card>
  );
}

export default function Dashboard() {
  const toast = useToast();
  const [f, setF] = useState({ preset: '30', date_from: '', date_to: '', supplier_id: '', customer_id: '', category: '', horizon: '' });
  const set = (k, v) => setF((s) => ({ ...s, [k]: v }));
  const [exporting, setExporting] = useState(false);

  const params = useMemo(() => {
    const p = { supplier_id: f.supplier_id, customer_id: f.customer_id, category: f.category, horizon: f.horizon };
    if (f.preset === 'custom') { p.date_from = f.date_from; p.date_to = f.date_to; }
    else { p.date_from = isoDay(-(Number(f.preset) - 1)); p.date_to = isoDay(0); }
    return p;
  }, [f]);
  const key = JSON.stringify(params);

  const { data: d, loading, error, reload } = useFetch(() => api.get('/dashboard', params), [key]);
  const { data: opts } = useFetch(() => api.get('/dashboard/filters'), []);

  const exportPdf = async () => {
    setExporting(true);
    try {
      downloadBlob(await api.blob('/reports/financial.pdf', params), `rapport-financier-${isoDay(0)}.pdf`);
      toast.success('Rapport PDF généré.');
    } catch (e) {
      toast.error(e.message);
    } finally {
      setExporting(false);
    }
  };

  const actions = (
    <Button icon={FileDown} variant="accent" loading={exporting} onClick={exportPdf}>Exporter en PDF</Button>
  );

  return (
    <>
      <PageHeader title="Tableau de bord" subtitle="Vue d'ensemble de votre situation financière et de vos prévisions." actions={actions} />

      <Card className="filters" pad={false}>
        <div className="card-body" style={{ padding: 16 }}>
          <div className="toolbar" style={{ margin: 0 }}>
            <CalendarRange size={18} className="muted" />
            <Segmented options={PRESETS} value={f.preset} onChange={(v) => set('preset', v)} />
            {f.preset === 'custom' && (
              <>
                <input className="input" type="date" value={f.date_from} max={isoDay(0)} onChange={(e) => set('date_from', e.target.value)} />
                <input className="input" type="date" value={f.date_to} max={isoDay(0)} onChange={(e) => set('date_to', e.target.value)} />
              </>
            )}
            <select className="select" value={f.supplier_id} onChange={(e) => set('supplier_id', e.target.value)}>
              <option value="">Tous les fournisseurs</option>
              {opts?.suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <select className="select" value={f.customer_id} onChange={(e) => set('customer_id', e.target.value)}>
              <option value="">Tous les clients</option>
              {opts?.customers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <select className="select" value={f.category} onChange={(e) => set('category', e.target.value)}>
              <option value="">Toutes les catégories</option>
              {opts?.categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
            <select className="select" value={f.horizon} onChange={(e) => set('horizon', e.target.value)}>
              <option value="">Horizon par défaut</option>
              {(opts?.horizons || [7, 30, 60, 90]).map((h) => <option key={h} value={h}>Prévision à {h} jours</option>)}
            </select>
          </div>
        </div>
      </Card>
      <div style={{ height: 20 }} />

      {error && !d ? <ErrorState error={error} onRetry={reload} /> : !d ? <Loading /> : <Content d={d} loading={loading} />}
    </>
  );
}

function Content({ d, loading }) {
  const cur = d.currency;
  const fc = d.forecast;
  const sum = fc.summary;
  const bal = d.cash.balance;
  const fl = d.flows;
  const risks = d.risks;
  const level = risks.level ? SEVERITY[risks.level] : null;
  const status = TREASURY_STATUS[sum.status];
  const reco = d.recommendations;

  return (
    <div className="stack" style={{ opacity: loading ? 0.7 : 1, transition: 'opacity .2s' }}>
      {d.warnings.map((w) => <Alert key={`${w.code}${w.message}`} tone="warn">{w.message}</Alert>)}

      <div className="grid-4">
        <Kpi label="Trésorerie actuelle" icon={Landmark} tone="navy" value={bal.known ? money(bal.amount, cur) : 'Non renseignée'}
          sub={bal.known ? (bal.source === 'MANUAL' ? 'Solde saisi' : 'Dernier relevé bancaire') : 'Saisissez votre solde dans Trésorerie'} />
        <Kpi label={`Solde prévu à ${fc.horizon_days} jours`} icon={Wallet} tone="teal" value={money(sum.closing_balance, cur)}
          sub={`Minimum ${money(sum.min_balance, cur)} le ${fdate(sum.min_balance_date)}`} />
        <Kpi label="Entrées de la période" icon={ArrowDownToLine} tone="blue" value={money(fl.totals.inflow, cur)}
          trend={{ value: fl.change_pct.inflow, goodUp: true }} sub={`${fl.totals.count} mouvement(s)`} />
        <Kpi label="Sorties de la période" icon={ArrowUpFromLine} tone="orange" value={money(fl.totals.outflow, cur)}
          trend={{ value: fl.change_pct.outflow, goodUp: false }} sub={`Flux net ${money(fl.totals.net, cur)}`} />
      </div>

      <div className="g-2-1">
        <Card title="Évolution du solde prévisionnel" subtitle={`Sur ${fc.horizon_days} jours, créances et dettes à leur échéance, flux récurrents inclus`}
          action={status && <Badge tone={status.tone} dot>{status.label}</Badge>}>
          <ForecastChart points={fc.points} thresholds={fc.thresholds} currency={cur} />
          <div className="mini">
            <div><span>Solde minimum</span><b className={toNum(sum.min_balance) < 0 ? 'neg' : ''}>{money(sum.min_balance, cur)}</b></div>
            <div><span>Date du minimum</span><b>{fdate(sum.min_balance_date)}</b></div>
            <div><span>Premier jour négatif</span><b>{sum.first_negative_date ? fdate(sum.first_negative_date) : 'Aucun'}</b></div>
            <div><span>Entrées prévues</span><b>{money(sum.total_inflow, cur)}</b></div>
            <div><span>Sorties prévues</span><b>{money(sum.total_outflow, cur)}</b></div>
          </div>
        </Card>

        <Card title="Risques détectés" action={<Link to="/risks">Détails</Link>}>
          {!risks.latest_assessment ? (
            <EmptyState icon={ShieldAlert} title="Aucune analyse" text="Lancez une analyse pour détecter les risques de trésorerie."
              action={<Link to="/risks"><Button size="sm" variant="secondary">Analyser les risques</Button></Link>} />
          ) : (
            <>
              <div className="level-big">
                <div className={`level-dot bg-${level?.tone || 'gray'}`}><ShieldAlert size={26} /></div>
                <div><span className="muted" style={{ fontSize: 12.5 }}>Niveau global</span><div style={{ fontFamily: 'Manrope', fontSize: 22, fontWeight: 800, color: 'var(--navy)' }}>{level?.label}</div></div>
              </div>
              <div className="chips" style={{ marginBottom: 14 }}>
                <span className="chip"><b>{risks.active_alerts.HIGH}</b> élevée(s)</span>
                <span className="chip"><b>{risks.active_alerts.MEDIUM}</b> moyenne(s)</span>
                <span className="chip"><b>{risks.active_alerts.LOW}</b> faible(s)</span>
              </div>
              {risks.top_alerts.length === 0 && <p className="muted">Aucune alerte active.</p>}
              {risks.top_alerts.map((a) => (
                <div className="list-item" key={a.id}>
                  <div><b>{a.title}</b><small>{a.message.length > 110 ? `${a.message.slice(0, 110)}…` : a.message}</small></div>
                  <Badge tone={SEVERITY[a.severity].tone}>{SEVERITY[a.severity].label}</Badge>
                </div>
              ))}
              <p className="muted" style={{ fontSize: 12, margin: '12px 0 0' }}>Analyse du {fdate(risks.latest_assessment.as_of)}</p>
            </>
          )}
        </Card>
      </div>

      <div className="g-2-1">
        <Card title="Entrées et sorties" subtitle={`Du ${fdate(d.filters.date_from)} au ${fdate(d.filters.date_to)}`}>
          <FlowsChart series={fl.series} granularity={fl.granularity} currency={cur} />
        </Card>
        <Card title="Répartition des sorties" subtitle="Par catégorie de dépense">
          <CategoryDonut data={fl.by_category} currency={cur} />
        </Card>
      </div>

      <div className="grid-2">
        <InvoiceSide title="Créances clients" side={d.invoices.receivables} currency={cur} tone="teal" icon={<Receipt size={20} />} />
        <InvoiceSide title="Dettes fournisseurs" side={d.invoices.payables} currency={cur} tone="orange" icon={<Hourglass size={20} />} />
      </div>

      <Card title="Prévision par horizon" subtitle="Même point de départ, quatre horizons">
        <div className="grid-4">
          {Object.entries(fc.horizons).sort((a, b) => a[0] - b[0]).map(([h, s]) => (
            <div className="hz" key={h}>
              <span>{h} jours</span>
              <b className={toNum(s.closing_balance) < 0 ? 'neg' : ''}>{money(s.closing_balance, cur)}</b>
              <span>Minimum {money(s.min_balance, cur)}</span>
              <div><Badge tone={TREASURY_STATUS[s.status].tone}>{TREASURY_STATUS[s.status].label}</Badge></div>
            </div>
          ))}
        </div>
      </Card>

      <div className="grid-3">
        <Card title="Recommandations" action={<Link to="/recommendations">Détails</Link>}>
          {!reco.latest_run ? (
            <EmptyState icon={Lightbulb} title="Aucune recommandation" text="Générez un plan d'action à partir de vos prévisions." />
          ) : (
            <>
              <Badge tone={OUTCOME[reco.latest_run.outcome].tone}>{OUTCOME[reco.latest_run.outcome].label}</Badge>
              <p style={{ margin: '10px 0 12px', color: '#3C4F68' }}>{reco.latest_run.summary}</p>
              {reco.top.map((r) => (
                <div className="list-item" key={r.id}>
                  <div><b>{r.title}</b><small>{RECO_KIND[r.kind]}{r.in_plan ? ' · dans le plan' : ''}</small></div>
                  {r.improvement && <b className="pos num">+{money(r.improvement, null, 0)}</b>}
                </div>
              ))}
            </>
          )}
        </Card>
        <Card title="Scénarios simulés" action={<Link to="/simulations">Simuler</Link>}>
          {d.simulations.latest.length === 0 ? (
            <EmptyState icon={FlaskConical} title="Aucun scénario enregistré" text="Testez un retard client ou une dépense exceptionnelle." />
          ) : d.simulations.latest.map((s) => (
            <div className="list-item" key={s.id}>
              <div><b>{s.name}</b><small>Solde minimum {money(s.min_balance_before, null, 0)} vers {money(s.min_balance_after, null, 0)}</small></div>
              {s.verdict && <Badge tone={VERDICT[s.verdict].tone}>{VERDICT[s.verdict].label}</Badge>}
            </div>
          ))}
        </Card>
        <Card title="Documents" action={<Link to="/documents">Ouvrir</Link>}>
          <div className="level-big">
            <div className="level-dot bg-orange"><FileText size={24} /></div>
            <div><span className="muted" style={{ fontSize: 12.5 }}>À vérifier</span><div style={{ fontFamily: 'Manrope', fontSize: 24, fontWeight: 800, color: 'var(--navy)' }}>{d.documents.to_review}</div></div>
          </div>
          {Object.entries(d.documents.counts).map(([s, n]) => (
            <div className="list-item" key={s}><Badge tone={DOC_STATUS[s]?.tone}>{DOC_STATUS[s]?.label || s}</Badge><b>{n}</b></div>
          ))}
          {Object.keys(d.documents.counts).length === 0 && <p className="muted">Aucun document importé.</p>}
        </Card>
      </div>

      {fc.upcoming_events.length > 0 && (
        <Card title="Prochains flux prévus" pad={false}>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Date</th><th>Type</th><th>Libellé</th><th className="right">Montant</th></tr></thead>
              <tbody>
                {fc.upcoming_events.map((e, i) => (
                  <tr key={`${e.ref_id}${i}`}>
                    <td className="num">{fdate(e.date)}</td>
                    <td><Badge tone={toNum(e.amount) < 0 ? 'orange' : 'teal'.replace('teal', 'green')}>{EVENT_KIND[e.kind] || e.kind}</Badge></td>
                    <td>{e.label}</td>
                    <td className={`right num ${toNum(e.amount) < 0 ? 'neg' : 'pos'}`}>{money(e.amount, cur)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}