import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";

import {
  fetchRecords,
  fetchSummary,
  type AuditCollection,
  type AuditRecord,
  type AuditSummary,
  type Change,
  type RecordsFilter,
  type RecordsResult,
  type SummaryResult,
} from "./audit";
import { COLLECTION_NAMES, DELETED_REASONS, HIGHLIGHTS, ruleText } from "./auditRules";

const countFormat = new Intl.NumberFormat("es-AR");
const dateTimeFormat = new Intl.DateTimeFormat("es-AR", { dateStyle: "medium", timeStyle: "short" });

function parseFilter(params: URLSearchParams): RecordsFilter {
  const collection = params.get("collection");
  const page = Number(params.get("page"));
  return {
    collection: collection === "movies" || collection === "reviews" ? collection : null,
    rule: params.get("rule") || null,
    page: Number.isInteger(page) && page >= 1 ? page : 1,
  };
}

/**
 * Ruta oculta /audit (consigna): se entra por URL directa, sin enlace en la barra.
 * Arriba el tablero con los números; abajo, los registros con antes y después.
 */
export function AuditPage() {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<SummaryResult>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    setResult({ kind: "loading" });
    fetchSummary(controller.signal).then((next) => {
      if (!controller.signal.aborted) setResult(next);
    });
    return () => controller.abort();
  }, [attempt]);

  let body;
  if (result.kind === "loading") {
    body = <p className="muted">Cargando la auditoría…</p>;
  } else if (result.kind === "failed") {
    body =
      result.status === 409 ? (
        <div className="banner" role="status">
          <strong>La limpieza todavía está en curso</strong>
          <p>
            La auditoría aparece cuando termina. ·{" "}
            <button className="link" onClick={() => setAttempt((n) => n + 1)}>Volver a consultar</button>
          </p>
        </div>
      ) : (
        <div className="banner error" role="alert">
          <strong>No pudimos cargar la auditoría</strong>
          <p>
            {result.reason} · <button className="link" onClick={() => setAttempt((n) => n + 1)}>Reintentar</button>
          </p>
        </div>
      );
  } else {
    body = (
      <>
        <Dashboard summary={result.data} />
        <Records summary={result.data} />
      </>
    );
  }
  return (
    <article className="audit">
      <h1 className="audit-title">Auditoría de la limpieza</h1>
      {body}
    </article>
  );
}

// --- Tablero ---------------------------------------------------------------------------

function sumChanges(summary: AuditSummary, collection: AuditCollection, rules: string[]): number {
  return summary.rules
    .filter((r) => r.collection === collection && rules.includes(r.rule))
    .reduce((total, r) => total + r.changes, 0);
}

function formatDuration(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return minutes === 0 ? `${rest} s` : `${minutes} min ${rest} s`;
}

function Dashboard({ summary }: { summary: AuditSummary }) {
  const [, setParams] = useSearchParams();
  const { cleaning, totals } = summary;
  const showRule = (collection: AuditCollection, rule?: string) => {
    setParams(rule ? { collection, rule, page: "1" } : { collection, page: "1" });
    document.getElementById("audit-records")?.scrollIntoView({ behavior: "smooth" });
  };
  return (
    <>
      {cleaning.finishedAt && (
        <p className="muted">
          Terminó el {dateTimeFormat.format(new Date(cleaning.finishedAt))}
          {cleaning.seconds !== null && ` · tardó ${formatDuration(cleaning.seconds)}`}
        </p>
      )}

      <section className="detail-section">
        <ul className="audit-totals">
          {(["movies", "reviews"] as const).map((collection) => {
            const t = totals[collection];
            const deleted = Object.values(t.deleted).reduce((a, b) => a + b, 0);
            return (
              <li key={collection}>
                <h2 className="row-title">{COLLECTION_NAMES[collection]}</h2>
                <dl>
                  <div><dt>Revisadas</dt><dd>{countFormat.format(t.reviewed)}</dd></div>
                  <div><dt>Con cambios</dt><dd>{countFormat.format(t.modified)}</dd></div>
                  <div><dt>Descartadas</dt><dd>{countFormat.format(deleted)}</dd></div>
                </dl>
                {deleted > 0 && (
                  <p className="muted">
                    {Object.entries(t.deleted)
                      .map(([reason, n]) => `${countFormat.format(n)} por ${DELETED_REASONS[reason] ?? reason}`)
                      .join(" · ")}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      </section>

      <section className="detail-section">
        <h2 className="row-title">Anomalías saneadas</h2>
        <ul className="audit-highlights">
          {HIGHLIGHTS.map((h) => (
            <li key={h.label}>
              {/* Si suma varias reglas, muestra la colección entera: el filtro es de una regla. */}
              <button onClick={() => showRule(h.collection, h.rules.length === 1 ? h.rules[0] : undefined)}>
                <strong>{countFormat.format(sumChanges(summary, h.collection, h.rules))}</strong>
                <span>{h.label}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section className="detail-section">
        <h2 className="row-title">Todas las reglas</h2>
        <div className="audit-table-wrap">
          <table className="audit-table">
            <thead>
              <tr>
                <th>Regla</th>
                <th>Qué hace</th>
                <th>Campos</th>
                <th className="num">Cambios</th>
                <th className="num">Documentos</th>
              </tr>
            </thead>
            <tbody>
              {summary.rules.map((r) => {
                const text = ruleText(r.collection, r.rule);
                return (
                  <tr key={`${r.collection}:${r.rule}`}>
                    <td>
                      <button className="link" onClick={() => showRule(r.collection, r.rule)}>{text.name}</button>
                      <span className="muted"> · {COLLECTION_NAMES[r.collection]} · {r.rule}</span>
                    </td>
                    <td className="muted">{text.description}</td>
                    <td>
                      {/* Con varios campos, cuántos cambios tuvo cada uno. */}
                      <ul className="audit-fields">
                        {r.fields.map((f) => (
                          <li key={f.field}>
                            <code>{f.field}</code>
                            {r.fields.length > 1 && <span className="muted"> {countFormat.format(f.changes)}</span>}
                          </li>
                        ))}
                      </ul>
                    </td>
                    <td className="num">{countFormat.format(r.changes)}</td>
                    <td className="num">{countFormat.format(r.documents)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

// --- Registros ---------------------------------------------------------------------------

function Records({ summary }: { summary: AuditSummary }) {
  const [params, setParams] = useSearchParams();
  const filter = parseFilter(params);
  const { collection, rule, page } = filter;
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<RecordsResult>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    setResult({ kind: "loading" });
    fetchRecords({ collection, rule, page }, controller.signal).then((next) => {
      if (!controller.signal.aborted) setResult(next);
    });
    return () => controller.abort();
  }, [collection, rule, page, attempt]);

  const update = (next: Partial<RecordsFilter>) => {
    const merged = { ...filter, page: 1, ...next };
    const search: Record<string, string> = { page: String(merged.page) };
    if (merged.collection) search.collection = merged.collection;
    if (merged.rule) search.rule = merged.rule;
    setParams(search);
  };

  const ruleOptions = summary.rules.filter((r) => !collection || r.collection === collection);

  let body;
  if (result.kind === "loading") {
    body = <p className="muted">Cargando registros…</p>;
  } else if (result.kind === "failed") {
    body = (
      <p className="muted">
        No pudimos cargar los registros ({result.reason}) ·{" "}
        <button className="link" onClick={() => setAttempt((n) => n + 1)}>Reintentar</button>
      </p>
    );
  } else {
    const { items, total, pageSize } = result.data;
    const pages = Math.ceil(total / pageSize);
    body = (
      <>
        <p className="muted">
          {total === 1 ? "1 registro" : `${countFormat.format(total)} registros`}
          {pages > 1 && ` · página ${page} de ${countFormat.format(pages)}`}
        </p>
        <ul className="audit-records">
          {items.map((record) => (
            <li key={record.id}>
              <RecordItem record={record} />
            </li>
          ))}
        </ul>
        {pages > 1 && (
          <nav className="pager" aria-label="Páginas">
            <button disabled={page <= 1} onClick={() => update({ page: page - 1 })}>Anterior</button>
            <span>Página {page} de {countFormat.format(pages)}</span>
            <button disabled={page >= pages} onClick={() => update({ page: page + 1 })}>Siguiente</button>
          </nav>
        )}
      </>
    );
  }

  return (
    <section className="detail-section" id="audit-records">
      <h2 className="row-title">Registros</h2>
      <div className="audit-filters">
        <label>
          <span>Colección</span>
          <select
            value={collection ?? ""}
            onChange={(e) => update({ collection: (e.target.value || null) as AuditCollection | null, rule: null })}
          >
            <option value="">Todas</option>
            <option value="movies">Películas</option>
            <option value="reviews">Reseñas</option>
          </select>
        </label>
        <label>
          <span>Regla</span>
          <select value={rule ?? ""} onChange={(e) => update({ rule: e.target.value || null })}>
            <option value="">Todas</option>
            {ruleOptions.map((r) => (
              <option key={`${r.collection}:${r.rule}`} value={r.rule}>
                {r.rule} · {ruleText(r.collection, r.rule).name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {body}
    </section>
  );
}

function RecordItem({ record }: { record: AuditRecord }) {
  const rules = [...new Set(record.changes.map((c) => c.rule))];
  const reason = record.deletedReason && (DELETED_REASONS[record.deletedReason] ?? record.deletedReason);
  return (
    <details className="audit-record">
      <summary>
        <span className="audit-record-title">
          {record.collection === "movies" ? (
            <>
              {record.title ?? "Sin título"}
              {record.year !== null && <span className="muted"> ({record.year})</span>}
            </>
          ) : (
            <>
              Reseña de {record.userName ?? record.userId ?? "usuario sin nombre"}
              <span className="muted"> sobre {record.movieTitle ?? "una película inexistente"}</span>
            </>
          )}
        </span>
        <span className="audit-record-meta">
          {record.deleted && <span className="tag">Descartada{reason && `: ${reason}`}</span>}
          {rules.map((rule) => (
            <span key={rule} className="chip">{ruleText(record.collection, rule).name}</span>
          ))}
        </span>
      </summary>
      <div className="audit-record-body">
        <p className="muted audit-record-ids">
          {record.collection === "movies" ? "Película" : "Reseña"} <code>{record.id}</code>
          {record.collection === "movies" && record.mergedInto && (
            <>
              {" "}· fusionada en <Link to={`/movies/${record.mergedInto}`}>{record.mergedInto}</Link>
            </>
          )}
          {record.collection === "movies" && !record.deleted && (
            <> · <Link to={`/movies/${record.id}`}>ver ficha</Link></>
          )}
          {record.collection === "reviews" && record.movieId && (
            <> · <Link to={`/movies/${record.movieId}`}>ver película</Link></>
          )}
        </p>
        {record.collection === "reviews" && record.comment !== null && (
          <blockquote className="audit-comment">{record.comment}</blockquote>
        )}
        <div className="audit-table-wrap">
          <table className="audit-table">
            <thead>
              <tr>
                <th>Campo</th>
                <th>Regla</th>
                <th>Antes</th>
                <th>Después</th>
              </tr>
            </thead>
            <tbody>
              {record.changes.map((change, index) => (
                <ChangeRow key={index} change={change} collection={record.collection} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </details>
  );
}

/** El valor tal cual: los textos entre comillas, para que se vean los espacios ("  Other "). */
function formatValue(value: unknown): string {
  if (value === undefined) return "null";
  return typeof value === "number" ? String(value) : JSON.stringify(value);
}

function ChangeRow({ change, collection }: { change: Change; collection: AuditCollection }) {
  return (
    <>
      <tr className={change.note ? "with-note" : undefined}>
        <td><code>{change.field}</code></td>
        <td title={ruleText(collection, change.rule).description}>
          {change.rule} <span className="muted">· {ruleText(collection, change.rule).name}</span>
        </td>
        <td><code className="before">{formatValue(change.before)}</code></td>
        <td><code className="after">{formatValue(change.after)}</code></td>
      </tr>
      {change.note && (
        <tr className="audit-note">
          <td colSpan={4}>
            <span className="muted">Justificación: </span>
            {change.note}
          </td>
        </tr>
      )}
    </>
  );
}
