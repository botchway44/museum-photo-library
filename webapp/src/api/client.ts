/**
 * Typed API client. Port of the retired classic api.js, same behaviour:
 *  - every request sends the session cookie (credentials) and, for state-changing methods, X-CSRF-Token;
 *  - the CSRF token comes from GET /api/me and lives in memory only (never localStorage, never the URL);
 *  - 401 -> onUnauthorized() (the app sends the person to the sign-in screen) and an ApiError;
 *  - 403 with a "password change required" code -> onMustChange();
 *  - 403 on a write -> one CSRF refresh and one retry, then a clear error;
 *  - 429 -> ApiError with retryAfter seconds and a plain message.
 * fetch is injected so tests can drive it. Nothing here touches the DOM.
 */
import type {ImageMeta, LoginAnswer, Me, NamesAnswer, Overview, PackageInfo} from './types';

export class ApiError extends Error {
  status: number;
  code: string;
  retryAfter: number;
  detail: unknown;
  constructor(status: number, code: string, message: string, extra?: {retryAfter?: number; detail?: unknown}) {
    super(message || 'Request failed');
    this.name = 'ApiError';
    this.status = status;
    this.code = code || '';
    this.retryAfter = extra?.retryAfter ?? 0;
    this.detail = extra?.detail ?? null;
  }
}

/** A "next" target is only ever a same-site absolute path such as /app/help. Anything else becomes the fallback. */
export function safeNext(v: unknown, fallback = '/'): string {
  if (typeof v !== 'string' || v.length > 300) return fallback;
  if (v.charAt(0) !== '/') return fallback;
  if (v.charAt(1) === '/' || v.charAt(1) === '\\') return fallback;
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f\\]/.test(v)) return fallback;
  if (/^\/(login|index)(\.html)?(\?|$)/.test(v) || v === '/') return fallback;
  if (/^\/(password|login)(\/|\?|$)/.test(v)) return fallback;
  return v;
}

export function formatWait(seconds: number): string {
  const s = Math.max(1, Math.round(seconds));
  if (s < 90) return s + ' second' + (s === 1 ? '' : 's');
  const m = Math.ceil(s / 60);
  return m + ' minute' + (m === 1 ? '' : 's');
}

interface ErrorBody {
  error?: {code?: string; message?: string; retry_after?: number | string};
  detail?: string | {msg?: string}[];
}

export function messageFromBody(body: ErrorBody | null, status: number): string {
  if (body?.error && typeof body.error.message === 'string') return body.error.message;
  if (body && typeof body.detail === 'string') return body.detail;
  if (body && Array.isArray(body.detail) && body.detail[0]?.msg) return String(body.detail[0].msg);
  if (status === 401) return 'You are not signed in.';
  if (status === 403) return 'You are not allowed to do that.';
  if (status === 404) return 'Not found.';
  if (status === 422) return 'That value was not accepted.';
  if (status === 429) return 'Too many attempts.';
  return 'The server reported an error (' + status + ').';
}

function retrySeconds(headers: Headers | {get(k: string): string | null} | undefined, body: ErrorBody | null): number {
  const h = headers?.get ? headers.get('Retry-After') : null;
  let n = h ? parseInt(h, 10) : NaN;
  if (!isFinite(n) && body?.error?.retry_after) n = parseInt(String(body.error.retry_after), 10);
  return isFinite(n) && n > 0 ? n : 0;
}

const CHANGE_CODES = new Set(['must_change', 'password_change_required', 'must_change_password']);

export interface RequestOptions {
  body?: unknown;
  noRedirect?: boolean;
  noCsrf?: boolean;
  raw?: boolean;
  /** A multipart body (package import). */
  form?: FormData;
  /** The request body is sent as it is (a photograph for Find faces), with this content type. */
  rawBody?: boolean;
  contentType?: string;
  _retried?: boolean;
}

export interface ApiOptions {
  fetch?: typeof fetch;
  onUnauthorized?: () => void;
  onMustChange?: () => void;
}

export interface Api {
  request<T = unknown>(method: string, path: string, o?: RequestOptions): Promise<T>;
  csrf(): string | null;
  configure(handlers: {onUnauthorized?: () => void; onMustChange?: () => void}): void;
  me(force?: boolean): Promise<Me>;
  /** Like me() but never triggers the sign-in redirect (the sign-in screen asks "am I already in?"). */
  meQuiet(): Promise<Me>;
  login(username: string, password: string): Promise<LoginAnswer>;
  logout(): Promise<unknown>;
  changePassword(oldPw: string, newPw: string): Promise<unknown>;
  packageInfo(): Promise<PackageInfo>;
  overview(): Promise<Overview>;
  setPrefs(body: {intro_done?: boolean; why_hidden?: string[]}): Promise<unknown>;
  names(): Promise<NamesAnswer>;
  prefs(): Promise<{prefs?: {intro_done?: boolean; why_hidden?: string[]}} | null>;
  /** GET any read-only API path, e.g. api.get('/api/browse/albums'). Query values are encoded by q(). */
  get<T = unknown>(path: string, params?: Record<string, unknown>): Promise<T>;
  queue(task: string): Promise<{item_ids?: string[]; decisions?: Record<string, Record<string, unknown>>}>;
  item<T = Record<string, unknown>>(task: string, id: string, details?: boolean): Promise<T>;
  putDecision(task: string, id: string, body: Record<string, unknown>): Promise<unknown>;
  deleteDecision(task: string, id: string): Promise<unknown>;
  browseImage(id: string): Promise<ImageMeta>;
  putComment(imageId: string, body: Record<string, unknown>): Promise<unknown>;
}

/** Query string from a plain object: empty, null and undefined values are left out. */
export function q(params?: Record<string, unknown>): string {
  const parts: string[] = [];
  Object.keys(params ?? {}).forEach(k => {
    const v = params![k];
    if (v === undefined || v === null || v === '' || v === false) return;
    parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v === true ? '1' : String(v)));
  });
  return parts.length ? '?' + parts.join('&') : '';
}
const enc = encodeURIComponent;

export function createApi(opts: ApiOptions = {}): Api {
  const fetchFn: typeof fetch = opts.fetch ?? ((...a) => globalThis.fetch(...a));
  let handlers = {onUnauthorized: opts.onUnauthorized, onMustChange: opts.onMustChange};
  let csrf: string | null = null;
  let me: Me | null = null;

  async function request<T = unknown>(method: string, path: string, o: RequestOptions = {}): Promise<T> {
    const headers: Record<string, string> = {Accept: o.raw ? '*/*' : 'application/json'};
    const init: RequestInit = {method, credentials: 'same-origin', headers, cache: 'no-store'};
    const state = method !== 'GET' && method !== 'HEAD';
    if (state && !csrf && !o.noCsrf) {
      try { await loadMe(true); } catch { /* the request below reports the real problem */ }
    }
    if (state && csrf) headers['X-CSRF-Token'] = csrf;
    if (o.form) init.body = o.form;
    else if (o.rawBody) { headers['Content-Type'] = o.contentType || 'application/octet-stream'; init.body = o.body as BodyInit; }
    else if (o.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(o.body);
    }
    let res: Response;
    try {
      res = await fetchFn(path, init);
    } catch {
      throw new ApiError(0, 'network', 'Cannot reach the server.');
    }
    return handle<T>(res, method, path, o);
  }

  async function handle<T>(res: Response, method: string, path: string, o: RequestOptions): Promise<T> {
    const st = res.status;
    if (st >= 200 && st < 300) {
      if (o.raw) return res as unknown as T;
      if (st === 204) return null as T;
      const t = await res.text();
      return (t ? JSON.parse(t) : null) as T;
    }
    const t = await res.text();
    let body: ErrorBody | null = null;
    try { body = t ? JSON.parse(t) : null; } catch { body = null; }
    const code = body?.error?.code ?? '';
    let msg = messageFromBody(body, st);
    if (st === 401 && !o.noRedirect) {
      csrf = null; me = null;
      handlers.onUnauthorized?.();
      throw new ApiError(401, code || 'unauthorized', msg);
    }
    if (st === 403 && CHANGE_CODES.has(code) && !o.noRedirect) {
      handlers.onMustChange?.();
      throw new ApiError(403, code, msg);
    }
    if (st === 403 && method !== 'GET' && !o._retried && !o.noCsrf) {
      // the CSRF token may be stale (the session was rotated): fetch a fresh one once and retry
      const old = csrf;
      try { await loadMe(true); } catch { throw new ApiError(403, code || 'forbidden', msg); }
      if (csrf && csrf !== old) return request<T>(method, path, {...o, _retried: true});
      throw new ApiError(403, code || 'forbidden', msg);
    }
    const ra = st === 429 ? retrySeconds(res.headers, body) : 0;
    if (st === 429) msg = 'Too many attempts. Try again in ' + (ra ? formatWait(ra) : 'a few minutes') + '.';
    throw new ApiError(st, code, msg, {retryAfter: ra, detail: body});
  }

  async function loadMe(force?: boolean, noRedirect?: boolean): Promise<Me> {
    if (me && !force) return me;
    const j = await request<Me>('GET', '/api/me', {noRedirect: !!noRedirect, noCsrf: true});
    me = j;
    csrf = j?.csrf ?? null;
    return j;
  }

  return {
    request,
    csrf: () => csrf,
    configure(h) { handlers = {...handlers, ...h}; },
    me: force => loadMe(force),
    meQuiet: () => loadMe(true, true),
    async login(username, password) {
      const j = await request<LoginAnswer>('POST', '/api/login', {body: {username, password}, noRedirect: true, noCsrf: true});
      if (j?.csrf) csrf = j.csrf;
      me = null;
      return j;
    },
    async logout() {
      try {
        const r = await request('POST', '/api/logout', {noRedirect: true});
        csrf = null; me = null;
        return r;
      } catch (e) {
        csrf = null; me = null;
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    async changePassword(oldPw, newPw) {
      const r = await request('POST', '/api/me/password', {body: {old: oldPw, new: newPw}});
      try { await loadMe(true); } catch { /* the password was changed; the next request refreshes the session */ }
      return r;
    },
    packageInfo: () => request<PackageInfo>('GET', '/api/package'),
    overview: () => request<Overview>('GET', '/api/overview'),
    setPrefs: body => request('PUT', '/api/me/prefs', {body}),
    names: () => request<NamesAnswer>('GET', '/api/names'),
    prefs: () => request('GET', '/api/me/prefs'),
    get: <T>(path: string, params?: Record<string, unknown>) => request<T>('GET', path + q(params)),
    queue: task => request('GET', '/api/tasks/' + enc(task) + '/queue'),
    item: async <T>(task: string, id: string, details?: boolean) => {
      const j = await request<{item?: T}>('GET', '/api/tasks/' + enc(task) + '/items/' + enc(id) + (details ? '?details=1' : ''));
      return (j && j.item ? j.item : j) as T;
    },
    putDecision: (task, id, body) => request('PUT', '/api/decisions/' + enc(task) + '/' + enc(id), {body}),
    deleteDecision: (task, id) => request('DELETE', '/api/decisions/' + enc(task) + '/' + enc(id)),
    browseImage: async id => {
      const j = await request<{image?: ImageMeta}>('GET', '/api/browse/images/' + enc(id));
      return (j && j.image ? j.image : j) as ImageMeta;
    },
    putComment: (imageId, body) => request('PUT', '/api/comments/' + enc(imageId), {body}),
  };
}
