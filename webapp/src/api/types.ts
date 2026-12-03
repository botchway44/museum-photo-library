/** Shapes of the server's JSON (docs/reference/SERVER_API_NOTES.md). Only what the front end reads is typed. */

export type Role = 'admin' | 'reviewer';

export interface User {
  id: number;
  username: string;
  display_name: string;
  role: Role;
}

/** GET /api/me and the login answer. */
export interface Me {
  user: User;
  csrf: string;
  must_change: boolean;
  package_id?: string | null;
}

export interface LoginAnswer {
  user: User;
  csrf: string;
  must_change: boolean;
}

export type TaskId = 'pair' | 'label' | 'dup' | 'alias';

export interface TaskCounts {
  total: number;
  done: number;
  skipped: number;
  answered?: number;
  remaining?: number;
  next_item_id?: string | null;
}

export interface PaceEntry {
  n: number;
  median_sec: number | null;
}

export interface Pace {
  default_sec?: number;
  break_sec?: number;
  min_samples?: number;
  all?: PaceEntry;
  tasks?: Record<string, PaceEntry>;
}

export interface AnnotateSet {
  name: string;
  total: number;
  complete: number;
  remaining: number;
  next_image_id: string | null;
  blind: {total: number; done: number; skipped: number} | null;
  assisted: {total: number; done: number; skipped: number};
}

/** GET /api/overview: the signed-in person's OWN progress, counts and the id of the next item only. */
export interface Overview {
  package_id: string | null;
  contact: string;
  prefs: {intro_done: boolean; why_hidden: string[]};
  last_task: string | null;
  last_active_at: string | null;
  tasks: Partial<Record<TaskId, TaskCounts>>;
  comments: number;
  flags: number;
  annotate: {sets: AnnotateSet[]} | null;
  pace?: Pace;
  /** One fixed, non-blind photograph per Home tile (never a photograph a question refers to): id, thumbnail path, centre of the largest face in percent. */
  covers?: Record<string, Cover>;
}
export interface Cover { id: string; thumb?: string; focus?: {x: number; y: number} | null }

/** GET /api/package (only what the shell needs). */
export interface PackageInfo {
  package_id: string | null;
  counts?: Record<string, number>;
  features?: {photo_search?: boolean};
}

/** GET /api/names */
export interface KnownName {
  name: string;
  count: number;
}
export interface NamesAnswer {
  names: KnownName[];
}

/** GET /api/browse/images/{id}: size and face boxes in percent of the picture. */
export interface FaceBox { id: string; x: number; y: number; w: number; h: number }
export interface ImageMeta { id: string; w?: number; h?: number; faces?: FaceBox[] }
