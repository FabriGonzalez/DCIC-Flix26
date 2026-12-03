import { Link } from "react-router";

import { genreLabel } from "./genres";
import type { MovieCard } from "./movies";
import { Poster } from "./Poster";

const ratingFormat = new Intl.NumberFormat("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/**
 * Tarjeta de una película: en el catálogo, en las filas por género y en las similares.
 * `note`: una línea más abajo, como el "Porque votaste…" de la fila "Para vos".
 */
export function Card({ movie, note }: { movie: MovieCard; note?: string | null }) {
  const title = movie.title ?? "Sin título";
  const genres = movie.genres.slice(0, 3).map(genreLabel).join(" · ");
  return (
    <Link className="movie" to={`/movies/${movie.id}`}>
      <div className="movie-poster">
        <Poster url={movie.poster} title={title} />
        {movie.imdbRating !== null && (
          <span className="rating-badge">
            ★ {ratingFormat.format(movie.imdbRating)}
            <span className="visually-hidden"> en IMDb</span>
          </span>
        )}
        {/* Los géneros aparecen sobre el póster al pasar el mouse (en pantallas táctiles no se ven). */}
        {genres && <span className="movie-genres">{genres}</span>}
      </div>
      <h3>{title}</h3>
      {movie.year !== null && <p className="muted">{movie.year}</p>}
      {note && <p className="note">{note}</p>}
    </Link>
  );
}
