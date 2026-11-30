import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";

import { genreLabel } from "./genres";
import { isReady, useSystemStatus } from "./status";
import { useUser } from "./user";
import { fetchOfferedGenres, MAX_GENRES, type OfferedResult } from "./userGenres";
import { needsOnboarding, useUserGenres } from "./userGenresContext";

/**
 * Los géneros del usuario en un modal sobre la portada (docs/recomendador.md 3.5, R7).
 *
 * - Onboarding: se abre solo en la portada, para un usuario sin votos al que nunca se le
 *   preguntó. No espera al sistema: los géneros se guardan aunque se esté limpiando o
 *   indexando, y la portada los usa cuando llegan las recomendaciones.
 * - Edición: "Cambiar mis géneros", desde el selector de usuario, en cualquier pantalla.
 *
 * Solo se cierra con sus botones: ni Esc ni un clic en el fondo, así el onboarding no se
 * saltea sin querer.
 */
export function GenresDialogHost() {
  const { pathname } = useLocation();
  const { user } = useUser();
  const { current, editorOpen } = useUserGenres();
  if (user === null) return null;
  const onboarding = pathname === "/" && needsOnboarding(current);
  if (!onboarding && !editorOpen) return null;
  const saved = current.kind === "loaded" ? (current.data.genres ?? []) : [];
  // key: con otro usuario, el diálogo arranca de nuevo, sin la selección del anterior.
  return <GenresDialog key={user.id} onboarding={onboarding} name={user.name} initial={saved} />;
}

function GenresDialog({ onboarding, name, initial }: { onboarding: boolean; name: string; initial: string[] }) {
  const { save, closeEditor } = useUserGenres();
  const ready = isReady(useSystemStatus().result);
  const dialog = useRef<HTMLDialogElement>(null);
  const [offered, setOffered] = useState<OfferedResult>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [chosen, setChosen] = useState<string[]>(initial); // en el orden en que se eligen
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // showModal: el resto de la página queda inerte. Si ya está abierto, no (StrictMode).
  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setOffered({ kind: "loading" });
    fetchOfferedGenres(controller.signal).then((result) => {
      if (!controller.signal.aborted) setOffered(result);
    });
    return () => controller.abort();
  }, [attempt]);

  const toggle = (genre: string) =>
    setChosen((previous) =>
      previous.includes(genre) ? previous.filter((g) => g !== genre) : previous.length < MAX_GENRES ? [...previous, genre] : previous,
    );

  const submit = async (genres: string[]) => {
    setSending(true);
    setError(null);
    const result = await save(genres);
    // Si se guardó, el host deja de montar el diálogo: no hay nada más que hacer acá.
    if (result.kind === "failed") {
      setError(`No pudimos guardar tus géneros (${result.reason}). Probá de nuevo.`);
      setSending(false);
    }
  };

  return (
    <dialog
      ref={dialog}
      className="user-dialog genres-dialog"
      aria-labelledby="genres-dialog-title"
      // Sin Esc ni clic afuera: closedby="none" donde el navegador lo entiende, y si no,
      // se cancela el Esc. Chrome igual cierra con un segundo Esc seguido: se vuelve a abrir.
      {...{ closedby: "none" }}
      onCancel={(event) => event.preventDefault()}
      onClose={() => dialog.current?.isConnected && dialog.current.showModal()}
    >
      <div className="user-dialog-body">
        <h2 id="genres-dialog-title">
          {onboarding ? (
            <>
              Hola, <span className="accent">{name}</span>. ¿Qué te gusta ver?
            </>
          ) : (
            "Tus géneros"
          )}
        </h2>
        <p className="muted">
          Elegí de 1 a {MAX_GENRES}. Van primero en tu portada y, hasta que votes, arman tu fila "Para vos".
          {!ready && " Las recomendaciones se están preparando: las vas a ver apenas estén listas."}
        </p>
        <OfferedGenres result={offered} chosen={chosen} disabled={sending} onToggle={toggle} onRetry={() => setAttempt((n) => n + 1)} />
        <p className="muted genres-count" aria-live="polite">
          {chosen.length} de {MAX_GENRES} elegidos
        </p>
        {error && (
          <p className="genres-error" role="alert">
            {error}
          </p>
        )}
        <div className="genres-actions">
          {onboarding ? (
            <button disabled={sending} onClick={() => submit([])}>
              Saltear
            </button>
          ) : (
            <button disabled={sending} onClick={closeEditor}>
              Cancelar
            </button>
          )}
          <button className="primary" disabled={sending || chosen.length === 0} onClick={() => submit(chosen)}>
            {sending ? "Guardando…" : "Guardar"}
          </button>
        </div>
      </div>
    </dialog>
  );
}

function OfferedGenres({
  result,
  chosen,
  disabled,
  onToggle,
  onRetry,
}: {
  result: OfferedResult;
  chosen: string[];
  disabled: boolean;
  onToggle: (genre: string) => void;
  onRetry: () => void;
}) {
  if (result.kind === "loading") {
    return <p className="muted">Cargando géneros…</p>;
  }
  if (result.kind === "failed") {
    return (
      <p className="muted" role="alert">
        No pudimos cargar los géneros ({result.reason}) · <button className="link" onClick={onRetry}>Reintentar</button>
      </p>
    );
  }
  const full = chosen.length >= MAX_GENRES;
  return (
    <ul className="genre-options">
      {result.data.items.map((genre) => {
        const on = chosen.includes(genre);
        return (
          <li key={genre}>
            <button aria-pressed={on} disabled={disabled || (full && !on)} onClick={() => onToggle(genre)}>
              {genreLabel(genre)}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
