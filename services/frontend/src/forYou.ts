// La fila "Para vos" según GET /api/users/{id}/recommendations (docs/recomendador.md 3.5).

import { useCallback, useEffect, useState } from "react";

import { getJson, type Fetched } from "./api";
import type { MovieCard } from "./movies";
import { isReady, useSystemStatus } from "./status";
import { useUser } from "./user";
import { useUserGenres } from "./userGenresContext";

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

export interface ForYouState {
  result: ForYouResult;
  retry: () => void;
}

/**
 * "Para vos" del usuario elegido. La leen la destacada y la fila (Catalog): un solo pedido para
 * las dos. null: no corresponde pedirla, porque no hay usuario o el sistema no está en "ready".
 */
export function useForYou(): ForYouState | null {
  const userId = useUser().user?.id ?? null;
  const { result: status, recheck } = useSystemStatus();
  const ready = isReady(status);
  const genresVersion = useUserGenres().version; // al guardar géneros, la fila cambia
  const [attempt, setAttempt] = useState(0);
  // Cada resultado con el usuario que lo pidió. Al cambiar de usuario, el primer render pasa
  // antes que el efecto: sin esto mostraría la fila del anterior con el nombre del nuevo.
  const [fetched, setFetched] = useState<{ userId: string; result: ForYouResult } | null>(null);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    if (!ready || userId === null) return;
    const controller = new AbortController();
    setFetched({ userId, result: { kind: "loading" } }); // también al reintentar
    fetchForYou(userId, controller.signal).then((next) => {
      if (controller.signal.aborted) return;
      setFetched({ userId, result: next });
      if (next.kind === "failed" && (next.status === 409 || next.status === 503)) recheck();
    });
    return () => controller.abort();
  }, [ready, userId, genresVersion, attempt, recheck]);

  if (!ready || userId === null) return null;
  const result: ForYouResult = fetched !== null && fetched.userId === userId ? fetched.result : { kind: "loading" };
  return { result, retry };
}
