import {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {useAuth} from '../auth/AuthContext';
import type {Overview, PackageInfo} from '../api/types';
import {ApiError} from '../api/client';

export interface ShellData {
  overview: Overview | null;
  pkg: PackageInfo | null;
  error: string | null;
  loading: boolean;
  reload(): Promise<void>;
}

const Ctx = createContext<ShellData | null>(null);

export function useShellData(): ShellData {
  const v = useContext(Ctx);
  if (!v) throw new Error('useShellData needs <ShellDataProvider>');
  return v;
}

/** Loads the person's own overview and the package summary once for the signed-in shell; screens ask for a fresh copy with reload(). */
export function ShellDataProvider({children}: {children: ReactNode}) {
  const {api, user, mustChange} = useAuth();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [pkg, setPkg] = useState<PackageInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, p] = await Promise.all([api.overview(), api.packageInfo().catch(() => null)]);
      if (!alive.current) return;
      setOverview(ov); setPkg(p); setError(null);
    } catch (e) {
      if (!alive.current) return;
      if (e instanceof ApiError && (e.status === 401 || (e.status === 403 && mustChange))) return;   // the auth guard handles these
      setError(e instanceof Error ? e.message : 'unknown error');
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [api, mustChange]);

  useEffect(() => {
    alive.current = true;
    if (user && !mustChange) void reload(); else setLoading(false);
    return () => { alive.current = false; };
  }, [user, mustChange, reload]);

  const value = useMemo(() => ({overview, pkg, error, loading, reload}), [overview, pkg, error, loading, reload]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
