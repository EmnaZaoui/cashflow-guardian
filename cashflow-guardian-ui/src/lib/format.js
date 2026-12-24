export const toNum = (v) => (v === null || v === undefined || v === '' ? null : Number(v));

const nf = (d) => new Intl.NumberFormat('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });

export function money(v, cur, d = 3) {
  const n = toNum(v);
  if (n === null || Number.isNaN(n)) return '—';
  const s = nf(d).format(n);
  return cur ? `${s} ${cur}` : s;
}

export function compact(v) {
  const n = toNum(v);
  if (n === null || Number.isNaN(n)) return '';
  return new Intl.NumberFormat('fr-FR', { notation: 'compact', maximumFractionDigits: 1 }).format(n);
}

export function pct(v) {
  const n = toNum(v);
  return n === null || Number.isNaN(n) ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(1)} %`;
}

const ISO = /^(\d{4})-(\d{2})-(\d{2})/;
export const fdate = (v) => {
  const m = ISO.exec(v || '');
  return m ? `${m[3]}/${m[2]}/${m[1]}` : '—';
};
export const sdate = (v) => {
  const m = ISO.exec(v || '');
  return m ? `${m[3]}/${m[2]}` : '';
};
export const mdate = (v) => {
  const m = ISO.exec(v || '');
  return m ? `${m[2]}/${m[1].slice(2)}` : '';
};
export function fdatetime(v) {
  if (!v) return '—';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
}

export const isoDay = (offset = 0) => {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};
export const ts = (v) => {
  const m = ISO.exec(v || '');
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN;
};
export const tsToIso = (t) => new Date(t).toISOString().slice(0, 10);

export function bytes(n) {
  if (n == null) return '—';
  if (n < 1024) return `${n} o`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} Ko`;
  return `${(n / 1048576).toFixed(1)} Mo`;
}

export const initials = (u) => `${(u?.first_name || '?')[0]}${(u?.last_name || '')[0] || ''}`.toUpperCase();

export function passwordChecks(p) {
  return [
    { ok: p.length >= 8 && p.length <= 128, label: '8 caractères minimum' },
    { ok: /[a-z]/.test(p), label: 'Une minuscule' },
    { ok: /[A-Z]/.test(p), label: 'Une majuscule' },
    { ok: /\d/.test(p), label: 'Un chiffre' },
  ];
}

const KEYS = {
  predicted_balance: 'Solde prévu', risk_gap: 'Déficit', required_payments: 'Paiements requis',
  first_negative_date: 'Premier jour négatif', days_until_negative: 'Jours avant déficit',
  min_balance: 'Solde minimum', min_balance_date: 'Date du minimum', opening_balance: 'Solde initial',
  horizon_days: 'Horizon (jours)', threshold: 'Seuil', gap_to_threshold: 'Écart au seuil',
  stress_delay_days: 'Retard simulé (jours)', stressed_min_balance: 'Solde minimum simulé',
  overdue_total: 'Total échu', overdue_count: 'Factures échues', max_days_overdue: 'Retard maximal (jours)',
  typical_delay_days: 'Retard habituel (jours)', sample_size: 'Factures observées',
  amount_expected: 'Montant attendu', next_due_date: 'Prochaine échéance',
  expected_payment_date: 'Paiement probable', top_customer: 'Client principal', top_share_pct: 'Part du client',
  top_amount: 'Montant du client', total_receivables: 'Total des créances', customers: 'Clients',
  window_start: 'Début de fenêtre', window_end: 'Fin de fenêtre', invoice_count: 'Factures',
  cluster_total: 'Total regroupé', share_of_balance_pct: 'Part du solde', balance: 'Solde',
  current_period_total: 'Dépenses de la période', baseline_median: 'Médiane habituelle', increase: 'Hausse',
  ratio: 'Rapport', negative_weeks_streak: 'Semaines négatives', runway_days: 'Autonomie (jours)',
  average_weekly_net_flow: 'Flux net hebdomadaire moyen', weekly_burn: 'Consommation hebdomadaire',
  actual_balance: 'Solde réel', deviation: 'Écart', deviation_pct: 'Écart (%)',
  customer: 'Client', supplier: 'Fournisseur', party: 'Tiers', number: 'Facture', due_date: 'Échéance',
  amount: 'Montant', label: 'Libellé', date: 'Date', category: 'Catégorie', share_pct: 'Part',
  current: 'Période courante', baseline_average: 'Moyenne habituelle', net: 'Flux net',
};

export const keyLabel = (k) => KEYS[k] || (k.charAt(0).toUpperCase() + k.slice(1).replaceAll('_', ' '));

export function fmtValue(key, v, currency) {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'boolean') return v ? 'Oui' : 'Non';
  if (typeof v === 'number') return String(v);
  if (typeof v === 'string') {
    if (/^-?\d+\.\d{3}$/.test(v)) return money(v, currency);
    if (ISO.test(v) && v.length === 10) return fdate(v);
    if (/_pct$/.test(key) && /^-?\d+(\.\d+)?$/.test(v)) return `${v} %`;
    return v;
  }
  return JSON.stringify(v);
}