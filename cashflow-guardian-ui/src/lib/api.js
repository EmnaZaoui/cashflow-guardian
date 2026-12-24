const BASE = `${import.meta.env.VITE_API_URL || ''}/api/v1`;

export const tokens = {
  access: () => localStorage.getItem('cg_access'),
  refresh: () => localStorage.getItem('cg_refresh'),
  set(access, refresh) {
    if (access) localStorage.setItem('cg_access', access);
    if (refresh) localStorage.setItem('cg_refresh', refresh);
  },
  clear() {
    localStorage.removeItem('cg_access');
    localStorage.removeItem('cg_refresh');
  },
};

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function parseError(res) {
  let body = null;
  try {
    body = await res.json();
  } catch {
    /* corps vide */
  }
  const e = body?.error;
  let message = e?.message || `Erreur ${res.status}`;
  if (Array.isArray(e?.details) && e.details.length) {
    const lines = e.details
      .slice(0, 3)
      .map((d) => (d.message ? (d.field ? `${d.field} : ${d.message}` : d.message) : null))
      .filter(Boolean);
    if (lines.length) message += ` ${lines.join(' ; ')}`;
  }
  return new ApiError(res.status, e?.code || 'error', message, e?.details);
}

function qs(params) {
  const u = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') u.append(k, v);
  });
  const s = u.toString();
  return s ? `?${s}` : '';
}

let refreshing = null;
function refreshAccess() {
  if (!refreshing) {
    refreshing = fetch(`${BASE}/auth/refresh`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${tokens.refresh()}` },
    })
      .then(async (r) => {
        if (!r.ok) throw new Error('refresh');
        tokens.set((await r.json()).access_token);
      })
      .finally(() => {
        refreshing = null;
      });
  }
  return refreshing;
}

async function send(path, opts = {}, retry = true) {
  const { method = 'GET', body, params, form, auth = true } = opts;
  const headers = {};
  if (auth && tokens.access()) headers.Authorization = `Bearer ${tokens.access()}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(`${BASE}${path}${qs(params)}`, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, 'network', "Serveur injoignable. Vérifie que l'API Flask est démarrée.");
  }
  if (res.status === 401 && auth && tokens.refresh()) {
    if (retry) {
      try {
        await refreshAccess();
        return send(path, opts, false);
      } catch {
     
      }
    }
    tokens.clear();
    window.dispatchEvent(new Event('cg:logout'));
  }
  return res;
}

export async function request(path, opts = {}) {
  const res = await send(path, opts);
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return null;
  const type = res.headers.get('content-type') || '';
  return type.includes('json') ? res.json() : res.blob();
}

export const api = {
  get: (p, params) => request(p, { params }),
  post: (p, body, o = {}) => request(p, { method: 'POST', body, ...o }),
  patch: (p, body) => request(p, { method: 'PATCH', body }),
  del: (p) => request(p, { method: 'DELETE' }),
  upload: (p, form) => request(p, { method: 'POST', form }),
  blob: (p, params) => request(p, { params }),
};

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}