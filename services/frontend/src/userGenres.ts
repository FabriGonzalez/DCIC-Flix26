// Los géneros del onboarding según GET /api/genres y GET/PUT /api/users/{id}/genres
// (docs/recomendador.md 3.5). No dependen del recomendador: funcionan aunque el sistema
// esté limpiando o indexando.

import { getJson, type Fetched } from "./api";

export const MAX_GENRES = 3;

export interface UserGenres {
  genres: string[] | null; // null: nunca se le preguntó · []: salteó
  hasVotes: boolean;
}

export type UserGenresResult = { kind: "loading" } | Fetched<UserGenres>;
export type OfferedResult = { kind: "loading" } | Fetched<{ items: string[] }>;
export type SaveResult = { kind: "saved"; genres: string[] } | { kind: "failed"; reason: string };

export function fetchUserGenres(userId: string, signal: AbortSignal): Promise<UserGenresResult> {
  return getJson<UserGenres>(`/api/users/${encodeURIComponent(userId)}/genres`, signal);
}

/** Los 22 que se ofrecen, de más a menos películas. */
export function fetchOfferedGenres(signal: AbortSignal): Promise<OfferedResult> {
  return getJson<{ items: string[] }>("/api/genres", signal);
}

const TIMEOUT_MS = 8000;

/** genres: de 1 a 3, o [] para saltear. */
export async function saveUserGenres(userId: string, genres: string[]): Promise<SaveResult> {
  let response: Response;
  try {
    response = await fetch(`/api/users/${encodeURIComponent(userId)}/genres`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ genres }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (error) {
    const reason = error instanceof DOMException && error.name === "TimeoutError" ? "sin respuesta" : "error de red";
    return { kind: "failed", reason };
  }
  if (!response.ok) {
    return { kind: "failed", reason: response.status === 503 ? "el servidor no está disponible" : `HTTP ${response.status}` };
  }
  return { kind: "saved", genres: ((await response.json()) as { genres: string[] }).genres };
}
