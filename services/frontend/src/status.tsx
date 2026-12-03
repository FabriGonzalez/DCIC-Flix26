// Estado del sistema según GET /api/status (README, "Estado del sistema").
//
// Lo consulta un solo lugar, StatusProvider, y lo lee cualquier componente con
// useSystemStatus(). Si cada uno consultara por su cuenta, habría el doble de pedidos y
// el aviso y el formulario de voto podrían mostrar estados distintos.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import type { Fetched } from "./api";

export type SystemState = "cleaning" | "indexing" | "ready";

export type StatusResult =
  | { kind: "loading" }
  | { kind: "known"; state: SystemState }
  // 503 (el backend no pudo leer la marca), backend caído o sin red: no sabemos el estado.
  | { kind: "unknown"; reason: string };

export interface SystemStatus {
  result: StatusResult;
  /**
   * Vuelve a consultar hasta que el estado sea "ready". Lo llama quien recibe un 409:
   * con "ready" ya no se consulta, y el sistema pudo dejar de estar listo después.
   */
  recheck: () => void;
  /** Cuántas veces el backend volvió a responder después de no responder. Ver useRetryOnReconnect. */
  reconnects: number;
}

const POLL_MS = 3000;
const TIMEOUT_MS = 4000;

async function fetchStatus(): Promise<StatusResult> {
  try {
    const response = await fetch("/api/status", { signal: AbortSignal.timeout(TIMEOUT_MS) });
    if (!response.ok) {
      return { kind: "unknown", reason: `HTTP ${response.status}` };
    }
    const body = (await response.json()) as { state: SystemState };
    return { kind: "known", state: body.state };
  } catch (error) {
    const reason = error instanceof DOMException && error.name === "TimeoutError" ? "sin respuesta" : "error de red";
    return { kind: "unknown", reason };
  }
}

function sameResult(a: StatusResult, b: StatusResult): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

const StatusContext = createContext<SystemStatus | null>(null);

/** Consulta el estado cada POLL_MS hasta que es "ready"; después deja de consultar hasta un recheck(). */
export function StatusProvider({ children }: { children: ReactNode }) {
  const [result, setResult] = useState<StatusResult>({ kind: "loading" });
  const [round, setRound] = useState(0); // recheck() lo incrementa y la consulta vuelve a empezar
  const [reconnects, setReconnects] = useState(0);
  const lastKind = useRef<StatusResult["kind"]>("loading"); // sobrevive a un recheck(): una ronda nueva no es una reconexión

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // setTimeout encadenado y no setInterval: la próxima consulta se programa recién
    // cuando vuelve la anterior, así un backend lento no acumula pedidos.
    const poll = async () => {
      const next = await fetchStatus();
      if (!active) return;
      // Mismo estado, mismo objeto: así los que leen el contexto no se vuelven a dibujar cada 3 s.
      setResult((previous) => (sameResult(previous, next) ? previous : next));
      if (lastKind.current === "unknown" && next.kind === "known") setReconnects((n) => n + 1);
      lastKind.current = next.kind;
      if (next.kind !== "known" || next.state !== "ready") {
        timer = setTimeout(poll, POLL_MS);
      }
    };
    poll();
    // Un recheck() mientras se consulta corta la ronda anterior: nunca hay dos a la vez.
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [round]);

  const recheck = useCallback(() => setRound((n) => n + 1), []);
  const value = useMemo(() => ({ result, recheck, reconnects }), [result, recheck, reconnects]);
  return <StatusContext value={value}>{children}</StatusContext>;
}

export function useSystemStatus(): SystemStatus {
  const status = useContext(StatusContext);
  if (status === null) {
    throw new Error("useSystemStatus fuera de StatusProvider");
  }
  return status;
}

export function isReady(result: StatusResult): boolean {
  return result.kind === "known" && result.state === "ready";
}

/**
 * Repite un pedido que falló porque el backend no respondía (502, 503, 504, sin red), cuando
 * vuelve a responder. Pasa en el primer arranque: la página abre antes que el backend.
 * Si el estado ya era "ready", el aviso no consulta más: se le pide que vuelva a consultar,
 * y así se entera de cuándo vuelve.
 */
export function useRetryOnReconnect(result: { kind: "loading" } | Fetched<unknown>, retry: () => void): void {
  const { reconnects, recheck } = useSystemStatus();
  const unreachable = result.kind === "failed" && (result.status === undefined || result.status >= 502);
  // La última versión de retry sin ponerla en las dependencias: suele ser una función nueva en cada render.
  const latest = useRef({ unreachable, retry });
  useEffect(() => {
    latest.current = { unreachable, retry };
  });

  useEffect(() => {
    if (unreachable) recheck();
  }, [unreachable, recheck]);

  useEffect(() => {
    if (reconnects > 0 && latest.current.unreachable) latest.current.retry();
  }, [reconnects]);
}
