import { useEffect, useState } from "react";

import { fetchForYou, type ForYouItem, type ForYouResult } from "./forYou";
import type { MovieCard } from "./movies";
import { MovieRow } from "./MovieRow";
import { isReady, useSystemStatus } from "./status";
import { useUser } from "./user";
import { useUserGenres } from "./userGenresContext";

/**
 * La fila "Para vos", arriba de las filas por género (docs/recomendador.md 3.5). Solo con un
 * usuario elegido y el sistema en "ready". Sin votos ni géneros no hay fila: las de abajo
 * ya muestran lo mejor de cada género.
 */
export function ForYouRow() {
  const { user } = useUser();
  const { result: status, recheck } = useSystemStatus();
  const ready = isReady(status);
  const userId = user?.id ?? null;
  const genresVersion = useUserGenres().version; // al guardar géneros, la fila cambia
  const [attempt, setAttempt] = useState(0);
  // Cada resultado con el usuario que lo pidió. Al cambiar de usuario, el primer render pasa
  // antes que el efecto: sin esto mostraría la fila del anterior con el nombre del nuevo.
  const [fetched, setFetched] = useState<{ userId: string; result: ForYouResult } | null>(null);
  const result: ForYouResult = fetched !== null && fetched.userId === userId ? fetched.result : { kind: "loading" };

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

  if (!ready || user === null || result.kind === "loading") {
    return null; // sin "Cargando…", como las filas por género
  }
  if (result.kind === "failed") {
    return (
      <p className="muted">
        No pudimos cargar tus recomendaciones ({result.reason}) ·{" "}
        <button className="link" onClick={() => setAttempt((n) => n + 1)}>Reintentar</button>
      </p>
    );
  }
  const { source, items } = result.data;
  if (source === "none" || items.length === 0) {
    return null;
  }

  const name = <span className="accent">{user.name}</span>;
  const notes = new Map(items.map((item) => [item.id, becauseNote(item)]));
  return (
    <div className="for-you">
      <MovieRow
        title={source === "content" ? <>Recomendadas para {name}</> : <>Para {name}: lo mejor de tus géneros</>}
        movies={items}
        noteOf={(movie: MovieCard) => notes.get(movie.id) ?? null}
      />
    </div>
  );
}

function becauseNote(item: ForYouItem): string | null {
  return item.because?.title ? `Porque votaste ${item.because.title}` : null;
}
