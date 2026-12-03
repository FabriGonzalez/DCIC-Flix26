import type { ForYouItem, ForYouState } from "./forYou";
import type { MovieCard } from "./movies";
import { MovieRow } from "./MovieRow";
import { useUser } from "./user";

/**
 * La fila "Para vos", arriba de las filas por género (docs/recomendador.md 3.5). El pedido lo
 * hace Catalog (useForYou), que también alimenta la destacada. Sin votos ni géneros no hay
 * fila: las de abajo ya muestran lo mejor de cada género.
 */
export function ForYouRow({ forYou }: { forYou: ForYouState | null }) {
  const { user } = useUser();
  if (forYou === null || user === null || forYou.result.kind === "loading") {
    return null; // sin "Cargando…", como las filas por género
  }
  const { result, retry } = forYou;
  if (result.kind === "failed") {
    return (
      <p className="muted">
        No pudimos cargar tus recomendaciones ({result.reason}) ·{" "}
        <button className="link" onClick={retry}>Reintentar</button>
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

export function becauseNote(item: ForYouItem): string | null {
  return item.because?.title ? `Porque votaste ${item.because.title}` : null;
}
