// Los géneros del usuario elegido, para toda la app (docs/recomendador.md 3.5): los lee el
// onboarding para saber si aparece, y las filas de la portada para volver a pedirse cuando
// cambian (`version`).

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { useUser } from "./user";
import { fetchUserGenres, saveUserGenres, type SaveResult, type UserGenresResult } from "./userGenres";

const RETRY_MS = 5000; // un 503 al arrancar: el backend todavía carga los usuarios

export interface ChosenGenres {
  current: UserGenresResult; // los del usuario elegido; "loading" si no hay usuario
  version: number; // sube cada vez que se guardan
  editorOpen: boolean; // abierto a mano ("Cambiar mis géneros"), no por el onboarding
  openEditor: () => void;
  closeEditor: () => void;
  save: (genres: string[]) => Promise<SaveResult>; // al guardar, cierra el editor
  /** Un voto aceptado (202): ya no hace falta el onboarding, aunque el GET fue de antes. */
  markVoted: (userId: string) => void;
}

const GenresContext = createContext<ChosenGenres | null>(null);

export function UserGenresProvider({ children }: { children: ReactNode }) {
  const userId = useUser().user?.id ?? null;
  // Con el usuario que lo pidió, como ForYouRow: al cambiar de usuario no se usan los del anterior.
  const [fetched, setFetched] = useState<{ userId: string; result: UserGenresResult } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [version, setVersion] = useState(0);
  const [editorOpen, setEditorOpen] = useState(false);

  useEffect(() => {
    setEditorOpen(false); // el editor era del usuario anterior
  }, [userId]);

  useEffect(() => {
    if (userId === null) return;
    const controller = new AbortController();
    let retry: ReturnType<typeof setTimeout> | undefined;
    fetchUserGenres(userId, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      setFetched({ userId, result });
      if (result.kind === "failed") retry = setTimeout(() => setAttempt((n) => n + 1), RETRY_MS);
    });
    return () => {
      controller.abort();
      clearTimeout(retry);
    };
  }, [userId, attempt]);

  const current: UserGenresResult = fetched !== null && fetched.userId === userId ? fetched.result : { kind: "loading" };

  const save = useCallback(
    async (genres: string[]): Promise<SaveResult> => {
      if (userId === null) return { kind: "failed", reason: "no hay usuario elegido" };
      const result = await saveUserGenres(userId, genres);
      if (result.kind === "saved") {
        setFetched((previous) => {
          const hasVotes = previous?.userId === userId && previous.result.kind === "loaded" && previous.result.data.hasVotes;
          return { userId, result: { kind: "loaded", data: { genres: result.genres, hasVotes } } };
        });
        setVersion((n) => n + 1);
        setEditorOpen(false);
      }
      return result;
    },
    [userId],
  );
  // Un usuario nuevo puede elegirse en una ficha y votar ahí: el GET se hizo antes del voto,
  // y al ir a la portada aparecería el onboarding. El voto todavía puede no estar guardado
  // (lo guarda el ingest-consumer), así que no se vuelve a leer: se anota acá, como "Enviada".
  const markVoted = useCallback((votedBy: string) => {
    setFetched((previous) =>
      previous?.userId === votedBy && previous.result.kind === "loaded"
        ? { userId: votedBy, result: { kind: "loaded", data: { ...previous.result.data, hasVotes: true } } }
        : previous,
    );
  }, []);
  const openEditor = useCallback(() => setEditorOpen(true), []);
  const closeEditor = useCallback(() => setEditorOpen(false), []);

  const value = useMemo(
    () => ({ current, version, editorOpen, openEditor, closeEditor, save, markVoted }),
    [current, version, editorOpen, openEditor, closeEditor, save, markVoted],
  );
  return <GenresContext value={value}>{children}</GenresContext>;
}

export function useUserGenres(): ChosenGenres {
  const chosen = useContext(GenresContext);
  if (chosen === null) {
    throw new Error("useUserGenres fuera de UserGenresProvider");
  }
  return chosen;
}

/** El onboarding: sin votos y sin que se le haya preguntado nunca. */
export function needsOnboarding(current: UserGenresResult): boolean {
  return current.kind === "loaded" && current.data.genres === null && !current.data.hasVotes;
}
