import {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {Navigate, Outlet, useLocation} from 'react-router';
import {ApiError, createApi, safeNext, type Api} from '../api/client';
import type {User} from '../api/types';
import {appHref} from '../logic/nav';

export type AuthStatus = 'loading' | 'in' | 'out';

export interface AuthValue {
  api: Api;
  status: AuthStatus;
  user: User | null;
  mustChange: boolean;
  login(username: string, password: string): Promise<{mustChange: boolean}>;
  logout(): Promise<void>;
  changePassword(oldPw: string, newPw: string): Promise<void>;
}

const Ctx = createContext<AuthValue | null>(null);

/** The one API client of the app (handlers are attached by AuthProvider). */
export const defaultApi: Api = createApi();

export function useAuth(): AuthValue {
  const v = useContext(Ctx);
  if (!v) throw new Error('useAuth needs <AuthProvider>');
  return v;
}

export function AuthProvider({api = defaultApi, children}: {api?: Api; children: ReactNode}) {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [user, setUser] = useState<User | null>(null);
  const [mustChange, setMustChange] = useState(false);
  const alive = useRef(true);

  const signedOut = useCallback(() => {
    setUser(null); setMustChange(false); setStatus('out');
  }, []);

  useEffect(() => {
    alive.current = true;
    // any later 401 (session ended, signed out in another tab) puts the person back on the sign-in screen without a page load
    api.configure({onUnauthorized: signedOut, onMustChange: () => setMustChange(true)});
    api.meQuiet().then(me => {
      if (!alive.current) return;
      setUser(me.user); setMustChange(!!me.must_change); setStatus('in');
    }, () => { if (alive.current) signedOut(); });
    return () => { alive.current = false; };
  }, [api, signedOut]);

  const value = useMemo<AuthValue>(() => ({
    api, status, user, mustChange,
    async login(username, password) {
      const j = await api.login(username, password);
      setUser(j.user); setMustChange(!!j.must_change); setStatus('in');
      return {mustChange: !!j.must_change};
    },
    async logout() {
      try { await api.logout(); } catch (e) { if (!(e instanceof ApiError)) throw e; }
      signedOut();
    },
    async changePassword(oldPw, newPw) {
      await api.changePassword(oldPw, newPw);
      setMustChange(false);
    },
  }), [api, status, user, mustChange, signedOut]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** Where to go after signing in: the `next` the guard put in the address, if it is a safe same-site path. An old classic address (`/review.html?task=pair`) is turned into its screen here. */
export function nextTarget(search: string): string {
  let n = safeNext(new URLSearchParams(search).get('next'), '/');
  if (/^\/[A-Za-z0-9_-]+\.html([?#]|$)/.test(n)) { const a = appHref(n); n = a.startsWith('/app') ? a.slice(4) || '/' : '/'; }
  return safeNext(n, '/');
}

const Loading = () => <p className="kiosk-loading" role="status">Loading…</p>;

/** Signed-in screens. Out -> sign-in (remembering where you were). Must change password -> only the password screen. */
export function RequireAuth() {
  const {status, mustChange} = useAuth();
  const loc = useLocation();
  if (status === 'loading') return <Loading />;
  const here = loc.pathname + loc.search;
  if (status === 'out') return <Navigate to={'/login' + (safeNext(here) !== '/' ? '?next=' + encodeURIComponent(here) : '')} replace />;
  if (mustChange && loc.pathname !== '/password') return <Navigate to={'/password' + (safeNext(here) !== '/' ? '?next=' + encodeURIComponent(here) : '')} replace />;
  return <Outlet />;
}

/** Administrator-only screens (used by the later phases; a reviewer is sent Home). */
export function RequireAdmin() {
  const {user, status} = useAuth();
  if (status === 'loading') return <Loading />;
  return user?.role === 'admin' ? <Outlet /> : <Navigate to="/" replace />;
}

/** The sign-in screen: if you are already in, skip it. */
export function PublicOnly() {
  const {status, mustChange} = useAuth();
  const loc = useLocation();
  if (status === 'loading') return <Loading />;
  if (status === 'in') {
    const next = nextTarget(loc.search);
    return <Navigate to={mustChange ? '/password' + (next !== '/' ? '?next=' + encodeURIComponent(next) : '') : next} replace />;
  }
  return <Outlet />;
}
