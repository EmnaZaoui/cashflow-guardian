import { useEffect } from 'react';
import {
  AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Inbox, Info, Loader2, TrendingDown, TrendingUp, X, XCircle,
} from 'lucide-react';

export function Button({ variant = 'primary', size = 'md', icon: Icon, loading, children, className = '', ...p }) {
  return (
    <button type="button" {...p} disabled={loading || p.disabled} className={`btn btn-${variant} btn-${size} ${className}`}>
      {loading ? <Loader2 size={16} className="spin" /> : Icon ? <Icon size={16} /> : null}
      {children}
    </button>
  );
}

export const Badge = ({ tone = 'gray', dot, children }) => (
  <span className={`badge badge-${tone}`}>
    {dot && <i />}
    {children}
  </span>
);

export function Card({ title, subtitle, action, children, pad = true, className = '' }) {
  return (
    <section className={`card ${className}`}>
      {(title || action) && (
        <header className="card-head">
          <div>
            {title && <h3 className="card-title">{title}</h3>}
            {subtitle && <p className="card-sub">{subtitle}</p>}
          </div>
          {action && <div className="card-action">{action}</div>}
        </header>
      )}
      <div className={pad ? 'card-body' : ''}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}

export const Field = ({ label, hint, children, className = '' }) => (
  <label className={`field ${className}`}>
    {label && <span className="field-label">{label}</span>}
    {children}
    {hint && <small className="field-hint">{hint}</small>}
  </label>
);

export function Modal({ open, title, onClose, children, footer, width = 520 }) {
  useEffect(() => {
    if (!open) return undefined;
    const h = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ maxWidth: width }} role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Fermer" type="button"><X size={18} /></button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function ConfirmModal({ open, title, text, confirmLabel = 'Confirmer', danger, loading, onConfirm, onClose }) {
  return (
    <Modal open={open} title={title} onClose={onClose} width={440}
      footer={<>
        <Button variant="secondary" onClick={onClose}>Annuler</Button>
        <Button variant={danger ? 'danger' : 'primary'} loading={loading} onClick={onConfirm}>{confirmLabel}</Button>
      </>}>
      <p className="muted" style={{ margin: 0 }}>{text}</p>
    </Modal>
  );
}

export const Loading = ({ text = 'Chargement…' }) => (
  <div className="state"><Loader2 size={26} className="spin" /><span>{text}</span></div>
);

export function ErrorState({ error, onRetry }) {
  return (
    <div className="state state-error">
      <XCircle size={28} />
      <b>Impossible de charger les données</b>
      <span>{error?.message}</span>
      {onRetry && <Button variant="secondary" size="sm" onClick={onRetry}>Réessayer</Button>}
    </div>
  );
}

export function EmptyState({ icon: Icon = Inbox, title, text, action }) {
  return (
    <div className="state">
      <div className="state-icon"><Icon size={24} /></div>
      <b>{title}</b>
      {text && <span>{text}</span>}
      {action}
    </div>
  );
}

const ALERT_ICON = { info: Info, warn: AlertTriangle, danger: XCircle, success: CheckCircle2 };
export function Alert({ tone = 'info', title, children }) {
  const I = ALERT_ICON[tone];
  return (
    <div className={`alert alert-${tone}`}>
      <I size={18} />
      <div>{title && <b>{title}</b>}<div>{children}</div></div>
    </div>
  );
}

export function Pagination({ page, pages, total, onChange }) {
  if (!total) return null;
  return (
    <div className="pager">
      <span>{total} résultat{total > 1 ? 's' : ''}</span>
      <div>
        <button className="icon-btn" disabled={page <= 1} onClick={() => onChange(page - 1)} aria-label="Page précédente" type="button"><ChevronLeft size={16} /></button>
        <b>{page} / {Math.max(pages, 1)}</b>
        <button className="icon-btn" disabled={page >= pages} onClick={() => onChange(page + 1)} aria-label="Page suivante" type="button"><ChevronRight size={16} /></button>
      </div>
    </div>
  );
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.value} type="button" role="tab" className={`tab ${value === t.value ? 'on' : ''}`} onClick={() => onChange(t.value)}>
          {t.icon && <t.icon size={15} />}
          {t.label}
          {t.count != null && t.count !== 0 && <em>{t.count}</em>}
        </button>
      ))}
    </div>
  );
}

export const Segmented = ({ options, value, onChange }) => (
  <div className="seg">
    {options.map((o) => (
      <button key={o.value} type="button" className={String(o.value) === String(value) ? 'on' : ''} onClick={() => onChange(o.value)}>
        {o.label}
      </button>
    ))}
  </div>
);

export const Switch = ({ checked, onChange, label }) => (
  <label className="switch">
    <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
    <span />
    {label}
  </label>
);

export function Kpi({ label, value, icon: Icon, tone = 'navy', sub, trend }) {
  let trendNode = null;
  if (trend && trend.value !== null && trend.value !== undefined) {
    const n = Number(trend.value);
    const up = n > 0;
    const good = trend.goodUp ? up : !up;
    const T = up ? TrendingUp : TrendingDown;
    trendNode = (
      <span className={`kpi-trend ${n === 0 ? '' : good ? 'good' : 'bad'}`}>
        <T size={13} />
        {`${up ? '+' : ''}${n.toFixed(1)} %`} <i>vs période précédente</i>
      </span>
    );
  }
  return (
    <div className="kpi">
      <div className={`kpi-icon tone-${tone}`}>{Icon && <Icon size={20} />}</div>
      <div className="kpi-body">
        <span className="kpi-label">{label}</span>
        <b className="kpi-value">{value}</b>
        {trendNode}
        {sub && <span className="kpi-sub">{sub}</span>}
      </div>
    </div>
  );
}