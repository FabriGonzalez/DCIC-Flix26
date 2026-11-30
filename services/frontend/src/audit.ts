// Auditoría de la limpieza según GET /api/audit/summary y /api/audit/records (README, "Auditoría").

import { getJson, type Fetched } from "./api";

export type AuditCollection = "movies" | "reviews";

/** Una regla, con los campos que cambió. `documents` cuenta cada documento una vez. */
export interface RuleCount {
  collection: AuditCollection;
  rule: string;
  changes: number;
  documents: number;
  fields: { field: string; changes: number }[]; // de más a menos cambios
}

export interface CollectionTotals {
  reviewed: number;
  modified: number;
  deleted: Record<string, number>; // motivo del soft delete → cantidad
}

export interface AuditSummary {
  cleaning: { startedAt: string | null; finishedAt: string | null; seconds: number | null };
  totals: Record<AuditCollection, CollectionTotals>;
  rules: RuleCount[];
}

/** Un cambio tal como lo guardó el cleaning-agent. `before` es el valor crudo del dataset. */
export interface Change {
  field: string;
  rule: string;
  before: unknown;
  after: unknown;
  note: string | null; // justificación del LLM (B15), si la hay
}

interface RecordBase {
  id: string;
  deleted: boolean;
  deletedReason: string | null;
  changes: Change[];
}

export interface MovieRecord extends RecordBase {
  collection: "movies";
  title: string | null;
  year: number | null;
  mergedInto: string | null;
}

export interface ReviewRecord extends RecordBase {
  collection: "reviews";
  movieId: string | null;
  movieTitle: string | null;
  userId: string | null;
  userName: string | null;
  comment: string | null;
}

export type AuditRecord = MovieRecord | ReviewRecord;

export interface RecordsPage {
  items: AuditRecord[];
  page: number;
  pageSize: number;
  total: number;
}

export type SummaryResult = { kind: "loading" } | Fetched<AuditSummary>;
export type RecordsResult = { kind: "loading" } | Fetched<RecordsPage>;

export function fetchSummary(signal: AbortSignal): Promise<SummaryResult> {
  return getJson<AuditSummary>("/api/audit/summary", signal);
}

export interface RecordsFilter {
  collection: AuditCollection | null;
  rule: string | null;
  page: number;
}

export function fetchRecords({ collection, rule, page }: RecordsFilter, signal: AbortSignal): Promise<RecordsResult> {
  const params = new URLSearchParams({ page: String(page) });
  if (collection) params.set("collection", collection);
  if (rule) params.set("rule", rule);
  return getJson<RecordsPage>(`/api/audit/records?${params}`, signal);
}
