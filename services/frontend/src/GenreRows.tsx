import { useState } from "react";

import { genreLabel } from "./genres";
import { MovieRow } from "./MovieRow";
import type { RankingsState } from "./rankings";

// Las primeras filas entran en una o dos pantallas; con las 22 juntas, el catálogo de abajo
// quedaba a varios miles de píxeles de scroll.
const FIRST_ROWS = 6;

/**
 * Lo mejor de cada género, arriba del catálogo. El pedido lo hace Catalog (useRankings), que
 * también alimenta la destacada. null: mientras se limpia o se indexa no hay rankings, y el
 * catálogo de abajo alcanza (consigna, punto 3).
 */
export function GenreRows({ rankings }: { rankings: RankingsState | null }) {
  const [showAll, setShowAll] = useState(false);

  if (rankings === null || rankings.result.kind === "loading") {
    return null; // sin "Cargando…": el catálogo de abajo ya se está mostrando
  }
  const { result, retry } = rankings;
  if (result.kind === "failed") {
    return (
      <p className="muted">
        No pudimos cargar lo mejor por género ({result.reason}) ·{" "}
        <button className="link" onClick={retry}>Reintentar</button>
      </p>
    );
  }
  const { rows } = result.data;
  const shown = showAll ? rows : rows.slice(0, FIRST_ROWS);
  return (
    <div className="genre-rows">
      {shown.map((row) => (
        <MovieRow
          key={row.genre}
          title={
            <>
              Lo mejor en <span className="accent">{genreLabel(row.genre)}</span>
            </>
          }
          movies={row.items}
        />
      ))}
      {rows.length > FIRST_ROWS && (
        <button className="more" onClick={() => setShowAll((all) => !all)}>
          {showAll ? "Ver menos géneros" : `Ver ${rows.length - FIRST_ROWS} géneros más`}
        </button>
      )}
    </div>
  );
}
