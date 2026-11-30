import { Link } from "react-router";

import type { MovieCard } from "./movies";
import { Poster } from "./Poster";

const ratingFormat = new Intl.NumberFormat("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/**
 * Tarjeta de una película: en el catálogo, en las filas por género y en las similares.
 * `note`: una línea más abajo, como el "Porque votaste…" de la fila "Para vos".
 */
export function Card({ movie, note }: { movie: MovieCard; note?: string | null }) {
  const title = movie.title ?? "Sin título";
  // Lo que no se sabe (null) no se muestra; si no queda nada, no hay línea.
  const details = [movie.year, movie.imdbRating !== null && `★ ${ratingFormat.format(movie.imdbRating)}`]
    .filter(Boolean)
    .join(" · ");
  return (
    <Link className="movie" to={`/movies/${movie.id}`}>
      <Poster url={movie.poster} title={title} />
      <h3>{title}</h3>
      {details && <p className="muted">{details}</p>}
      {note && <p className="note">{note}</p>}
    </Link>
  );
}
