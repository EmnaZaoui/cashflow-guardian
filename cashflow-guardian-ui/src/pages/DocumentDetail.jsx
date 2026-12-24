import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  AlertTriangle, ArrowLeft, CheckCircle2, Copy, Download, FileSpreadsheet, FileText, Image as ImageIcon, Info,
  Pencil, Plus, RefreshCw, RotateCcw, Save, Trash2, XCircle,
} from 'lucide-react';
import {
  Alert, Badge, Button, Card, ConfirmModal, ErrorState, Field, Loading, Modal, Switch,
} from '../components/ui';
import { Confidence } from './Documents';
import { useAuth } from '../context/AuthContext';
import { api, downloadBlob } from '../lib/api';
import {
  DOC_STATUS, DOC_TYPES, FAMILY, FILE_KINDS, ISSUE_LABEL, ISSUE_TONE,
} from '../lib/constants';
import { bytes, fdate, fdatetime, money, toNum } from '../lib/format';
import { useFetch, useRunner } from '../lib/hooks';

const KIND_ICON = { PDF: FileText, IMAGE: ImageIcon, EXCEL: FileSpreadsheet, CSV: FileSpreadsheet };
const ISSUE_ICON = { ERROR: XCircle, WARNING: AlertTriangle, INFO: Info };
const FAMILY_TYPES = {
  invoice: ['SUPPLIER_INVOICE', 'CUSTOMER_INVOICE'], receipt: ['PAYMENT_RECEIPT'],
  expense: ['EXPENSE_RECEIPT'], tabular: ['BANK_STATEMENT', 'EXCEL_TRANSACTIONS'],
};
const DIRECTIONS = { inflow: 'Encaissement (entrée)', outflow: 'Décaissement (sortie)' };

function fieldDefs(type) {
  if (FAMILY[type] === 'invoice') {
    return [
      ['invoice_number', 'Numéro de facture', 'text'],
      ['party', type === 'SUPPLIER_INVOICE' ? 'Fournisseur' : 'Client', 'text'],
      ['invoice_date', 'Date de facture', 'date'], ['due_date', "Date d'échéance", 'date'],
      ['total_ht', 'Total HT', 'number'], ['tax', 'TVA', 'number'],
      ['stamp_duty', 'Timbre fiscal', 'number'], ['total_ttc', 'Total TTC', 'number'],
      ['currency', 'Devise', 'currency'],
    ];
  }
  if (FAMILY[type] === 'receipt') {
    return [
      ['reference', 'Référence', 'text'], ['payment_date', 'Date de paiement', 'date'],
      ['amount', 'Montant', 'number'], ['currency', 'Devise', 'currency'],
      ['counterparty', 'Payeur / bénéficiaire', 'text'], ['direction', 'Sens du paiement', 'direction'],
      ['payment_method', 'Mode de paiement', 'text'], ['related_invoice', 'Facture liée', 'text'],
    ];
  }
  if (FAMILY[type] === 'expense') {
    return [
      ['merchant', 'Commerçant', 'text'], ['expense_date', 'Date de la dépense', 'date'],
      ['amount', 'Montant', 'number'], ['currency', 'Devise', 'currency'],
      ['category', 'Catégorie', 'text'], ['payment_method', 'Mode de paiement', 'text'],
      ['receipt_number', 'N° du justificatif', 'text'],
    ];
  }
  return [];
}

const initialValue = (data, key) => (key === 'party' ? data.supplier ?? data.customer ?? '' : data[key] ?? '');
const normalize = (kind, v) => {
  if (v === '' || v === null || v === undefined) return null;
  if (kind === 'number') {
    const n = Number(String(v).replace(',', '.').replace(/\s/g, ''));
    return Number.isNaN(n) ? NaN : n;
  }
  if (kind === 'currency') return String(v).toUpperCase();
  return String(v).trim() || null;
};

/* ------------------------------------------------------------------ aperçu de l'original */
function Preview({ doc }) {
  const previewable = doc.file_kind === 'PDF' || doc.file_kind === 'IMAGE';
  const [url, setUrl] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    if (!previewable) return undefined;
    let alive = true;
    let created;
    api.blob(`/documents/${doc.id}/file`, { inline: 1 })
      .then((b) => { if (alive) { created = URL.createObjectURL(b); setUrl(created); } })
      .catch((e) => alive && setErr(e));
    return () => { alive = false; if (created) URL.revokeObjectURL(created); };
  }, [doc.id, previewable]);

  const download = async () => downloadBlob(await api.blob(`/documents/${doc.id}/file`), doc.original_filename);
  if (!previewable) {
    return (
      <div className="state">
        <div className="state-icon"><FileSpreadsheet size={24} /></div>
        <b>Aperçu indisponible pour ce format</b>
        <span>Les fichiers Excel et CSV se consultent dans les données extraites.</span>
        <Button variant="secondary" size="sm" icon={Download} onClick={download}>Télécharger l'original</Button>
      </div>
    );
  }
  if (err) return <ErrorState error={err} />;
  if (!url) return <Loading text="Chargement de l'aperçu…" />;
  return doc.file_kind === 'PDF'
    ? <iframe className="preview" src={url} title="Document original" />
    : <div style={{ padding: 12, maxHeight: 'calc(100vh - 220px)', overflow: 'auto' }}><img className="preview-img" src={url} alt="Document original" /></div>;
}

/* ------------------------------------------------------------------ éditeur de données extraites */
function TabularEditor({ doc, data, onSaved }) {
  const [run, busy] = useRunner();
  const [opening, setOpening] = useState(data.opening_balance ?? '');
  const [closing, setClosing] = useState(data.closing_balance ?? '');
  const [lines, setLines] = useState(() => (data.transactions || []).map((t) => ({ ...t, orig_amount: t.amount })));
  const [type, setType] = useState(doc.document_type);
  const [confirmType, setConfirmType] = useState(false);

  const setLine = (i, k, v) => setLines((l) => l.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const clean = useMemo(() => lines.map((t) => ({
    date: t.date, description: t.description || '', amount: normalize('number', t.amount),
    balance: t.balance ?? null, category: t.category ?? null, reference: t.reference ?? null,
    direction_uncertain: !!t.direction_uncertain && Number(t.amount) === Number(t.orig_amount),
  })), [lines]);
  const invalid = clean.some((t) => !t.date || t.amount === null || Number.isNaN(t.amount) || t.amount === 0);

  const save = async () => {
    const fields = {};
    const before = (data.transactions || []).map((t) => ({
      date: t.date, description: t.description || '', amount: t.amount, balance: t.balance ?? null,
      category: t.category ?? null, reference: t.reference ?? null, direction_uncertain: !!t.direction_uncertain,
    }));
    if (JSON.stringify(before) !== JSON.stringify(clean)) fields.transactions = clean;
    const o = normalize('number', opening);
    const c = normalize('number', closing);
    if (o !== (data.opening_balance ?? null)) fields.opening_balance = o;
    if (c !== (data.closing_balance ?? null)) fields.closing_balance = c;
    const body = { fields };
    if (type !== doc.document_type || confirmType) body.document_type = type;
    const r = await run(() => api.patch(`/documents/${doc.id}/extracted-data`, body), 'Corrections enregistrées.');
    if (r.ok) onSaved();
  };

  return (
    <div className="stack-sm">
      <div className="g-form">
        <Field label="Solde initial"><input className="input" value={opening} onChange={(e) => setOpening(e.target.value)} inputMode="decimal" /></Field>
        <Field label="Solde final"><input className="input" value={closing} onChange={(e) => setClosing(e.target.value)} inputMode="decimal" /></Field>
        <Field label="Type du document" className="full">
          <select className="select" value={type} onChange={(e) => setType(e.target.value)}>
            {FAMILY_TYPES.tabular.map((t) => <option key={t} value={t}>{DOC_TYPES[t]}</option>)}
          </select>
        </Field>
      </div>
      <div className="scroll-y">
        <table className="table table-sm">
          <thead><tr><th>Date</th><th>Libellé</th><th className="right">Montant (− sortie)</th><th /></tr></thead>
          <tbody>
            {lines.map((t, i) => (
              <tr key={i}>
                <td><input className="input" type="date" value={t.date || ''} onChange={(e) => setLine(i, 'date', e.target.value)} /></td>
                <td><input className="input" value={t.description || ''} onChange={(e) => setLine(i, 'description', e.target.value)} /></td>
                <td><input className="input right" style={{ textAlign: 'right' }} value={t.amount} onChange={(e) => setLine(i, 'amount', e.target.value)} inputMode="decimal" />
                  {t.direction_uncertain && Number(t.amount) === Number(t.orig_amount) && <small className="neg">Sens incertain</small>}</td>
                <td><button type="button" className="icon-btn" aria-label="Supprimer la ligne" onClick={() => setLines(lines.filter((_, j) => j !== i))}><Trash2 size={15} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row-between">
        <Button variant="secondary" size="sm" icon={Plus} onClick={() => setLines([...lines, { date: '', description: '', amount: '', orig_amount: '' }])}>Ajouter une ligne</Button>
        <span className="muted">{lines.length} ligne(s)</span>
      </div>
      <Switch checked={confirmType} onChange={setConfirmType} label="Confirmer le type du document" />
      <div className="row" style={{ justifyContent: 'flex-end' }}>
        <Button icon={Save} loading={busy} disabled={invalid || !lines.length} onClick={save}>Enregistrer les corrections</Button>
      </div>
      {invalid && <Alert tone="warn">Chaque ligne doit avoir une date et un montant non nul.</Alert>}
    </div>
  );
}

function FieldsEditor({ doc, data, onSaved }) {
  const [run, busy] = useRunner();
  const [type, setType] = useState(doc.document_type);
  const [confirmType, setConfirmType] = useState(false);
  const defs = fieldDefs(type);
  const [form, setForm] = useState(() => {
    const all = [...fieldDefs('SUPPLIER_INVOICE'), ...fieldDefs('PAYMENT_RECEIPT'), ...fieldDefs('EXPENSE_RECEIPT')];
    return Object.fromEntries(all.map(([k]) => [k, initialValue(data, k)]));
  });
  const family = FAMILY[type];

  const save = async () => {
    const fields = {};
    let invalid = false;
    defs.forEach(([key, , kind]) => {
      const value = normalize(kind, form[key]);
      if (Number.isNaN(value)) invalid = true;
      if (key === 'party') {
        const target = type === 'SUPPLIER_INVOICE' ? 'supplier' : 'customer';
        const other = target === 'supplier' ? 'customer' : 'supplier';
        if (value !== (data[target] ?? null)) fields[target] = value;
        if ((data[other] ?? null) !== null) fields[other] = null;
      } else if (kind === 'currency') {
        if (value && value !== data.currency) fields.currency = value;
      } else if (value !== (data[key] ?? null)) fields[key] = value;
    });
    if (invalid) return run(async () => { throw new Error('Un montant saisi est invalide.'); });
    const body = { fields };
    if (type !== doc.document_type || confirmType) body.document_type = type;
    const r = await run(() => api.patch(`/documents/${doc.id}/extracted-data`, body), 'Corrections enregistrées.');
    if (r.ok) onSaved();
    return r;
  };

  return (
    <div className="stack-sm">
      <div className="g-form">
        {FAMILY_TYPES[family]?.length > 1 && (
          <Field label="Type du document" className="full" hint="Facture reçue d'un fournisseur ou facture émise à un client.">
            <select className="select" value={type} onChange={(e) => setType(e.target.value)}>
              {FAMILY_TYPES[family].map((t) => <option key={t} value={t}>{DOC_TYPES[t]}</option>)}
            </select>
          </Field>
        )}
        {defs.map(([key, label, kind]) => (
          <Field key={key} label={label}>
            {kind === 'direction' ? (
              <select className="select" value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })}>
                <option value="">À préciser</option>
                {Object.entries(DIRECTIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            ) : (
              <input className="input" type={kind === 'date' ? 'date' : 'text'} inputMode={kind === 'number' ? 'decimal' : undefined}
                maxLength={kind === 'currency' ? 3 : 150} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
            )}
          </Field>
        ))}
      </div>
      <Switch checked={confirmType} onChange={setConfirmType} label="Confirmer le type du document" />
      <div className="row" style={{ justifyContent: 'flex-end' }}>
        <Button icon={Save} loading={busy} onClick={save}>Enregistrer les corrections</Button>
      </div>
    </div>
  );
}

function ReadOnlyData({ doc, data }) {
  const cur = data.currency || 'TND';
  if (FAMILY[doc.document_type] === 'tabular') {
    return (
      <>
        <div className="kv" style={{ marginBottom: 14 }}>
          <div><span>Solde initial</span><b>{money(data.opening_balance, cur)}</b></div>
          <div><span>Solde final</span><b>{money(data.closing_balance, cur)}</b></div>
          <div><span>Période</span><b>{fdate(data.period_start)} au {fdate(data.period_end)}</b></div>
          <div><span>Total entrées</span><b className="pos">{money(data.total_in, cur)}</b></div>
          <div><span>Total sorties</span><b className="neg">{money(data.total_out, cur)}</b></div>
          <div><span>Transactions</span><b>{data.transaction_count}</b></div>
        </div>
        <div className="scroll-y">
          <table className="table table-sm">
            <thead><tr><th>Date</th><th>Libellé</th><th className="right">Montant</th></tr></thead>
            <tbody>{(data.transactions || []).map((t, i) => (
              <tr key={i}><td className="num">{fdate(t.date)}</td><td>{t.description || '—'}</td>
                <td className={`right num ${toNum(t.amount) < 0 ? 'neg' : 'pos'}`}>{money(t.amount, cur)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </>
    );
  }
  return (
    <div className="kv">
      {fieldDefs(doc.document_type).map(([key, label, kind]) => {
        const v = initialValue(data, key);
        return <div key={key}><span>{label}</span><b>{v === '' ? '—' : kind === 'number' ? money(v, null) : kind === 'date' ? fdate(v) : kind === 'direction' ? DIRECTIONS[v] : v}</b></div>;
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ page */
function Detail({ doc, reload }) {
  const nav = useNavigate();
  const { canWrite, isAdmin } = useAuth();
  const [run, busy] = useRunner();
  const [modal, setModal] = useState(null);
  const [reason, setReason] = useState('');
  const [editing, setEditing] = useState(false);
  const [notes, setNotes] = useState(doc.notes || '');
  const [newType, setNewType] = useState(doc.document_type === 'UNKNOWN' ? 'SUPPLIER_INVOICE' : doc.document_type);

  const review = doc.status === 'PENDING_REVIEW';
  const hasData = !!doc.extracted_data && doc.document_type !== 'UNKNOWN';
  const { data: chk, reload: reloadChecks } = useFetch(
    () => (review && doc.extracted_data ? api.get(`/documents/${doc.id}/checks`) : Promise.resolve(null)),
    [doc.id, doc.status, doc.updated_at]
  );
  const report = chk?.report;
  const meta = doc.extracted_data?._meta;
  const st = DOC_STATUS[doc.status];
  const Icon = KIND_ICON[doc.file_kind] || FileText;
  const locked = doc.status === 'VALIDATED';

  const close = () => { setModal(null); setReason(''); };
  const post = async (path, body, msg) => {
    const r = await run(() => api.post(`/documents/${doc.id}/${path}`, body), msg);
    if (r.ok) { close(); reload(); }
  };
  const saveType = async () => {
    const r = await run(async () => {
      await api.patch(`/documents/${doc.id}`, { document_type: newType });
      return api.post(`/documents/${doc.id}/reprocess`);
    }, 'Type enregistré, extraction relancée.');
    if (r.ok) reload();
  };
  const saveNotes = async () => {
    const r = await run(() => api.patch(`/documents/${doc.id}`, { notes: notes || null }), 'Note enregistrée.');
    if (r.ok) reload();
  };
  const remove = async () => {
    const r = await run(() => api.del(`/documents/${doc.id}`), 'Document supprimé.');
    if (r.ok) nav('/documents');
  };
  const validate = () => (report?.requires_confirmation ? setModal('confirm') : post('validate', {}, 'Document validé.'));

  return (
    <>
      <Link to="/documents" className="back"><ArrowLeft size={16} /> Retour aux documents</Link>
      <div className="page-head">
        <div className="doc-title" style={{ flex: 1 }}>
          <div className="file-ic"><Icon size={21} /></div>
          <div style={{ minWidth: 0 }}>
            <h1 style={{ fontSize: 22 }}>{doc.original_filename}</h1>
            <div className="row" style={{ marginTop: 6, flexWrap: 'wrap' }}>
              <Badge tone={st.tone} dot>{st.label}</Badge><Badge tone="navy">{DOC_TYPES[doc.document_type]}</Badge>
              <span className="muted">{FILE_KINDS[doc.file_kind]} · {bytes(doc.size_bytes)}</span>
            </div>
          </div>
        </div>
        {canWrite && (
          <div className="page-actions">
            {review && <Button icon={CheckCircle2} variant="accent" loading={busy} disabled={report && !report.can_validate} onClick={validate}>Valider</Button>}
            {review && <Button variant="secondary" icon={Copy} onClick={() => setModal('duplicate')}>Marquer comme doublon</Button>}
            {['PENDING_REVIEW', 'UPLOADED', 'FAILED', 'REJECTED'].includes(doc.status) && <Button variant="secondary" icon={RefreshCw} loading={busy} onClick={() => post('reprocess', undefined, 'Extraction relancée.')}>Relancer l'extraction</Button>}
            {['PENDING_REVIEW', 'UPLOADED', 'FAILED'].includes(doc.status) && <Button variant="danger" icon={XCircle} onClick={() => setModal('reject')}>Rejeter</Button>}
            {((doc.status === 'VALIDATED' && isAdmin) || doc.status === 'DUPLICATE') && <Button variant="secondary" icon={RotateCcw} onClick={() => setModal('reopen')}>Rouvrir</Button>}
            {isAdmin && !locked && <Button variant="danger" icon={Trash2} onClick={() => setModal('delete')}>Supprimer</Button>}
          </div>
        )}
      </div>

      {doc.status_reason && ['FAILED', 'REJECTED', 'DUPLICATE'].includes(doc.status) && <div style={{ marginBottom: 16 }}><Alert tone={doc.status === 'FAILED' ? 'danger' : 'warn'}>{doc.status_reason}</Alert></div>}
      {doc.status === 'PROCESSING' && <div style={{ marginBottom: 16 }}><Alert tone="info" title="Extraction en cours">Le document est en cours d'analyse. Cette page se met à jour automatiquement.</Alert></div>}

      <div className="split">
        <Card title="Document original" pad={false} className="sticky"><Preview doc={doc} /></Card>

        <div className="stack">
          {review && report && (
            <Card title="Contrôle qualité" subtitle={`${report.counts.errors} erreur(s), ${report.counts.warnings} avertissement(s), ${report.counts.infos} information(s)`}
              action={report.can_validate ? <Badge tone="green" dot>Validable</Badge> : <Badge tone="red" dot>Bloqué</Badge>}>
              {report.issues.length === 0 && <Alert tone="success">Tous les contrôles sont satisfaits.</Alert>}
              {report.issues.map((i, n) => {
                const I = ISSUE_ICON[i.severity];
                return <div key={`${i.code}${n}`} className={`issue issue-${i.severity}`}><I size={18} /><div><b>{ISSUE_LABEL[i.severity]}</b>{i.message}</div></div>;
              })}
            </Card>
          )}

          {doc.document_type === 'UNKNOWN' && canWrite && !locked && (
            <Card title="Type de document à définir" subtitle="Le système n'a pas reconnu ce document.">
              <div className="row">
                <select className="select" value={newType} onChange={(e) => setNewType(e.target.value)}>
                  {Object.entries(DOC_TYPES).filter(([k]) => k !== 'UNKNOWN').map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
                <Button icon={RefreshCw} loading={busy} onClick={saveType}>Enregistrer et relancer</Button>
              </div>
            </Card>
          )}

          {hasData && (
            <Card title="Données extraites" subtitle={meta ? `Source : ${meta.source === 'pdf_text' ? 'texte du PDF' : meta.source === 'spreadsheet' ? 'tableur' : `OCR${meta.engine ? ` (${meta.engine})` : ''}`}` : undefined}
              action={<div className="row">
                <Confidence value={doc.extraction_confidence} />
                {review && canWrite && <Button size="sm" variant={editing ? 'secondary' : 'primary'} icon={Pencil} onClick={() => setEditing((v) => !v)}>{editing ? 'Fermer' : 'Corriger'}</Button>}
              </div>}>
              {editing && review
                ? (FAMILY[doc.document_type] === 'tabular'
                  ? <TabularEditor doc={doc} data={doc.extracted_data} onSaved={() => { setEditing(false); reload(); reloadChecks(); }} />
                  : <FieldsEditor doc={doc} data={doc.extracted_data} onSaved={() => { setEditing(false); reload(); reloadChecks(); }} />)
                : <ReadOnlyData doc={doc} data={doc.extracted_data} />}
              {meta?.corrected_fields?.length > 0 && <p className="muted" style={{ margin: '14px 0 0', fontSize: 12.5 }}>Champs corrigés manuellement : {meta.corrected_fields.join(', ')}.</p>}
              {meta?.llm_filled_fields?.length > 0 && <p className="muted" style={{ margin: '6px 0 0', fontSize: 12.5 }}>Champs complétés par le modèle local : {meta.llm_filled_fields.join(', ')}.</p>}
            </Card>
          )}

          <Card title="Informations">
            <div className="kv">
              <div><span>Importé par</span><b>{doc.uploaded_by?.name || '—'}</b></div>
              <div><span>Date d'import</span><b>{fdatetime(doc.created_at)}</b></div>
              <div><span>Revu le</span><b>{fdatetime(doc.reviewed_at)}</b></div>
              <div><span>Empreinte SHA-256</span><b className="mono">{doc.sha256.slice(0, 16)}…</b></div>
            </div>
            {canWrite && !locked && (
              <div style={{ marginTop: 16 }}>
                <Field label="Note interne">
                  <textarea className="textarea" maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
                </Field>
                <div style={{ marginTop: 8 }}><Button size="sm" variant="secondary" icon={Save} loading={busy} disabled={notes === (doc.notes || '')} onClick={saveNotes}>Enregistrer la note</Button></div>
              </div>
            )}
          </Card>

          <Card title="Historique">
            <ul className="timeline">
              {[...(doc.history || [])].reverse().map((e, i) => (
                <li key={i}>
                  <div className="row" style={{ flexWrap: 'wrap' }}>
                    {e.from_status && <><Badge tone={DOC_STATUS[e.from_status].tone}>{DOC_STATUS[e.from_status].label}</Badge><span className="muted">vers</span></>}
                    <Badge tone={DOC_STATUS[e.to_status].tone} dot>{DOC_STATUS[e.to_status].label}</Badge>
                  </div>
                  {e.comment && <div style={{ marginTop: 4 }}>{e.comment}</div>}
                  <small className="muted">{fdatetime(e.created_at)}</small>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>

      <Modal open={modal === 'confirm'} onClose={close} title="Confirmer la validation" width={560}
        footer={<><Button variant="secondary" onClick={close}>Annuler</Button><Button variant="accent" loading={busy} onClick={() => post('validate', { confirm_warnings: true }, 'Document validé.')}>Confirmer et valider</Button></>}>
        <p className="muted" style={{ marginTop: 0 }}>Les points suivants ne bloquent pas la validation, mais ils doivent être confirmés explicitement :</p>
        {report?.issues.filter((i) => i.severity === 'WARNING').map((i, n) => <div key={n} className="issue issue-WARNING"><AlertTriangle size={18} /><div>{i.message}</div></div>)}
      </Modal>
      <Modal open={modal === 'reject' || modal === 'reopen'} onClose={close} title={modal === 'reject' ? 'Rejeter le document' : 'Rouvrir le document'} width={480}
        footer={<><Button variant="secondary" onClick={close}>Annuler</Button>
          <Button variant={modal === 'reject' ? 'danger' : 'primary'} loading={busy} disabled={reason.trim().length < 3}
            onClick={() => (modal === 'reject' ? post('reject', { reason }, 'Document rejeté.') : post('reopen', { reason }, 'Document rouvert.'))}>
            {modal === 'reject' ? 'Rejeter' : 'Rouvrir'}</Button></>}>
        {modal === 'reopen' && doc.status === 'VALIDATED' && <div style={{ marginBottom: 12 }}><Alert tone="warn">Les factures et transactions créées par la validation seront supprimées.</Alert></div>}
        <Field label="Motif (3 caractères minimum)"><textarea className="textarea" autoFocus maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      </Modal>
      <ConfirmModal open={modal === 'duplicate'} onClose={close} loading={busy} title="Marquer comme doublon"
        text="Le système recherche automatiquement le document d'origine (même numéro de facture pour le même tiers). Ce document ne sera plus pris en compte dans les calculs."
        confirmLabel="Marquer comme doublon" onConfirm={() => post('mark-duplicate', {}, 'Document marqué comme doublon.')} />
      <ConfirmModal open={modal === 'delete'} onClose={close} loading={busy} danger title="Supprimer le document"
        text="Le fichier original et son historique seront supprimés définitivement." confirmLabel="Supprimer" onConfirm={remove} />
    </>
  );
}

export default function DocumentDetail() {
  const { id } = useParams();
  const { data, error, reload } = useFetch(() => api.get(`/documents/${id}`), [id]);
  const doc = data?.document;
  const busy = doc && ['UPLOADED', 'PROCESSING'].includes(doc.status);
  useEffect(() => {
    if (!busy) return undefined;
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [busy, reload]);

  if (error && !doc) return <ErrorState error={error} onRetry={reload} />;
  if (!doc) return <Loading />;
  return <Detail key={`${doc.id}-${doc.updated_at}`} doc={doc} reload={reload} />;
}