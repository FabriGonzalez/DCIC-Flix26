import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";

import { Card } from "./Card";
import { FeaturedHero } from "./FeaturedHero";
import { useForYou } from "./forYou";
import { ForYouRow } from "./ForYouRow";
import { GenreRows } from "./GenreRows";
import { GENRES, genreLabel } from "./genres";
import { fetchMovies, type CatalogResult } from "./movies";
import { useRankings } from "./rankings";
import { useRetryOnReconnect } from "./status";

const countFormat = new Intl.NumberFormat("es-AR");

function parsePage(value: string | null): number {
  const page = Number(value);
  return Number.isInteger(page) && page >= 1 ? page : 1;
}

export function Catalog() {
  // La búsqueda, el género y la página viven en la URL (/?q=…&genre=Drama&page=3): al volver
  // de una ficha con "atrás", el catálogo queda donde estaba, y el link se puede compartir.
  // El cuadro de búsqueda está en la barra superior (SearchBox).
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const genre = params.get("genre") ?? "";
  const page = parsePage(params.get("page"));

  const [attempt, setAttempt] = useState(0); // "Reintentar" lo incrementa para repetir el pedido
  const [result, setResult] = useState<CatalogResult>({ kind: "loading" });

  useEffect(() => {
    // Si cambian la búsqueda o la página antes de que vuelva el pedido, se cancela: si no,
    // una respuesta vieja que llega tarde podría pisar a la nueva.
    const controller = new AbortController();
    setResult({ kind: "loading" });
    fetchMovies(query, genre, page, controller.signal).then((next) => {
      if (!controller.signal.aborted) setResult(next);
    });
    return () => controller.abort();
  }, [query, genre, page, attempt]);
  useRetryOnReconnect(result, () => setAttempt((n) => n + 1));

  const setFilters = (nextGenre: string, nextPage: number) => {
    const next = new URLSearchParams();
    if (query) next.set("q", query);
    if (nextGenre) next.set("genre", nextGenre);
    if (nextPage > 1) next.set("page", String(nextPage));
    setParams(next);
  };
  const goToPage = (next: number) => {
    setFilters(genre, next);
    window.scrollTo({ top: 0 }); // los botones están al pie: la página nueva se lee desde arriba
  };

  const label = genre ? genreLabel(genre) : "";
  const searched = query.trim();
  const title = searched
    ? `Resultados para "${searched}"${genre ? ` en ${label}` : ""}`
    : genre ? label : "Todo el catálogo";
  const empty = searched
    ? `No hay películas que coincidan con "${searched}"${genre ? ` en ${label}` : ""}.`
    : genre ? `No hay películas de ${label}.` : "El catálogo está vacío.";

  return (
    <section className="catalog">
      {/* Las filas solo en el catálogo "de entrada": al buscar o cambiar de página, estorban. */}
      {!query && !genre && page === 1 && <Home />}
      <div className="catalog-heading">
        <h2 className="section-title">{title}</h2>
        <label className="genre-filter">
          Género
          <select value={genre} onChange={(event) => setFilters(event.target.value, 1)}>
            <option value="">Todos</option>
            {GENRES.map((g) => (
              <option key={g} value={g}>
                {genreLabel(g)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <Results result={result} empty={empty} onRetry={() => setAttempt((n) => n + 1)} onPage={goToPage} />
    </section>
  );
}

/**
 * La destacada y las filas. Componente aparte para que los pedidos se hagan solo en la portada
 * "de entrada", y una sola vez para las dos: la destacada sale de "Para vos" o de los rankings.
 */
function Home() {
  const forYou = useForYou();
  const rankings = useRankings();
  return (
    <>
      <FeaturedHero forYou={forYou} rankings={rankings} />
      <ForYouRow forYou={forYou} />
      <GenreRows rankings={rankings} />
    </>
  );
}

function Results({
  result,
  empty,
  onRetry,
  onPage,
}: {
  result: CatalogResult;
  empty: string;
  onRetry: () => void;
  onPage: (page: number) => void;
}) {
  if (result.kind === "loading") {
    return <p className="muted">Cargando…</p>;
  }
  if (result.kind === "failed") {
    return (
      <div className="banner error" role="alert">
        <strong>No pudimos cargar el catálogo</strong>
        <p>
          {result.reason} · <button className="link" onClick={onRetry}>Reintentar</button>
        </p>
      </div>
    );
  }
  const { items, page, pageSize, total } = result.data;
  if (total === 0) {
    return <p className="muted">{empty}</p>;
  }
  const pages = Math.ceil(total / pageSize);
  return (
    <>
      <p className="muted">{countFormat.format(total)} películas</p>
      <ul className="grid">
        {items.map((movie) => (
          <li key={movie.id}>
            <Card movie={movie} />
          </li>
        ))}
      </ul>
      {pages > 1 && (
        <nav className="pager" aria-label="Páginas">
          <button disabled={page <= 1} onClick={() => onPage(page - 1)}>
            Anterior
          </button>
          <span>
            Página {page} de {pages}
          </span>
          <button disabled={page >= pages} onClick={() => onPage(page + 1)}>
            Siguiente
          </button>
        </nav>
      )}
    </>
  );
}
