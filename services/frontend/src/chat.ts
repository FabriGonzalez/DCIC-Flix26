// El chat según POST /api/chat y GET /api/chat/status (docs/chat.md).
//
// La conversación vive en el navegador (C3): se manda entera en cada pregunta y se guarda en
// sessionStorage, así sobrevive a recargar la página pero no a cerrar la pestaña. Es de un
// usuario: si se elige otro, empieza de nuevo (las respuestas hablaban de los votos del anterior).

import { getJson, type Fetched } from "./api";
import type { MovieCard } from "./movies";

export const MAX_QUESTION_LENGTH = 1000; // el mismo tope que el chat (schema.py)

export interface ChatMessage {
  rol: "usuario" | "asistente";
  texto: string;
  peliculas: MovieCard[]; // las tarjetas de una respuesta; vacío en las preguntas
}

/** reason: el estado del sistema ("cleaning", "indexing"), "unavailable" o "no-llm". */
export interface ChatAvailability {
  available: boolean;
  reason: string | null;
}

export type AvailabilityResult = { kind: "loading" } | Fetched<ChatAvailability>;

export function fetchChatStatus(signal: AbortSignal): Promise<AvailabilityResult> {
  return getJson<ChatAvailability>("/api/chat/status", signal);
}

export type ChatResult =
  | { kind: "answered"; message: ChatMessage }
  | { kind: "not-ready" } // 409
  | { kind: "unavailable"; detail: string | null } // 503: sin key, sin LLM, sin Mongo, chat caído
  | { kind: "rejected"; detail: string | null } // 404 (usuario), 422
  | { kind: "unknown"; reason: string }; // sin respuesta

// El chat corta cada mensaje a los 45 s y nginx a los 60: esperar más no sirve.
const TIMEOUT_MS = 65_000;

export async function ask(history: ChatMessage[], userId: string | null): Promise<ChatResult> {
  // El chat recibe solo los ids de las tarjetas: con eso le recuerda al LLM qué mostró.
  const mensajes = history.map(({ rol, texto, peliculas }) => ({ rol, texto, peliculas: peliculas.map((m) => m.id) }));
  let response: Response;
  try {
    response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(userId === null ? { mensajes } : { mensajes, user_id: userId }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (error) {
    const reason = error instanceof DOMException && error.name === "TimeoutError" ? "sin respuesta" : "error de red";
    return { kind: "unknown", reason };
  }
  if (response.ok) {
    const body = (await response.json()) as { texto: string; peliculas: MovieCard[] };
    return { kind: "answered", message: { rol: "asistente", texto: body.texto, peliculas: body.peliculas } };
  }
  if (response.status === 409) return { kind: "not-ready" };
  const detail = await readDetail(response);
  if (response.status === 503) return { kind: "unavailable", detail };
  return { kind: "rejected", detail };
}

/** El `detail` si es texto; el 422 del chat lo trae como lista (FastAPI). */
async function readDetail(response: Response): Promise<string | null> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    return typeof body.detail === "string" ? body.detail : null;
  } catch {
    return null;
  }
}

// --- Historial en sessionStorage ------------------------------------------------------------

const STORAGE_KEY = "dcicflix.chat";

interface Stored {
  userId: string | null;
  messages: ChatMessage[];
}

function isMessage(value: unknown): value is ChatMessage {
  const m = value as ChatMessage | null;
  return (m?.rol === "usuario" || m?.rol === "asistente") && typeof m.texto === "string" && Array.isArray(m.peliculas);
}

/** La conversación guardada de ese usuario, o vacía si es de otro o no se puede leer. */
export function loadConversation(userId: string | null): ChatMessage[] {
  try {
    const stored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "null") as Stored | null;
    if (stored === null || stored.userId !== userId || !Array.isArray(stored.messages)) return [];
    return stored.messages.every(isMessage) ? stored.messages : [];
  } catch {
    return [];
  }
}

export function saveConversation(userId: string | null, messages: ChatMessage[]): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ userId, messages } satisfies Stored));
  } catch {
    // Sin sessionStorage (algunos modos privados), la conversación dura hasta recargar.
  }
}
