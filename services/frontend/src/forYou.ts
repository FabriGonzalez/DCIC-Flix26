// La fila "Para vos" según GET /api/users/{id}/recommendations (docs/recomendador.md 3.5).

import { getJson, type Fetched } from "./api";
import type { MovieCard } from "./movies";

/** content: por sus votos · genres: lo mejor de los géneros que eligió · none: sin fila. */
export type ForYouSource = "content" | "genres" | "none";

export interface ForYouItem extends MovieCard {
  /** La película votada que más aportó a esta recomendación (solo con source "content"). */
  because: { id: string; title: string | null } | null;
}

export interface ForYou {
  source: ForYouSource;
  items: ForYouItem[];
}

export type ForYouResult = { kind: "loading" } | Fetched<ForYou>;

/** 409 = el sistema no está listo; 503 = algo no responde. En los dos, hay que volver a consultar el estado. */
export function fetchForYou(userId: string, signal: AbortSignal): Promise<ForYouResult> {
  return getJson<ForYou>(`/api/users/${encodeURIComponent(userId)}/recommendations`, signal);
}
