// Filas por género según GET /api/rankings (README, "Recomendaciones").

import { useCallback, useEffect, useState } from "react";

import { getJson, type Fetched } from "./api";
import type { MovieCard } from "./movies";
import { isReady, useSystemStatus } from "./status";
import { useUser } from "./user";
import { useUserGenres } from "./userGenresContext";

export interface GenreRow {
  genre: string;
  items: MovieCard[];
}

export type RankingsResult = { kind: "loading" } | Fetched<{ rows: GenreRow[] }>;

/**
 * Con userId, los géneros que eligió en el onboarding vienen primero.
 * 409 = el sistema no está listo; 503 = el recomendador no responde. En los dos, hay que volver a consultar el estado.
 */
export function fetchRankings(userId: string | null, signal: AbortSignal): Promise<RankingsResult> {
  const query = userId === null ? "" : `?${new URLSearchParams({ user_id: userId })}`;
  return getJson<{ rows: GenreRow[] }>(`/api/rankings${query}`, signal);
}

export interface RankingsState {
  result: RankingsResult;
  retry: () => void;
}

/**
 * Lo mejor de cada género. Lo leen las filas por género y la destacada (Catalog): un solo pedido
 * para las dos. null: el sistema no está en "ready" y no hay rankings (consigna, punto 3).
 */
export function useRankings(): RankingsState | null {
  const { result: status, recheck } = useSystemStatus();
  const ready = isReady(status);
  // Con usuario, sus géneros del onboarding van primero: al cambiar de usuario se vuelven a pedir.
  const userId = useUser().user?.id ?? null;
  const genresVersion = useUserGenres().version; // y al guardar sus géneros
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<RankingsResult>({ kind: "loading" });
  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    // Sin volver a "loading": al cambiar de usuario son las mismas filas en otro orden, y
    // ocultarlas mientras llega la respuesta haría saltar la página.
    fetchRankings(userId, controller.signal).then((next) => {
      if (controller.signal.aborted) return;
      setResult(next);
      if (next.kind === "failed" && (next.status === 409 || next.status === 503)) recheck();
    });
    return () => controller.abort();
  }, [ready, userId, genresVersion, attempt, recheck]);

  return ready ? { result, retry } : null;
}
