import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileSpreadsheet, FileText, Image as ImageIcon, Search, UploadCloud, X } from 'lucide-react';
import {
  Alert, Badge, Button, Card, EmptyState, ErrorState, Field, Loading, Modal, PageHeader, Pagination, Tabs,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { api, ApiError } from '../lib/api';
import { DOC_STATUS, DOC_TYPES, FILE_KINDS } from '../lib/constants';
import { bytes, fdatetime } from '../lib/format';
import { useDebounce, useFetch } from '../lib/hooks';

const TABS = [
  { value: '', label: 'Tous' }, { value: 'PENDING_REVIEW', label: 'À vérifier' },
  { value: 'VALIDATED', label: 'Validés' }, { value: 'REJECTED', label: 'Rejetés' },
  { value: 'FAILED', label: 'Échecs' }, { value: 'DUPLICATE', label: 'Doublons' },
];
const KIND_ICON = { PDF: FileText, IMAGE: ImageIcon, EXCEL: FileSpreadsheet, CSV: FileSpreadsheet };
const MAX_MB = 10;
const MAX_FILES = 10;
const ACCEPT = '.pdf,.png,.jpg,.jpeg,.webp,.tif,.tiff,.xlsx,.csv';

export function Confidence({ value }) {
  if (value === null || value === undefined) return <span className="muted">—</span>;
  const p = Math.round(value * 100);
  const color = p >= 85 ? 'var(--green)' : p >= 60 ? 'var(--yellow)' : 'var(--orange)';
  return (
    <div className="conf">
      <div className="progress"><i style={{ width: `${p}%`, background: color }} /></div>
      <span className="num">{p} %</span>
    </div>
  );
}

function UploadModal({ open, onClose, onDone }) {
  const toast = useToast();
  const input = useRef(null);
  const [files, setFiles] = useState([]);
  const [type, setType] = useState('UNKNOWN');
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState([]);

  useEffect(() => {
    if (open) { setFiles([]); setType('UNKNOWN'); setProblems([]); }
  }, [open]);

  const add = (list) => {
    const next = [...files];
    const rejected = [];
    Array.from(list).forEach((f) => {
      if (f.size > MAX_MB * 1048576) rejected.push(`${f.name} : dépasse ${MAX_MB} Mo`);
      else if (next.length >= MAX_FILES) rejected.push(`${f.name} : maximum ${MAX_FILES} fichiers`);
      else if (!next.some((x) => x.name === f.name && x.size === f.size)) next.push(f);
    });
    setFiles(next);
    setProblems(rejected);
  };

  const submit = async () => {
    setBusy(true);
    setProblems([]);
    try {
      const form = new FormData();
      files.forEach((f) => form.append('files', f));
      if (type !== 'UNKNOWN') form.append('document_type', type);
      const res = await api.upload('/documents', form);
      const n = res.items.length;
      toast.success(`${n} document${n > 1 ? 's' : ''} importé${n > 1 ? 's' : ''}. Extraction en cours.`);
      if (res.errors?.length) res.errors.forEach((e) => toast.error(`${e.filename} : ${e.message}`));
      onDone();
      onClose();
    } catch (e) {
      if (e instanceof ApiError && Array.isArray(e.details)) {
        setProblems(e.details.map((d) => `${d.filename || ''} ${d.message}`.trim()));
      } else setProblems([e.message]);
    } finally {
      setBusy(false);
    }
  };
  

  return (
    <Modal open={open} onClose={onClose} title="Importer des documents" width={600}
      footer={<>
        <Button variant="secondary" onClick={onClose}>Annuler</Button>
        <Button icon={UploadCloud} disabled={!files.length} loading={busy} onClick={submit}>
          Importer {files.length ? `(${files.length})` : ''}
        </Button>
      </>}>
      <div className="stack-sm">
        <div className={`dropzone ${over ? 'over' : ''}`} onClick={() => input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files); }}>
          <UploadCloud size={32} />
          <b>Glissez vos fichiers ici ou cliquez pour parcourir</b>
          <span>PDF, images (PNG, JPEG, WEBP, TIFF), Excel (.xlsx) et CSV. {MAX_MB} Mo maximum par fichier.</span>
          <input ref={input} type="file" multiple accept={ACCEPT} hidden onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
        </div>
        {files.map((f, i) => {
          const I = f.name.match(/\.(xlsx|csv)$/i) ? FileSpreadsheet : f.name.match(/\.pdf$/i) ? FileText : ImageIcon;
          return (
            <div className="file-row" key={`${f.name}${i}`}>
              <I size={18} className="file-ic-sm" /><span>{f.name}</span>
              <small className="muted">{bytes(f.size)}</small>
              <button type="button" className="icon-btn" aria-label="Retirer" onClick={() => setFiles(files.filter((_, j) => j !== i))}><X size={15} /></button>
            </div>
          );
        })}
        <Field label="Type de document" hint="Laissez « Détection automatique » si vous n'êtes pas certain : le système le déduira du contenu.">
          <select className="select" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="UNKNOWN">Détection automatique</option>
            {Object.entries(DOC_TYPES).filter(([k]) => k !== 'UNKNOWN').map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
        {problems.length > 0 && <Alert tone="danger">{problems.map((p) => <div key={p}>{p}</div>)}</Alert>}
      </div>
    </Modal>
  );
}

export default function Documents() {
  const nav = useNavigate();
  const { canWrite } = useAuth();
  const [status, setStatus] = useState('');
  const [kind, setKind] = useState('');
  const [type, setType] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [upload, setUpload] = useState(false);
  const q = useDebounce(search);

  const { data, loading, error, reload } = useFetch(
    () => api.get('/documents', { page, per_page: 15, status, file_kind: kind, document_type: type, search: q }),
    [page, status, kind, type, q]
  );
  useEffect(() => setPage(1), [status, kind, type, q]);

  const processing = data?.items.some((d) => d.status === 'UPLOADED' || d.status === 'PROCESSING');
  useEffect(() => {
    if (!processing) return undefined;
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [processing, reload]);

  return (
    <>
      <PageHeader title="Documents" subtitle="Importez vos factures, reçus et relevés : l'extraction est automatique, la validation reste humaine."
        actions={canWrite && <Button icon={UploadCloud} variant="accent" onClick={() => setUpload(true)}>Importer</Button>} />
      <Tabs tabs={TABS} value={status} onChange={setStatus} />
      <div className="toolbar">
        <div className="search"><Search size={16} /><input className="input" placeholder="Rechercher un nom de fichier" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
        <select className="select" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">Tous les types</option>
          {Object.entries(DOC_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select className="select" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">Tous les formats</option>
          {Object.entries(FILE_KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {processing && <span className="muted row"><i className="spin" style={{ display: 'inline-block', width: 12, height: 12, border: '2px solid var(--orange)', borderTopColor: 'transparent', borderRadius: '50%' }} /> Traitement en cours…</span>}
      </div>

      <Card pad={false}>
        {error && !data ? <ErrorState error={error} onRetry={reload} /> : !data ? <Loading /> : data.items.length === 0 ? (
          <EmptyState icon={FileText} title="Aucun document" text="Importez une facture, un reçu ou un relevé pour démarrer l'analyse."
            action={canWrite && <Button icon={UploadCloud} onClick={() => setUpload(true)}>Importer des documents</Button>} />
        ) : (
          <>
            <div className="table-wrap" style={{ opacity: loading ? 0.7 : 1 }}>
              <table className="table">
                <thead><tr><th>Document</th><th>Type</th><th>Statut</th><th>Confiance</th><th>Importé par</th><th>Date</th></tr></thead>
                <tbody>
                  {data.items.map((d) => {
                    const I = KIND_ICON[d.file_kind] || FileText;
                    const st = DOC_STATUS[d.status];
                    return (
                      <tr key={d.id} className="click" onClick={() => nav(`/documents/${d.id}`)}>
                        <td><div className="doc-title"><div className="file-ic"><I size={19} /></div><div style={{ minWidth: 0 }}><b style={{ maxWidth: 300 }}>{d.original_filename}</b><small className="muted">{FILE_KINDS[d.file_kind]} · {bytes(d.size_bytes)}</small></div></div></td>
                        <td>{DOC_TYPES[d.document_type]}</td>
                        <td><Badge tone={st.tone} dot>{st.label}</Badge></td>
                        <td><Confidence value={d.extraction_confidence} /></td>
                        <td>{d.uploaded_by?.name || '—'}</td>
                        <td className="num">{fdatetime(d.created_at)}</td>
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
      <UploadModal open={upload} onClose={() => setUpload(false)} onDone={reload} />
    </>
  );
}