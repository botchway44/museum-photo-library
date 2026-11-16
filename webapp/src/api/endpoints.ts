/** Endpoints of Face labelling, the admin pages and Find faces, over the one Api object (same paths and bodies as the classic pages used). */
import type {Api} from './client';
import {q} from './client';
import type {Entry, ImageDetail, ServerRecord} from '../logic/annotateCore';

const enc = encodeURIComponent;

export interface AnnotateList {
  package_id: string; page_id?: string; set: string; images: Entry[]; names?: string[]; sets?: {name: string; total: number}[];
  policy?: {sha256?: string; line?: string}; progress?: unknown;
}
export interface AnnotateImage extends ImageDetail { mode?: string; unlocked?: boolean; record?: (ServerRecord & {updated_at: string}) | null; policy_sha256?: string }
export interface SaveAnswer { record: {image_decision?: string; skip_reason?: string; updated_at: string; faces: unknown[]}; changed?: boolean }

export interface PolicyRun { t: string; b?: boolean; c?: boolean }
export type PolicyBlock =
  | {type: 'h'; level: number; id: string; runs: PolicyRun[]}
  | {type: 'p'; runs: PolicyRun[]}
  | {type: 'ul' | 'ol'; items: PolicyRun[][]}
  | {type: 'table'; head: PolicyRun[][]; rows: PolicyRun[][][]};
export interface PolicyDoc { sha256?: string; line?: string; blocks: PolicyBlock[] }

export const policyDoc = (api: Api) => api.request<PolicyDoc>('GET', '/api/annotate/policy.json');

export const annotateApi = (api: Api) => ({
  images: (set?: string) => api.request<AnnotateList>('GET', '/api/annotate/images' + (set ? '?set=' + enc(set) : '')),
  image: (id: string, mode?: string) => api.request<AnnotateImage>('GET', '/api/annotate/images/' + enc(id) + (mode ? '?mode=' + enc(mode) : '')),
  save: (id: string, body: Record<string, unknown>) => api.request<SaveAnswer>('PUT', '/api/annotate/images/' + enc(id), {body}),
  unlock: (id: string) => api.request<{unlocked: boolean; created: boolean}>('POST', '/api/annotate/images/' + enc(id) + '/unlock', {body: {}}),
});
export type AnnotateApi = ReturnType<typeof annotateApi>;

// ---------------------------------------------------------------- admin
export interface TaskProg { total: number; done: number; skipped?: number }
export interface AdminUser { id: number; username: string; display_name?: string; role: string; disabled?: boolean; must_change?: boolean; last_login_at?: string | null }

const text = (api: Api, path: string) => api.request<Response>('GET', path, {raw: true}).then(r => r.text());

export const adminApi = (api: Api) => ({
  users: () => api.request<unknown>('GET', '/api/admin/users'),
  createUser: (body: Record<string, unknown>) => api.request<Record<string, unknown>>('POST', '/api/admin/users', {body}),
  resetPassword: (id: number | string, body?: Record<string, unknown>) => api.request<Record<string, unknown>>('POST', '/api/admin/users/' + enc(id) + '/reset-password', {body: body ?? {}}),
  setDisabled: (id: number | string, disabled: boolean) => api.request('POST', '/api/admin/users/' + enc(id) + '/disable', {body: {disabled: !!disabled}}),
  progress: () => api.request<unknown>('GET', '/api/admin/progress'),
  agreement: () => api.request<unknown>('GET', '/api/admin/agreement'),
  team: () => api.request<TeamData>('GET', '/api/admin/team'),
  annotateProgress: () => api.request<AnnotateProgress>('GET', '/api/admin/annotate/progress'),
  annotateExport: (user: string, mode: string, safe: boolean, set?: string) => text(api, '/api/admin/annotate/export.csv' + q({user, mode, safe: safe ? 1 : '', set: set || ''})),
  annotateSuggestions: (safe: boolean) => text(api, '/api/admin/annotate/suggestions.csv' + q({safe: safe ? 1 : ''})),
  annotateExportCombined: (safe: boolean) => text(api, '/api/admin/annotate/export-combined.csv' + q({safe: safe ? 1 : ''})),
  relationshipsCsv: () => text(api, '/api/admin/relationships.csv'),
  exportCsv: (safe: boolean) => text(api, '/api/admin/export.csv' + q({safe: safe ? 1 : ''})),
  photoSearchSettings: () => api.request<PhotoSearchSettings>('GET', '/api/admin/photo-search'),
  setPhotoSearch: (enabled: boolean) => api.request<PhotoSearchSettings>('PUT', '/api/admin/photo-search', {body: {enabled: !!enabled}}),
  importPackage: (file: File, force: boolean) => { const f = new FormData(); f.append('file', file); return api.request<{package_id?: string}>('POST', '/api/admin/package' + (force ? '?force=1' : ''), {form: f}); },
});

export interface PhotoSearchSettings {
  env_flag: boolean; enabled: boolean; effective: boolean;
  engine?: {available?: boolean; reason?: string}; gallery?: {available?: boolean; faces?: number; reason?: string};
}
export interface AnnotateProgress {
  available?: boolean; suggestions?: boolean; n_groups?: number;
  users?: {username: string; blind?: TaskProg; assisted?: TaskProg; groups?: TaskProg; unlocked?: number; last_update?: string | null}[];
}
export interface TeamUser {
  username: string; display_name?: string; role: string; disabled?: boolean; last_active_at?: string | null;
  tasks: Record<string, TaskProg>; annotate?: {complete: number; total: number}[];
}
export interface TeamData {
  users: TeamUser[]; annotate?: unknown;
  tasks: Record<string, {answers?: number; reviewers?: number; total?: number; shared_items?: number}>;
  coverage?: Record<string, {total: number; zero: number; one: number; two_plus: number}>;
  agreement?: {reviewer_a: string; reviewer_b: string; task: string; n_overlap: number; n_agree: number; pct_agreement: number | null; kappa?: number | null; note?: string}[];
  controls?: {per_reviewer?: Record<string, ControlRow>; overall?: ControlRow};
}
export interface ControlRow { control_n: number; control_accepted: number; control_rate: number | null; regular_n: number; regular_accepted: number; regular_rate: number | null }

// ---------------------------------------------------------------- Find faces
export interface PhotoSearchStatus { ready?: boolean; reason?: string; notice?: string; limits?: {max_bytes?: number} }
export interface SearchMatch { score: number; image: {id: string; name?: string; album?: string; file?: string; thumb?: string} }
export interface SearchFace { index: number; box?: {x: number; y: number; w: number; h: number}; matches: SearchMatch[] }
export interface SearchResult { faces: SearchFace[]; note?: string; n_faces_found?: number; n_faces_searched?: number }
export const photoSearchApi = (api: Api) => ({
  status: () => api.request<PhotoSearchStatus>('GET', '/api/photo-search'),
  search: (file: File) => api.request<SearchResult>('POST', '/api/photo-search', {body: file, rawBody: true, contentType: file.type && /^image\//.test(file.type) ? file.type : 'application/octet-stream'}),
});
