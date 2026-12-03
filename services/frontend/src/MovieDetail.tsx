import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";

import { genreLabel } from "./genres";
import { ChevronIcon } from "./icons";
import { MovieRow } from "./MovieRow";
import { NotFound } from "./NotFound";
import {
  fetchMovie,
  fetchReviews,
  withOwnVote,
  type MovieDetail,
  type MovieResult,
  type Review,
  type ReviewsResult,
  type ReviewsWithOwnVote,
  type ShownReview,
} from "./movie";
import { usePendingVotes } from "./pending";
import { Poster } from "./Poster";
import { fetchSimilar, type SimilarResult } from "./similar";
import { isReady, useRetryOnReconnect, useSystemStatus } from "./status";
import { useUser } from "./user";
import { initials } from "./users";
import { VoteForm } from "./VoteForm";

const ratingFormat = new Intl.NumberFormat("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const countFormat = new Intl.NumberFormat("es-AR");
// timeZone UTC: las fechas vienen en UTC; en hora argentina, una de las 00:30 caería el día anterior.
const dayFormat = new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

export function MovieDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<MovieResult>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    setResult({ kind: "loading" });
    fetchMovie(id, controller.signal).then((next) => {
      if (controller.signal.aborted) return;
      if (next.kind === "loaded" && next.data.id !== id) {
        // Copia duplicada fusionada en otra (A5): la URL pasa a ser la de la ganadora.
        // replace: "atrás" no vuelve a la copia. Cambiar el id repite el pedido, ya con el bueno.
        navigate(`/movies/${next.data.id}`, { replace: true });
        return;
      }
      setResult(next);
    });
    return () => controller.abort();
  }, [id, attempt, navigate]);
  useRetryOnReconnect(result, () => setAttempt((n) => n + 1));

  if (result.kind === "loading") {
    return <p className="muted">Cargando…</p>;
  }
  if (result.kind === "failed") {
    if (result.status === 404) {
      return <NotFound message="No encontramos esta película." />;
    }
    return (
      <div className="banner error" role="alert">
        <strong>No pudimos cargar la película</strong>
        <p>
          {result.reason} · <button className="link" onClick={() => setAttempt((n) => n + 1)}>Reintentar</button>
        </p>
      </div>
    );
  }
  return <Detail movie={result.data} />;
}

/** Vuelve atrás en el historial (conserva búsqueda y página); con el link abierto directo, al catálogo. */
function BackLink() {
  const navigate = useNavigate();
  // "default" es la clave de la primera página que se abrió: no hay un "atrás" dentro de la app.
  const cameFromApp = useLocation().key !== "default";
  return (
    <Link
      to="/"
      className="back"
      onClick={(event) => {
        if (cameFromApp) {
          event.preventDefault();
          navigate(-1);
        }
      }}
    >
      <ChevronIcon direction="left" />
      Volver
    </Link>
  );
}

function formatRuntime(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return hours === 0 ? `${rest} min` : rest === 0 ? `${hours} h` : `${hours} h ${rest} min`;
}

/** "Serie · 2010 · 2 h 28 min · PG-13", con lo que se sepa. También la usa la destacada de la portada. */
export function movieFacts(movie: MovieDetail): string {
  // En las series la duración a veces es un episodio y a veces el total: no se muestra.
  const isSeries = movie.type === "series";
  const runtime = !isSeries && movie.runtime !== null && formatRuntime(movie.runtime);
  return [isSeries && "Serie", movie.year, runtime, movie.rated].filter(Boolean).join(" · ");
}

function Detail({ movie }: { movie: MovieDetail }) {
  const title = movie.title ?? "Sin título";
  const facts = movieFacts(movie);
  const people: [string, string[]][] = [
    ["Dirección", movie.directors],
    ["Elenco", movie.cast],
    ["Países", movie.countries],
    ["Idiomas", movie.languages],
  ];
  return (
    <article className="detail">
      <div className="detail-hero">
        {/* El póster, ampliado y difuminado, de fondo: le da a cada ficha el color de su película.
            Va en una variable de CSS porque la imagen la pinta un ::before (ver styles.css). */}
        {movie.poster && (
          <div
            className="backdrop"
            style={{ "--backdrop": `url("${movie.poster}")` } as CSSProperties}
            aria-hidden="true"
          />
        )}
        <BackLink />
        <div className="detail-main">
          <div className="detail-poster">
            <Poster url={movie.poster} title={title} />
          </div>
          <div>
            <h1 className="detail-title">{title}</h1>
            {facts && <p className="detail-facts">{facts}</p>}
            <div className="detail-rating">
              {movie.imdbRating !== null && (
                <p>
                  <strong className="rating-big">★ {ratingFormat.format(movie.imdbRating)}</strong>
                  <span className="muted">
                    {" "}en IMDb{movie.imdbVotes !== null && ` · ${countFormat.format(movie.imdbVotes)} votos`}
                  </span>
                </p>
              )}
              {movie.genres.length > 0 && (
                <ul className="chips">
                  {movie.genres.map((genre) => (
                    <li key={genre}>{genreLabel(genre)}</li>
                  ))}
                </ul>
              )}
            </div>
            <p className="plot">{movie.plot ?? <span className="muted">Sin sinopsis.</span>}</p>
            <dl className="facts">
              {people
                .filter(([, names]) => names.length > 0)
                .map(([label, names]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{names.join(", ")}</dd>
                  </div>
                ))}
              {movie.awards && (
                <div>
                  <dt>Premios</dt>
                  <dd>{movie.awards}</dd>
                </div>
              )}
            </dl>
          </div>
        </div>
      </div>
      {/* Con el id de la respuesta: si era una copia fusionada, reseñas, votos y similares son los de la ganadora.
          key: al pasar a otra película (desde similares) arranca de cero, con las reseñas plegadas. */}
      <Similar movieId={movie.id} />
      <VoteAndReviews key={movie.id} movieId={movie.id} />
    </article>
  );
}

/**
 * "Tu voto" y las reseñas. Las reseñas se leen una vez para los dos: de ahí sale el voto
 * anterior del usuario, que precarga el formulario. Cambiar de usuario no vuelve a leer.
 */
function VoteAndReviews({ movieId }: { movieId: string }) {
  const { user } = useUser();
  const pendingVotes = usePendingVotes();
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<ReviewsResult>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    setResult({ kind: "loading" });
    fetchReviews(movieId, controller.signal).then((next) => {
      if (!controller.signal.aborted) setResult(next);
    });
    return () => controller.abort();
  }, [movieId, attempt]);
  useRetryOnReconnect(result, () => setAttempt((n) => n + 1));

  const pending = user === null ? null : pendingVotes.get(user.id, movieId);
  const shown = result.kind === "loaded" ? withOwnVote(result.data, user, pending) : null;

  // Si la lectura ya trae el voto enviado, la marca "Enviada" deja de hacer falta.
  const pendingSaved = shown?.pendingSaved ?? false;
  useEffect(() => {
    if (pending !== null && pendingSaved) pendingVotes.clear(pending);
  }, [pending, pendingSaved, pendingVotes]);

  // Lo último que votó: lo enviado si todavía no se leyó, si no, lo guardado.
  const own = shown?.own ?? null;
  const previous = pending ?? (own && { rating: own.rating, comment: own.comment ?? "" });

  // "Votar" en la destacada de la portada lleva a /movies/{id}#votar. El router no baja solo hasta
  // el ancla, y el formulario aparece recién con las reseñas: se baja una vez, cuando llegan.
  const { hash } = useLocation();
  const columns = useRef<HTMLDivElement>(null);
  const scrolled = useRef(false);
  useEffect(() => {
    if (hash !== "#votar" || result.kind === "loading" || scrolled.current) return;
    scrolled.current = true;
    columns.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [hash, result.kind]);

  return (
    <div className="detail-columns" id="votar" ref={columns}>
      <VoteForm movieId={movieId} previous={previous} loading={result.kind === "loading"} />
      <Reviews result={result} shown={shown} onRetry={() => setAttempt((n) => n + 1)} />
    </div>
  );
}

// Las reseñas que se ven de entrada; el resto, con "Ver todas". 16 tarjetas seguidas tapaban la ficha.
const FIRST_REVIEWS = 6;

function Reviews({
  result,
  shown,
  onRetry,
}: {
  result: ReviewsResult;
  shown: ReviewsWithOwnVote | null;
  onRetry: () => void;
}) {
  const [showAll, setShowAll] = useState(false);
  let body;
  if (result.kind === "loading") {
    body = <p className="muted">Cargando reseñas…</p>;
  } else if (result.kind === "failed") {
    body = (
      <p className="muted">
        No pudimos cargar las reseñas ({result.reason}) ·{" "}
        <button className="link" onClick={onRetry}>Reintentar</button>
      </p>
    );
  } else if (shown === null || shown.total === 0) {
    body = <p className="muted">Todavía no hay reseñas.</p>;
  } else {
    const { items, total } = shown;
    body = (
      <>
        <p className="muted">
          {total === 1 ? "1 reseña" : `${countFormat.format(total)} reseñas`}
          {items.length < total && ` · se muestran las ${items.length} más recientes`}
        </p>
        <ul className="reviews">
          {(showAll ? items : items.slice(0, FIRST_REVIEWS)).map((review) => (
            <li key={review.id}>
              <ReviewItem review={review} />
            </li>
          ))}
        </ul>
        {items.length > FIRST_REVIEWS && (
          <button className="more" onClick={() => setShowAll((all) => !all)}>
            {showAll ? "Ver menos reseñas" : `Ver las ${items.length} reseñas`}
          </button>
        )}
      </>
    );
  }
  return (
    <section className="detail-section">
      <h2 className="row-title">Reseñas</h2>
      {body}
    </section>
  );
}

/** Solo en "ready": mientras se limpia o indexa, las recomendaciones quedan en espera (consigna, punto 3). */
function Similar({ movieId }: { movieId: string }) {
  const { result: status, recheck } = useSystemStatus();
  const ready = isReady(status);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<SimilarResult>({ kind: "loading" });

  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    setResult({ kind: "loading" });
    fetchSimilar(movieId, controller.signal).then((next) => {
      if (controller.signal.aborted) return;
      setResult(next);
      // 409: dejó de estar listo después de "ready". 503: el recomendador no responde.
      // En los dos casos el aviso vuelve a consultar el estado.
      if (next.kind === "failed" && (next.status === 409 || next.status === 503)) recheck();
    });
    return () => controller.abort();
  }, [movieId, attempt, ready, recheck]);

  const title = "Películas similares";
  if (!ready || result.kind !== "loaded") {
    let message;
    if (!ready) message = "Disponibles cuando terminen de prepararse las recomendaciones.";
    else if (result.kind === "failed")
      message = (
        <>
          No pudimos cargar las películas similares ({result.reason}) ·{" "}
          <button className="link" onClick={() => setAttempt((n) => n + 1)}>Reintentar</button>
        </>
      );
    else message = "Cargando películas similares…";
    return (
      <section className="detail-section">
        <h2 className="row-title">{title}</h2>
        <p className="muted">{message}</p>
      </section>
    );
  }
  if (result.data.items.length === 0) {
    return null; // nada que mostrar: una sección vacía solo ocupa lugar
  }
  return (
    <div className="detail-section">
      <MovieRow title={title} movies={result.data.items} />
    </div>
  );
}

function formatDate(review: Review): string | null {
  if (review.date === null) return null;
  const date = new Date(review.date);
  // "circa 2023" se guardó como 1/1/2023: mostrar el día inventaría precisión.
  return review.datePrecision === "year" ? String(date.getUTCFullYear()) : dayFormat.format(date);
}

function ReviewItem({ review }: { review: ShownReview }) {
  const date = formatDate(review);
  return (
    <article className={review.own ? "review own" : "review"}>
      <span className="avatar" aria-hidden="true">
        {initials(review.userName)}
      </span>
      <div className="review-body">
        <header>
          <strong>
            {review.userName ?? "Usuario sin nombre"}
            {review.own && <span className="muted"> (vos)</span>}
          </strong>
          {review.rating !== null ? (
            <span className="stars" aria-label={`${review.rating} de 5 estrellas`}>
              {"★".repeat(review.rating)}
              {"☆".repeat(5 - review.rating)}
            </span>
          ) : (
            <span className="muted">Sin puntaje</span>
          )}
          {/* Enviada: aceptada, pero todavía no apareció en una lectura (S4). */}
          {review.sent ? <span className="tag">Enviada</span> : date && <span className="muted">{date}</span>}
        </header>
        {/* Sin comentario (oculto por basura, B7/B8): quedan el nombre, las estrellas y la fecha. */}
        {review.comment && <p>{review.comment}</p>}
      </div>
    </article>
  );
}
