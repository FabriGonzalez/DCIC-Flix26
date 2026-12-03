import { useEffect, useState, type CSSProperties } from "react";
import { Link } from "react-router";

import type { ForYouState } from "./forYou";
import { becauseNote } from "./ForYouRow";
import { genreLabel } from "./genres";
import { fetchMovie, type MovieResult } from "./movie";
import { movieFacts } from "./MovieDetail";
import type { MovieCard } from "./movies";
import { Poster } from "./Poster";
import type { RankingsState } from "./rankings";

const ratingFormat = new Intl.NumberFormat("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

interface Featured {
  movie: MovieCard;
  label: string; // la línea de arriba del título: por qué está destacada
}

/**
 * La primera de "Para vos"; sin ella, la #1 del primer género. null: no hay qué destacar, o
 * "Para vos" todavía no llegó (si se mostrara el ranking mientras tanto, la destacada cambiaría
 * sola al llegar).
 */
function pickFeatured(forYou: ForYouState | null, rankings: RankingsState | null): Featured | null {
  if (forYou !== null) {
    if (forYou.result.kind === "loading") return null;
    if (forYou.result.kind === "loaded" && forYou.result.data.source !== "none") {
      const first = forYou.result.data.items[0];
      if (first) {
        const because = becauseNote(first);
        return { movie: first, label: because ? `Destacada para vos · ${because.toLowerCase()}` : "Destacada para vos" };
      }
    }
  }
  if (rankings === null || rankings.result.kind !== "loaded") return null;
  const row = rankings.result.data.rows[0];
  const first = row?.items[0];
  return first ? { movie: first, label: `La #1 en ${genreLabel(row.genre)}` } : null;
}

/**
 * La película destacada, arriba de la portada. Solo en "ready": sale de las recomendaciones, que
 * mientras se limpia o se indexa están en pausa (consigna, punto 3).
 */
export function FeaturedHero({ forYou, rankings }: { forYou: ForYouState | null; rankings: RankingsState | null }) {
  const featured = pickFeatured(forYou, rankings);
  const id = featured?.movie.id ?? null;

  // La tarjeta no trae sinopsis ni duración: se piden aparte. Mientras tanto, la destacada se
  // muestra con lo que ya hay; si falla, queda así.
  const [detail, setDetail] = useState<{ id: string; result: MovieResult } | null>(null);
  useEffect(() => {
    if (id === null) return;
    const controller = new AbortController();
    fetchMovie(id, controller.signal).then((result) => {
      if (!controller.signal.aborted) setDetail({ id, result });
    });
    return () => controller.abort();
  }, [id]);

  if (featured === null) return null;
  const { movie, label } = featured;
  const title = movie.title ?? "Sin título";
  const loaded = detail !== null && detail.id === movie.id && detail.result.kind === "loaded" ? detail.result.data : null;
  const facts = [loaded && movieFacts(loaded), movie.imdbRating !== null && `★ ${ratingFormat.format(movie.imdbRating)} en IMDb`]
    .filter(Boolean)
    .join(" · ");
  const to = `/movies/${movie.id}`;

  return (
    <section className="hero" aria-label="Película destacada">
      {/* Igual que en la ficha: el póster difuminado de fondo (ver .backdrop en styles.css). */}
      {movie.poster && (
        <div className="backdrop" style={{ "--backdrop": `url("${movie.poster}")` } as CSSProperties} aria-hidden="true" />
      )}
      <div className="hero-main">
        <div className="hero-text">
          <p className="eyebrow">{label}</p>
          <h1 className="hero-title">{title}</h1>
          {facts && <p className="hero-facts">{facts}</p>}
          {loaded?.plot && <p className="hero-plot">{loaded.plot}</p>}
          <div className="hero-actions">
            <Link className="button primary" to={to}>
              Ver ficha
            </Link>
            <Link className="button" to={`${to}#votar`}>
              Votar
            </Link>
          </div>
        </div>
        {/* Decorativo: el título y los botones ya llevan a la ficha. */}
        <div className="hero-poster" aria-hidden="true">
          <Poster url={movie.poster} title={title} />
        </div>
      </div>
    </section>
  );
}
