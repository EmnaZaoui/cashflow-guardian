import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend, Line, LineChart, Pie, PieChart,
  ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { compact, fdate, mdate, money, sdate, toNum, ts, tsToIso } from '../lib/format';

export const C = {
  navy: '#1E3A5F', blue: '#3B82C4', sky: '#8FB8DE', orange: '#F28C28', yellow: '#F5B83D',
  teal: '#2A9D8F', red: '#D64545', grid: '#E6ECF3', axis: '#8795A8',
};
export const SERIES = [C.navy, C.orange, C.yellow, C.blue, C.teal, C.sky, '#B5651D', '#7A8CA5'];
const axis = { tick: { fontSize: 11, fill: C.axis }, tickLine: false, axisLine: false };

function Tip({ active, payload, label, currency, labelFmt }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tip">
      <div className="chart-tip-title">{labelFmt ? labelFmt(label) : label}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="chart-tip-row">
          <i style={{ background: p.color || p.stroke || p.fill }} />
          <span>{p.name}</span>
          <b>{money(p.value, currency)}</b>
        </div>
      ))}
    </div>
  );
}

const timeAxis = {
  dataKey: 't', type: 'number', scale: 'time', domain: ['dataMin', 'dataMax'],
  tickFormatter: (t) => sdate(tsToIso(t)), ...axis,
};

export function ForecastChart({ points, thresholds, currency, height = 300 }) {
  const data = (points || []).map((p) => ({ t: ts(p.date), balance: toNum(p.balance) })).filter((p) => !Number.isNaN(p.t));
  if (data.length < 2) return <div className="chart-empty">Pas assez de points pour tracer la courbe.</div>;
  const low = toNum(thresholds?.low) || 0;
  const critical = toNum(thresholds?.critical) || 0;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="gForecast" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={C.navy} stopOpacity={0.3} />
            <stop offset="100%" stopColor={C.navy} stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis {...timeAxis} />
        <YAxis {...axis} width={58} tickFormatter={compact} />
        <Tooltip content={<Tip currency={currency} labelFmt={(t) => fdate(tsToIso(t))} />} />
        <ReferenceLine y={0} stroke={C.red} strokeDasharray="4 3" ifOverflow="extendDomain" />
        {low > 0 && <ReferenceLine y={low} stroke={C.yellow} strokeDasharray="5 4" ifOverflow="extendDomain" label={{ value: 'Alerte', fill: '#B7860B', fontSize: 11, position: 'insideTopRight' }} />}
        {critical > 0 && <ReferenceLine y={critical} stroke={C.orange} strokeDasharray="5 4" ifOverflow="extendDomain" label={{ value: 'Critique', fill: C.orange, fontSize: 11, position: 'insideTopRight' }} />}
        <Area type="stepAfter" dataKey="balance" name="Solde prévisionnel" stroke={C.navy} strokeWidth={2.4} fill="url(#gForecast)" dot={{ r: 2.5, fill: C.navy, strokeWidth: 0 }} activeDot={{ r: 5 }} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function FlowsChart({ series, granularity, currency, height = 280 }) {
  const label = (p) => (granularity === 'month' ? mdate(p) : sdate(p));
  const data = (series || []).map((s) => ({
    period: s.period, inflow: toNum(s.inflow), outflow: toNum(s.outflow), net: toNum(s.net),
  }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={data} margin={{ top: 10, right: 12, left: 0, bottom: 0 }} barGap={2}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="period" tickFormatter={label} {...axis} minTickGap={16} />
        <YAxis {...axis} width={58} tickFormatter={compact} />
        <Tooltip content={<Tip currency={currency} labelFmt={fdate} />} cursor={{ fill: 'rgba(30,58,95,.05)' }} />
        <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="inflow" name="Entrées" fill={C.teal} radius={[4, 4, 0, 0]} maxBarSize={22} />
        <Bar dataKey="outflow" name="Sorties" fill={C.orange} radius={[4, 4, 0, 0]} maxBarSize={22} />
        <Line type="monotone" dataKey="net" name="Flux net" stroke={C.yellow} strokeWidth={2.4} dot={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function CategoryDonut({ data, currency, height = 220 }) {
  const rows = (data || []).map((d) => ({ name: d.category, value: toNum(d.amount), share: d.share_pct }));
  if (!rows.length) return <div className="chart-empty">Aucune sortie sur la période.</div>;
  return (
    <div className="donut">
      <ResponsiveContainer width="100%" height={height}>
        <PieChart>
          <Pie data={rows} dataKey="value" nameKey="name" innerRadius="62%" outerRadius="92%" paddingAngle={2} stroke="none">
            {rows.map((r, i) => <Cell key={r.name} fill={SERIES[i % SERIES.length]} />)}
          </Pie>
          <Tooltip formatter={(v) => money(v, currency)} />
        </PieChart>
      </ResponsiveContainer>
      <ul className="legend">
        {rows.map((r, i) => (
          <li key={r.name}>
            <i style={{ background: SERIES[i % SERIES.length] }} />
            <span>{r.name}</span>
            <b>{r.share} %</b>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AgingBars({ buckets, currency, height = 150 }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={buckets} margin={{ top: 6, right: 4, left: 0, bottom: 0 }}>
        <XAxis dataKey="label" {...axis} />
        <YAxis hide />
        <Tooltip content={<Tip currency={currency} />} cursor={{ fill: 'rgba(30,58,95,.05)' }} />
        <Bar dataKey="value" name="Montant" radius={[5, 5, 0, 0]} maxBarSize={34}>
          {buckets.map((b) => <Cell key={b.label} fill={b.overdue ? C.orange : C.navy} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function SimChart({ rows, currency, height = 280 }) {
  const data = (rows || []).map((r) => ({ t: ts(r.date), before: toNum(r.before), after: toNum(r.after) }));
  if (data.length < 2) return <div className="chart-empty">Pas assez de points.</div>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis {...timeAxis} />
        <YAxis {...axis} width={58} tickFormatter={compact} />
        <Tooltip content={<Tip currency={currency} labelFmt={(t) => fdate(tsToIso(t))} />} />
        <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
        <ReferenceLine y={0} stroke={C.red} strokeDasharray="4 3" ifOverflow="extendDomain" />
        <Line type="stepAfter" dataKey="before" name="Avant" stroke={C.sky} strokeWidth={2.2} strokeDasharray="6 4" dot={false} />
        <Line type="stepAfter" dataKey="after" name="Après" stroke={C.orange} strokeWidth={2.6} dot={{ r: 2.5, fill: C.orange, strokeWidth: 0 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}