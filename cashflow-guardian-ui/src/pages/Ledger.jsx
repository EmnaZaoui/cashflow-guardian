import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeftRight, Pencil, Plus, Receipt, Search, Trash2, Users } from 'lucide-react';
import {
  Alert, Badge, Button, Card, ConfirmModal, EmptyState, ErrorState, Field, Loading, Modal, PageHeader, Pagination, Segmented, Switch, Tabs,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';
import { DIRECTION, INVOICE_STATUS, TX_SOURCE } from '../lib/constants';
import { fdate, isoDay, money, toNum } from '../lib/format';
import { useDebounce, useFetch, useRunner } from '../lib/hooks';

/* ------------------------------------------------------------------ factures */
function InvoiceModal({ id, onClose, onChanged }) {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const { data, error, reload } = useFetch(() => api.get(`/invoices/${id}`), [id]);
  const [amount, setAmount] = useState('');
  const [paidOn, setPaidOn] = useState(isoDay(0));
  const [note, setNote] = useState('');
  const [cancel, setCancel] = useState(null);
  const inv = data?.invoice;
  useEffect(() => { if (inv) setAmount(inv.remaining); }, [inv?.remaining]); // eslint-disable-line

  const pay = async () => {
    const body = { amount: Number(String(amount).replace(',', '.')), paid_on: paidOn, ...(note.trim() ? { note: note.trim() } : {}) };
    const r = await run(() => api.post(`/invoices/${id}/payments`, body), 'Règlement enregistré.');
    if (r.ok) { setNote(''); reload(); onChanged(); }
  };
  const remove = async () => {
    const r = await run(() => api.del(`/invoices/${id}/payments/${cancel}`), 'Règlement annulé.');
    if (r.ok) { setCancel(null); reload(); onChanged(); }
  };

  const paidPct = inv ? Math.min(100, (toNum(inv.paid_amount) / toNum(inv.total_ttc)) * 100) : 0;
  return (
    <Modal open onClose={onClose} title={inv ? `Facture ${inv.invoice_number}` : 'Facture'} width={680}>
      {error ? <ErrorState error={error} /> : !inv ? <Loading /> : (
        <div className="stack">
          <div className="row" style={{ flexWrap: 'wrap' }}>
            <Badge tone={INVOICE_STATUS[inv.status].tone} dot>{INVOICE_STATUS[inv.status].label}</Badge>
            <Badge tone="navy">{DIRECTION[inv.direction]}</Badge>
            <span className="muted">{inv.party.name}</span>
          </div>
          <div className="kv">
            <div><span>Date de facture</span><b>{fdate(inv.invoice_date)}</b></div>
            <div><span>Échéance</span><b>{fdate(inv.due_date)}{inv.due_date_assumed ? ' (supposée)' : ''}</b></div>
            <div><span>Total HT</span><b>{money(inv.total_ht, inv.currency)}</b></div>
            <div><span>TVA</span><b>{money(inv.tax_amount, inv.currency)}</b></div>
            <div><span>Timbre fiscal</span><b>{money(inv.stamp_duty, inv.currency)}</b></div>
            <div><span>Total TTC</span><b>{money(inv.total_ttc, inv.currency)}</b></div>
          </div>
          <div>
            <div className="row-between" style={{ marginBottom: 6 }}>
              <span>Réglé : <b>{money(inv.paid_amount, inv.currency)}</b></span>
              <span>Reste : <b style={{ color: 'var(--orange)' }}>{money(inv.remaining, inv.currency)}</b></span>
            </div>
            <div className="progress"><i style={{ width: `${paidPct}%` }} /></div>
          </div>
          <div>
            <h4 style={{ fontSize: 14, marginBottom: 8 }}>Règlements</h4>
            {data.payments.length === 0 && <p className="muted" style={{ margin: 0 }}>Aucun règlement enregistré.</p>}
            {data.payments.map((p) => (
              <div className="payment-row" key={p.id}>
                <div style={{ flex: 1 }}><b>{money(p.amount, inv.currency)}</b><small className="muted" style={{ display: 'block' }}>{fdate(p.paid_on)} · {p.source === 'RECONCILIATION' ? 'Rapprochement bancaire' : 'Saisie manuelle'}{p.note ? ` · ${p.note}` : ''}</small></div>
                {canWrite && <button type="button" className="icon-btn" aria-label="Annuler le règlement" onClick={() => setCancel(p.id)}><Trash2 size={16} /></button>}
              </div>
            ))}
          </div>
          {canWrite && inv.status !== 'PAID' && (
            <div style={{ borderTop: '1px solid var(--line)', paddingTop: 16 }}>
              <h4 style={{ fontSize: 14, marginBottom: 10 }}>Enregistrer un règlement</h4>
              <div className="g-form">
                <Field label="Montant"><input className="input" value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" /></Field>
                <Field label="Date du règlement"><input className="input" type="date" max={isoDay(0)} value={paidOn} onChange={(e) => setPaidOn(e.target.value)} /></Field>
                <Field label="Note (facultatif)" className="full"><input className="input" maxLength={255} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
              </div>
              <div style={{ marginTop: 12 }}><Button icon={Plus} loading={busy} onClick={pay}>Enregistrer le règlement</Button></div>
            </div>
          )}
        </div>
      )}
      <ConfirmModal open={!!cancel} onClose={() => setCancel(null)} loading={busy} danger title="Annuler le règlement"
        text="Le montant sera de nouveau compté comme restant dû." confirmLabel="Annuler le règlement" onConfirm={remove} />
    </Modal>
  );
}

export function Invoices() {
  const [params] = useSearchParams();
  const [direction, setDirection] = useState(params.get('direction') || '');
  const [status, setStatus] = useState('');
  const [partyId, setPartyId] = useState('');
  const [overdue, setOverdue] = useState(false);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(null);
  const { data: parties } = useFetch(() => api.get('/parties', { per_page: 100 }), []);
  const { data, loading, error, reload } = useFetch(
    () => api.get('/invoices', { page, per_page: 15, direction, status, party_id: partyId, overdue: overdue ? 'true' : '' }),
    [page, direction, status, partyId, overdue]
  );
  useEffect(() => setPage(1), [direction, status, partyId, overdue]);

  const today = isoDay(0);
  return (
    <>
      <PageHeader title="Factures" subtitle="Factures validées : créances clients et dettes fournisseurs, avec leurs règlements." />
      <Tabs value={direction} onChange={setDirection} tabs={[
        { value: '', label: 'Toutes' }, { value: 'RECEIVABLE', label: 'Créances clients' }, { value: 'PAYABLE', label: 'Dettes fournisseurs' }]} />
      <div className="toolbar">
        <select className="select" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Tous les statuts</option>
          {Object.entries(INVOICE_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        <select className="select" value={partyId} onChange={(e) => setPartyId(e.target.value)}>
          <option value="">Tous les tiers</option>
          {parties?.items.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <Switch checked={overdue} onChange={setOverdue} label="Échues uniquement" />
      </div>
      <Card pad={false}>
        {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : data.items.length === 0 ? (
          <EmptyState icon={Receipt} title="Aucune facture" text="Les factures apparaissent ici une fois leur document validé." />
        ) : (
          <>
            <div className="table-wrap" style={{ opacity: loading ? 0.7 : 1 }}>
              <table className="table">
                <thead><tr><th>Numéro</th><th>Tiers</th><th>Type</th><th>Échéance</th><th className="right">Total TTC</th><th className="right">Reste</th><th>Statut</th></tr></thead>
                <tbody>
                  {data.items.map((i) => {
                    const late = i.status !== 'PAID' && i.due_date < today;
                    return (
                      <tr key={i.id} className="click" onClick={() => setOpen(i.id)}>
                        <td><b>{i.invoice_number}</b></td><td>{i.party.name}</td>
                        <td><Badge tone={i.direction === 'RECEIVABLE' ? 'green' : 'orange'}>{DIRECTION[i.direction]}</Badge></td>
                        <td className="num" style={{ color: late ? 'var(--red)' : undefined }}>{fdate(i.due_date)}{late ? ' (échue)' : ''}</td>
                        <td className="right num">{money(i.total_ttc, i.currency)}</td>
                        <td className="right num"><b>{money(i.remaining, i.currency)}</b></td>
                        <td><Badge tone={INVOICE_STATUS[i.status].tone} dot>{INVOICE_STATUS[i.status].label}</Badge></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
          </>
        )}
      </Card>
      {open && <InvoiceModal id={open} onClose={() => setOpen(null)} onChanged={reload} />}
    </>
  );
}

/* ------------------------------------------------------------------ transactions */
export function Transactions() {
  const [source, setSource] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [page, setPage] = useState(1);
  const { data, loading, error, reload } = useFetch(
    () => api.get('/transactions', { page, per_page: 20, source, date_from: from, date_to: to }), [page, source, from, to]);
  useEffect(() => setPage(1), [source, from, to]);

  return (
    <>
      <PageHeader title="Transactions" subtitle="Mouvements d'argent issus des relevés, reçus, dépenses et fichiers Excel validés." />
      <div className="toolbar">
        <select className="select" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">Toutes les sources</option>
          {Object.entries(TX_SOURCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input className="input" type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="Date de début" />
        <input className="input" type="date" value={to} onChange={(e) => setTo(e.target.value)} aria-label="Date de fin" />
        {(source || from || to) && <Button variant="ghost" size="sm" onClick={() => { setSource(''); setFrom(''); setTo(''); }}>Réinitialiser</Button>}
      </div>
      <Card pad={false}>
        {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : data.items.length === 0 ? (
          <EmptyState icon={ArrowLeftRight} title="Aucune transaction" text="Validez un relevé bancaire ou un fichier Excel pour alimenter cette liste." />
        ) : (
          <>
            <div className="table-wrap" style={{ opacity: loading ? 0.7 : 1 }}>
              <table className="table">
                <thead><tr><th>Date</th><th>Libellé</th><th>Catégorie</th><th>Source</th><th className="right">Montant</th><th className="right">Solde</th></tr></thead>
                <tbody>
                  {data.items.map((t) => (
                    <tr key={t.id}>
                      <td className="num">{fdate(t.date)}</td><td>{t.description || '—'}{t.reference && <small className="muted" style={{ display: 'block' }}>Réf. {t.reference}</small>}</td>
                      <td>{t.category || <span className="muted">—</span>}</td><td><Badge tone="gray">{TX_SOURCE[t.source]}</Badge></td>
                      <td className={`right num ${toNum(t.amount) < 0 ? 'neg' : 'pos'}`}><b>{money(t.amount, t.currency)}</b></td>
                      <td className="right num muted">{t.balance ? money(t.balance, t.currency) : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
          </>
        )}
      </Card>
    </>
  );
}

/* ------------------------------------------------------------------ tiers */
export function Parties() {
  const { canWrite } = useAuth();
  const [run, busy] = useRunner();
  const [kind, setKind] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [edit, setEdit] = useState(null);
  const q = useDebounce(search);
  const { data, loading, error, reload } = useFetch(() => api.get('/parties', { page, per_page: 20, kind, search: q }), [page, kind, q]);
  useEffect(() => setPage(1), [kind, q]);

  const save = async () => {
    const body = {};
    if (edit.name.trim() !== edit.orig.name) body.name = edit.name.trim();
    if ((edit.tax_id.trim() || null) !== (edit.orig.tax_id || null)) body.tax_id = edit.tax_id.trim() || null;
    if (!Object.keys(body).length) return setEdit(null);
    const r = await run(() => api.patch(`/parties/${edit.id}`, body), 'Fiche mise à jour.');
    if (r.ok) { setEdit(null); reload(); }
    return r;
  };

  return (
    <>
      <PageHeader title="Fournisseurs et clients" subtitle="Les fiches sont créées automatiquement à la validation des factures." />
      <Tabs value={kind} onChange={setKind} tabs={[{ value: '', label: 'Tous' }, { value: 'SUPPLIER', label: 'Fournisseurs' }, { value: 'CUSTOMER', label: 'Clients' }]} />
      <div className="toolbar"><div className="search"><Search size={16} /><input className="input" placeholder="Rechercher un nom" value={search} onChange={(e) => setSearch(e.target.value)} /></div></div>
      <Card pad={false}>
        {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : data.items.length === 0 ? (
          <EmptyState icon={Users} title="Aucune fiche" text="Les fournisseurs et clients apparaissent après la validation de leurs factures." />
        ) : (
          <>
            <div className="table-wrap" style={{ opacity: loading ? 0.7 : 1 }}>
              <table className="table">
                <thead><tr><th>Nom</th><th>Type</th><th>Matricule fiscal</th><th>Créée le</th><th /></tr></thead>
                <tbody>
                  {data.items.map((p) => (
                    <tr key={p.id}>
                      <td><b>{p.name}</b></td><td><Badge tone={p.kind === 'SUPPLIER' ? 'orange' : 'green'}>{p.kind === 'SUPPLIER' ? 'Fournisseur' : 'Client'}</Badge></td>
                      <td>{p.tax_id || <span className="muted">—</span>}</td><td className="num">{fdate(p.created_at)}</td>
                      <td className="right">{canWrite && <button type="button" className="icon-btn" aria-label="Modifier" onClick={() => setEdit({ id: p.id, name: p.name, tax_id: p.tax_id || '', orig: p })}><Pencil size={16} /></button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
          </>
        )}
      </Card>
      <Modal open={!!edit} onClose={() => setEdit(null)} title="Modifier la fiche" width={460}
        footer={<><Button variant="secondary" onClick={() => setEdit(null)}>Annuler</Button><Button loading={busy} disabled={!edit || edit.name.trim().length < 2} onClick={save}>Enregistrer</Button></>}>
        {edit && (
          <div className="form-stack">
            <Alert tone="info">Corriger le nom ici met à jour la fiche pour toutes les factures liées.</Alert>
            <Field label="Nom"><input className="input" maxLength={150} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Matricule fiscal"><input className="input" maxLength={50} value={edit.tax_id} onChange={(e) => setEdit({ ...edit, tax_id: e.target.value })} /></Field>
          </div>
        )}
      </Modal>
    </>
  );
}