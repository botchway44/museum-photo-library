import {describe, expect, it, vi} from 'vitest';
import {ApiError, createApi, formatWait, safeNext} from './client';

function resp(status: number, body?: unknown, headers: Record<string, string> = {}) {
  const h = new Map(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v]));
  return {status, ok: status >= 200 && status < 300, headers: {get: (k: string) => h.get(k.toLowerCase()) ?? null},
    text: async () => (body === undefined ? '' : typeof body === 'string' ? body : JSON.stringify(body))} as unknown as Response;
}
type Call = {url: string; init: RequestInit & {headers: Record<string, string>}};
function mockFetch(handler: (url: string, init: Call['init'], n: number) => Response | Promise<Response>) {
  const calls: Call[] = [];
  const f = vi.fn(async (url: string, init: Call['init']) => { calls.push({url, init}); return handler(url, init, calls.length); });
  return Object.assign(f as unknown as typeof fetch, {calls});
}
const ME = {user: {id: 1, username: 'a', display_name: 'A', role: 'reviewer'}, csrf: 'TOK1', must_change: false};

describe('safeNext', () => {
  it('keeps same-site absolute paths', () => {
    expect(safeNext('/help')).toBe('/help');
    expect(safeNext('/review.html?x=1')).toBe('/review.html?x=1');
  });
  it.each(['//evil.com', 'https://evil.com', '/\\evil.com', 'javascript:alert(1)', '', null, undefined, 'help', '/a\nb', '/login', '/login.html', '/password', '/'])('refuses %s', bad => {
    expect(safeNext(bad)).toBe('/');
  });
});

describe('api client', () => {
  it('sends credentials, and the CSRF token from /api/me on writes only', async () => {
    const f = mockFetch(url => (url === '/api/me' ? resp(200, ME) : resp(200, {ok: true})));
    const api = createApi({fetch: f});
    await api.packageInfo();
    expect(f.calls[0].init.credentials).toBe('same-origin');
    expect(f.calls[0].init.headers['X-CSRF-Token']).toBeUndefined();
    await api.setPrefs({intro_done: true});
    const put = f.calls.find(c => c.init.method === 'PUT')!;
    expect(put.init.headers['X-CSRF-Token']).toBe('TOK1');
    expect(put.url).toBe('/api/me/prefs');
    expect(put.init.headers['Content-Type']).toBe('application/json');
    expect(put.url).not.toContain('TOK1');
    expect(String(put.init.body)).not.toContain('TOK1');
  });

  it('401 calls onUnauthorized once and throws; the login call itself does not', async () => {
    const onUnauthorized = vi.fn();
    const api = createApi({fetch: mockFetch(() => resp(401, {error: {code: 'unauthenticated', message: 'x'}})), onUnauthorized});
    await expect(api.overview()).rejects.toMatchObject({status: 401});
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    const api2 = createApi({fetch: mockFetch(() => resp(401, {error: {code: 'invalid_credentials', message: 'Invalid username or password.'}})), onUnauthorized});
    await expect(api2.login('u', 'p')).rejects.toMatchObject({status: 401, message: 'Invalid username or password.'});
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('meQuiet never triggers the sign-in redirect', async () => {
    const onUnauthorized = vi.fn();
    const api = createApi({fetch: mockFetch(() => resp(401, {})), onUnauthorized});
    await expect(api.meQuiet()).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it('403 with a password-change code sends the person to the password screen', async () => {
    const onMustChange = vi.fn();
    const api = createApi({fetch: mockFetch(() => resp(403, {error: {code: 'password_change_required', message: 'Change your password.'}})), onMustChange});
    await expect(api.overview()).rejects.toMatchObject({status: 403, code: 'password_change_required'});
    expect(onMustChange).toHaveBeenCalledTimes(1);
  });

  it('a 403 on a write refreshes the CSRF token once and retries', async () => {
    let me = 0;
    const f = mockFetch((url, init) => {
      if (url === '/api/me') { me++; return resp(200, {...ME, csrf: me === 1 ? 'OLD' : 'NEW'}); }
      return init.headers['X-CSRF-Token'] === 'NEW' ? resp(200, {ok: true}) : resp(403, {error: {code: 'csrf_failed', message: 'Missing or invalid CSRF token.'}});
    });
    const api = createApi({fetch: f});
    await expect(api.setPrefs({intro_done: true})).resolves.toEqual({ok: true});
    expect(f.calls.filter(c => c.init.method === 'PUT').map(c => c.init.headers['X-CSRF-Token'])).toEqual(['OLD', 'NEW']);
  });

  it('a second 403 with the same token is a plain error (no retry loop)', async () => {
    const f = mockFetch(url => (url === '/api/me' ? resp(200, ME) : resp(403, {error: {code: 'forbidden', message: 'No.'}})));
    const api = createApi({fetch: f});
    await expect(api.setPrefs({intro_done: true})).rejects.toMatchObject({status: 403, message: 'No.'});
    expect(f.calls.filter(c => c.init.method === 'PUT')).toHaveLength(1);
  });

  it('429 gives a plain message with the wait', async () => {
    const api = createApi({fetch: mockFetch(() => resp(429, {}, {'Retry-After': '120'}))});
    await expect(api.login('u', 'p')).rejects.toMatchObject({status: 429, retryAfter: 120, message: 'Too many attempts. Try again in 2 minutes.'});
    expect(formatWait(30)).toBe('30 seconds');
    expect(formatWait(1)).toBe('1 second');
  });

  it('422 shows the server message; a framework-shaped body also works', async () => {
    const a = createApi({fetch: mockFetch(() => resp(422, {error: {code: 'weak_password', message: 'Password too short.'}}))});
    await expect(a.changePassword('a', 'b')).rejects.toMatchObject({status: 422, code: 'weak_password', message: 'Password too short.'});
    const b = createApi({fetch: mockFetch(() => resp(422, {detail: [{msg: 'bad'}]}))});
    await expect(b.overview()).rejects.toMatchObject({message: 'bad'});
  });

  it('a network failure is status 0, never a thrown TypeError', async () => {
    const api = createApi({fetch: (() => { throw new TypeError('x'); }) as unknown as typeof fetch});
    await expect(api.overview()).rejects.toMatchObject({name: 'ApiError', status: 0, code: 'network'});
  });

  it('login keeps the CSRF token it gets back; logout clears state and tolerates a 401', async () => {
    const f = mockFetch((url, init) => {
      if (url === '/api/login') return resp(200, {...ME, must_change: true});
      if (url === '/api/logout') return resp(401, {});
      return resp(200, {ok: true});
    });
    const api = createApi({fetch: f});
    const j = await api.login('a', 'pw');
    expect(j.must_change).toBe(true);
    expect(api.csrf()).toBe('TOK1');
    await expect(api.logout()).resolves.toBeNull();
    expect(api.csrf()).toBeNull();
  });

  it('changePassword reloads /api/me for the rotated CSRF token', async () => {
    let n = 0;
    const f = mockFetch(url => (url === '/api/me' ? resp(200, {...ME, csrf: 'ROT' + ++n}) : resp(200, {ok: true, csrf: 'x'})));
    const api = createApi({fetch: f});
    await api.changePassword('old', 'new-password-1');
    expect(api.csrf()).toMatch(/^ROT/);
    const post = f.calls.find(c => c.url === '/api/me/password')!;
    expect(JSON.parse(String(post.init.body))).toEqual({old: 'old', new: 'new-password-1'});
  });
});
