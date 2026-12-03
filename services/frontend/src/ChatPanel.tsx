import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link } from "react-router";

import {
  ask,
  fetchChatStatus,
  loadConversation,
  MAX_QUESTION_LENGTH,
  saveConversation,
  type AvailabilityResult,
  type ChatMessage,
} from "./chat";
import { ChatIcon } from "./icons";
import type { MovieCard } from "./movies";
import { Poster } from "./Poster";
import { isReady, useSystemStatus } from "./status";
import { useUser } from "./user";

/**
 * El asistente en un panel flotante (docs/chat.md, C5): un botón abajo a la derecha lo abre en
 * cualquier pantalla, y la conversación sigue al navegar entre la portada y las fichas.
 *
 * El panel queda montado aunque esté cerrado (solo se oculta): si se cierra mientras espera
 * una respuesta, el pedido sigue y la respuesta está al volver a abrirlo. Con otro usuario
 * (key) arranca de nuevo, con su propia conversación.
 */
export function ChatHost() {
  const { user } = useUser();
  const [open, setOpen] = useState(false);
  return (
    <>
      {!open && (
        <button className="chat-launcher primary" onClick={() => setOpen(true)}>
          <ChatIcon /> Preguntale al asistente
        </button>
      )}
      <ChatPanel key={user?.id ?? "sin-usuario"} open={open} onClose={() => setOpen(false)} />
    </>
  );
}

const SUGGESTIONS = ["¿Qué me recomendás para esta noche?", "Una película sobre un robo que sale mal", "Las mejores de Kubrick"];

// Mientras el chat no responde, se vuelve a preguntar cada tanto: puede volver solo.
const RECHECK_MS = 10_000;

type Problem = { text: string; retry: boolean };

function ChatPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { user } = useUser();
  const userId = user?.id ?? null;
  const system = useSystemStatus();
  const ready = isReady(system.result);
  const [messages, setMessages] = useState<ChatMessage[]>(() => loadConversation(userId));
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [availability, setAvailability] = useState<AvailabilityResult>({ kind: "loading" });
  const [round, setRound] = useState(0); // recheck: vuelve a consultar /chat/status
  const input = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);

  // Se consulta al abrir, cuando cambia el estado del sistema y al pedir un recheck.
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    fetchChatStatus(controller.signal).then((result) => {
      if (!controller.signal.aborted) setAvailability(result);
    });
    return () => controller.abort();
  }, [open, ready, round]);

  const down = availability.kind === "loaded" && availability.data.reason === "unavailable";
  useEffect(() => {
    if (!open || !down) return;
    const timer = setTimeout(() => setRound((n) => n + 1), RECHECK_MS);
    return () => clearTimeout(timer);
  }, [open, down, availability]);

  useEffect(() => saveConversation(userId, messages), [userId, messages]);

  useEffect(() => {
    if (open) end.current?.scrollIntoView({ block: "end" });
  }, [open, messages, sending, problem]);

  const available = availability.kind === "loaded" && availability.data.available;

  // También cuando pasa a disponible: al abrir, el input está deshabilitado hasta saberlo, y
  // un elemento deshabilitado no toma el foco.
  useEffect(() => {
    if (open && available) input.current?.focus();
  }, [open, available]);

  const send = async (history: ChatMessage[]) => {
    setSending(true);
    setProblem(null);
    const result = await ask(history, userId);
    setSending(false);
    switch (result.kind) {
      case "answered":
        setMessages([...history, result.message]);
        break;
      case "not-ready":
        system.recheck();
        setRound((n) => n + 1);
        break;
      case "unavailable":
        setProblem({ text: result.detail ?? "El asistente no responde ahora.", retry: true });
        setRound((n) => n + 1);
        break;
      case "rejected":
        setProblem({ text: result.detail ?? "No pudimos procesar la pregunta.", retry: false });
        break;
      case "unknown":
        setProblem({ text: `No llegó la respuesta (${result.reason}).`, retry: true });
        break;
    }
  };

  const submit = (text: string) => {
    const question = text.trim();
    if (!question || sending || !available) return;
    // Una pregunta que quedó sin respuesta (error) se reemplaza por la nueva.
    const answered = messages.at(-1)?.rol === "usuario" ? messages.slice(0, -1) : messages;
    const history: ChatMessage[] = [...answered, { rol: "usuario", texto: question, peliculas: [] }];
    setMessages(history);
    setDraft("");
    void send(history);
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    submit(draft);
  };

  // Enter envía; Shift+Enter, nueva línea.
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit(draft);
    }
  };

  const restart = () => {
    setMessages([]);
    setProblem(null);
    input.current?.focus();
  };

  // En pantallas chicas el panel tapa todo: al ir a una ficha, se cierra.
  const onMovie = () => {
    if (window.matchMedia("(max-width: 40rem)").matches) onClose();
  };

  return (
    <aside
      className="chat-panel"
      hidden={!open}
      aria-label="Asistente de DCIC-Flix"
      onKeyDown={(event) => event.key === "Escape" && onClose()}
    >
      <header className="chat-head">
        <div>
          <h2>Asistente</h2>
          <p className="muted">
            {user ? `Respondiendo para ${user.name}` : "Sin usuario: elegí uno arriba para recomendaciones a tu gusto"}
          </p>
        </div>
        <div className="chat-head-actions">
          <button onClick={restart} disabled={messages.length === 0 || sending}>
            Nueva
          </button>
          <button className="chat-close" onClick={onClose} aria-label="Cerrar el asistente">
            ×
          </button>
        </div>
      </header>

      <div className="chat-log" aria-live="polite">
        {messages.length === 0 && (
          <div className="chat-welcome">
            <p>Preguntame por películas del catálogo: por título, director, de qué tratan o qué opinan los usuarios.</p>
            <ul className="chat-suggestions">
              {SUGGESTIONS.map((suggestion) => (
                <li key={suggestion}>
                  <button onClick={() => submit(suggestion)} disabled={!available || sending}>
                    {suggestion}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {messages.map((message, index) => (
          <div key={index} className={`chat-msg ${message.rol}`}>
            <p>{message.texto}</p>
            {message.peliculas.length > 0 && <MiniCards movies={message.peliculas} onClick={onMovie} />}
          </div>
        ))}
        {sending && (
          <p className="chat-thinking" role="status">
            Pensando…
          </p>
        )}
        {problem && (
          <div className="chat-notice error" role="alert">
            <p>{problem.text}</p>
            {problem.retry && (
              <button className="link" onClick={() => send(messages)} disabled={sending || !available}>
                Reintentar
              </button>
            )}
          </div>
        )}
        <div ref={end} />
      </div>

      <Availability result={availability} onRetry={() => setRound((n) => n + 1)} />

      <form className="chat-compose" onSubmit={onSubmit}>
        <label className="visually-hidden" htmlFor="chat-input">
          Tu pregunta
        </label>
        <textarea
          id="chat-input"
          ref={input}
          rows={2}
          value={draft}
          maxLength={MAX_QUESTION_LENGTH}
          placeholder={available ? "Escribí tu pregunta…" : ""}
          disabled={!available}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" className="primary" disabled={!available || sending || !draft.trim()}>
          Enviar
        </button>
      </form>
    </aside>
  );
}

const REASONS: Record<string, string> = {
  cleaning: "El asistente se habilita cuando terminen de limpiarse los datos y de prepararse las recomendaciones.",
  indexing: "El asistente se habilita cuando terminen de prepararse las recomendaciones.",
  "no-llm": "El asistente no está disponible: falta configurar la API key del LLM (LLM_API_KEY).",
  unavailable: "El asistente no responde ahora. Volvemos a probar en unos segundos.",
};

/** Por qué no se puede escribir, si no se puede. */
function Availability({ result, onRetry }: { result: AvailabilityResult; onRetry: () => void }) {
  if (result.kind === "loading") {
    return <p className="chat-notice muted">Conectando con el asistente…</p>;
  }
  if (result.kind === "failed") {
    return (
      <div className="chat-notice error" role="alert">
        <p>No pudimos consultar el asistente ({result.reason}).</p>
        <button className="link" onClick={onRetry}>
          Reintentar
        </button>
      </div>
    );
  }
  if (result.data.available) return null;
  return (
    <p className="chat-notice" role="status">
      {REASONS[result.data.reason ?? ""] ?? "El asistente no está disponible."}
    </p>
  );
}

const ratingFormat = new Intl.NumberFormat("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** Las películas que nombró una respuesta, chicas, con link a la ficha. */
function MiniCards({ movies, onClick }: { movies: MovieCard[]; onClick: () => void }) {
  return (
    <ul className="chat-movies">
      {movies.map((movie) => {
        const title = movie.title ?? "Sin título";
        const details = [movie.year, movie.imdbRating !== null && `★ ${ratingFormat.format(movie.imdbRating)}`]
          .filter(Boolean)
          .join(" · ");
        return (
          <li key={movie.id}>
            <Link to={`/movies/${movie.id}`} onClick={onClick}>
              <Poster url={movie.poster} title={title} />
              <span className="chat-movie-title">{title}</span>
              {details && <span className="muted">{details}</span>}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
