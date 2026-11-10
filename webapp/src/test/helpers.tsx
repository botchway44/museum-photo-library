import {render} from '@testing-library/react';
import {MemoryRouter} from 'react-router';
import {LinkProvider} from '@astryxdesign/core/Link';
import {AuthProvider} from '../auth/AuthContext';
import {AppRoutes} from '../App';
import {AppLink} from '../layout/AppLink';
import {ThemeProvider} from '../theme/ThemeProvider';
import {ApiError, type Api} from '../api/client';
import type {Me, Overview, User} from '../api/types';

export const REVIEWER: User = {id: 2, username: 'review1', display_name: 'Reviewer One', role: 'reviewer'};
export const ADMIN: User = {id: 1, username: 'boss', display_name: 'The Boss', role: 'admin'};

export function me(user: User = REVIEWER, extra: Partial<Me> = {}): Me {
  return {user, csrf: 'TOK', must_change: false, package_id: 'pkg1', ...extra};
}

export function overview(extra: Partial<Overview> = {}): Overview {
  return {
    package_id: 'pkg1', contact: '', prefs: {intro_done: true, why_hidden: []}, last_task: null, last_active_at: null,
    tasks: {pair: {total: 12, done: 2, skipped: 1, next_item_id: 'P7'}, label: {total: 6, done: 0, skipped: 0, next_item_id: 'L1'},
      dup: {total: 6, done: 6, skipped: 0, next_item_id: null}, alias: {total: 0, done: 0, skipped: 0, next_item_id: null}},
    comments: 0, flags: 0, annotate: null,
    pace: {default_sec: 25, all: {n: 0, median_sec: null}, tasks: {}},
    ...extra,
  };
}

/** A fake Api: every method resolves from `over`; `me` rejects with 401 when `signedOut`. */
export function fakeApi(over: Partial<Api> & {signedOut?: boolean; meValue?: Me; ov?: Overview} = {}): Api & {handlers: {onUnauthorized?: () => void; onMustChange?: () => void}} {
  const handlers: {onUnauthorized?: () => void; onMustChange?: () => void} = {};
  const meV = over.meValue ?? me();
  const unauth = () => Promise.reject(new ApiError(401, 'unauthenticated', 'Authentication required.'));
  const api = {
    handlers,
    request: () => Promise.resolve(null as never),
    csrf: () => 'TOK',
    configure: (h: typeof handlers) => Object.assign(handlers, h),
    me: () => (over.signedOut ? unauth() : Promise.resolve(meV)),
    meQuiet: () => (over.signedOut ? unauth() : Promise.resolve(meV)),
    login: () => Promise.resolve({user: meV.user, csrf: 'TOK', must_change: meV.must_change}),
    logout: () => Promise.resolve(null),
    changePassword: () => Promise.resolve(null),
    packageInfo: () => Promise.resolve({package_id: 'pkg1', counts: {}}),
    overview: () => Promise.resolve(over.ov ?? overview()),
    setPrefs: () => Promise.resolve(null),
    names: () => Promise.resolve({names: []}),
    prefs: () => Promise.resolve({prefs: {intro_done: true, why_hidden: []}}),
    get: () => Promise.resolve(null as never),
    queue: () => Promise.resolve({item_ids: [], decisions: {}}),
    item: () => Promise.resolve({} as never),
    putDecision: () => Promise.resolve(null),
    deleteDecision: () => Promise.resolve(null),
    browseImage: (id: string) => Promise.resolve({id}),
    putComment: () => Promise.resolve(null),
    ...over,
  };
  return api as never;
}

export function renderApp(api: Api, path = '/') {
  return render(
    <ThemeProvider initial="light">
      <LinkProvider component={AppLink}>
        <MemoryRouter initialEntries={[path]}>
          <AuthProvider api={api}><AppRoutes /></AuthProvider>
        </MemoryRouter>
      </LinkProvider>
    </ThemeProvider>,
  );
}
