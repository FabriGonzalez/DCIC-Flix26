import { Link, Route, Routes } from "react-router";

import { AuditPage } from "./AuditPage";
import { Catalog } from "./Catalog";
import { ChatHost } from "./ChatPanel";
import { GenresDialogHost } from "./GenresDialog";
import { MovieDetailPage } from "./MovieDetail";
import { NotFound } from "./NotFound";
import { PendingVotesProvider } from "./pending";
import { SearchBox } from "./SearchBox";
import { StatusProvider, useSystemStatus, type SystemState } from "./status";
import { UserProvider } from "./user";
import { UserGenresProvider } from "./userGenresContext";
import { UserPicker } from "./UserPicker";

export function App() {
  return (
    // Arriba de todo: el estado y el usuario los leen el aviso, el encabezado y cada pantalla.
    <StatusProvider>
      <UserProvider>
        <UserGenresProvider>
          <PendingVotesProvider>
            <Layout />
          </PendingVotesProvider>
        </UserGenresProvider>
      </UserProvider>
    </StatusProvider>
  );
}

function Layout() {
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <Link className="brand" to="/" aria-label="DCIC-Flix, ir al inicio">
            DCIC<span>Flix</span>
          </Link>
          <SearchBox />
          <div className="topbar-user">
            <UserPicker />
          </div>
        </div>
      </header>
      <main className="page">
        {/* Fuera de Routes: el aviso se ve en todas las pantallas y no se reinicia al navegar. */}
        <StatusBanner />
        <Routes>
          <Route path="/" element={<Catalog />} />
          <Route path="/movies/:id" element={<MovieDetailPage />} />
          {/* Oculta (consigna): sin enlace en la barra, se entra por URL. */}
          <Route path="/audit" element={<AuditPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      {/* Fuera de Routes: el onboarding se abre sobre la portada; la edición, en cualquier pantalla. */}
      <GenresDialogHost />
      {/* Fuera de Routes: la conversación sigue al navegar (docs/chat.md, C5). */}
      <ChatHost />
    </>
  );
}

const BANNERS: Record<Exclude<SystemState, "ready">, { title: string; detail: string }> = {
  cleaning: {
    title: "Estamos limpiando los datos",
    detail: "Podés recorrer el catálogo. Las recomendaciones y los votos se habilitan al terminar.",
  },
  indexing: {
    title: "Preparando las recomendaciones",
    detail: "Los datos ya están limpios. Las recomendaciones y los votos se habilitan en unos minutos.",
  },
};

function StatusBanner() {
  const status = useSystemStatus().result;
  if (status.kind === "loading") {
    return null;
  }
  if (status.kind === "unknown") {
    return (
      <div className="banner error" role="status">
        <strong>No pudimos consultar el estado del sistema</strong>
        <p>Reintentando… ({status.reason})</p>
      </div>
    );
  }
  if (status.state === "ready") {
    return null;
  }
  const { title, detail } = BANNERS[status.state];
  return (
    <div className="banner" role="status">
      <strong>{title}</strong>
      <p>{detail}</p>
    </div>
  );
}
