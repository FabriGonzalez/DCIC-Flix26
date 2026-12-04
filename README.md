# DCIC-Flix26

Plataforma web de catálogo cinematográfico con microservicios, agente de limpieza de datos y motor de recomendaciones, orquestada con Docker Compose.

Proyecto final de Tópicos Avanzados de Desarrollo Web (DCIC, UNS), edición 2026.

## Ejecución

```bash
docker compose up --build
```

No requiere pasos manuales: la carga del dataset, la declaración de colas, la limpieza y el entrenamiento inicial se coordinan entre los contenedores.

La aplicación queda en **http://localhost:8080** (el puerto se cambia con `FRONTEND_PORT` en `.env`). Por ahora muestra el catálogo con búsqueda por título y filtro por género (`/api/movies`), la ficha de cada película con sus reseñas (`/api/movies/{id}` y `/api/movies/{id}/reviews`) y, cuando las recomendaciones están listas, lo mejor de cada género arriba del catálogo (`/api/rankings`) y las películas similares de cada una (`/api/movies/{id}/similar`). Arriba a la derecha se elige el usuario (`/api/users`), y desde la ficha se vota con reseña (`POST /api/movies/{id}/reviews`). Con un usuario elegido, la portada suma la fila "Para vos" (`/api/users/{id}/recommendations`) y pone sus géneros primero; a los usuarios nuevos, sin votos, les pregunta qué géneros les gustan (`/api/users/{id}/genres`). Abajo a la derecha, el asistente responde preguntas sobre el catálogo con un LLM (`/api/chat`). Arriba, un aviso mientras se limpian los datos o se preparan las recomendaciones (`/api/status`); en ese rato el catálogo se puede recorrer, pero todavía no se puede votar ni usar el asistente.

- **`.env` con la API key del LLM:** se entrega aparte. Se pega en la raíz del repositorio, junto a `docker-compose.yml`, y con eso `docker compose up --build` levanta la aplicación completa. Sin `.env` también levanta, con los valores de desarrollo, pero sin las funciones que usan el LLM: el asistente avisa que no está disponible y la limpieza deja sin rating las reseñas que lo necesitaban. Para cambiar otros valores, ver [.env.example](.env.example).
- **`topology-init` en `Exited (0)` es lo esperado:** declara las colas de RabbitMQ y termina.
- `backend`, `recommender` y `chat` exponen `GET /health` en el puerto 8000, sin publicar en el host. Los workers sin HTTP (`ingest-consumer`, `cleaning-agent`) dejan su estado en un archivo de latido: `docker compose exec ingest-consumer cat /tmp/health.json`. Si un servicio está *unhealthy*, el motivo aparece en `docker inspect --format '{{json .State.Health.Log}}' <contenedor>`.
- **El primer arranque tarda unos 10 minutos** hasta que está todo disponible: unos 6 de build (medido en un clon limpio) y unos 3 desde que se levantan los contenedores hasta `ready`, de los que la limpieza ocupa unos 30 s. El catálogo se puede recorrer desde el primer minuto, cuando termina la carga del dataset. Al LLM de la limpieza le quedan 5 reseñas (regla B16): si Gemini está saturado, prueba el modelo siguiente o espera y reintenta, y tarda más. Los arranques siguientes reusan los volúmenes: no vuelven a cargar el dataset ni a limpiar. Para recargar desde cero: `docker compose down -v`.

### Modo desarrollo del frontend

```bash
docker compose --profile dev up --build
```

Además de lo anterior, levanta `frontend-dev`: Vite en **http://localhost:5173** (`FRONTEND_DEV_PORT`), con el código de `services/frontend` montado y recarga en caliente al guardar. `/api` llega al `backend` igual que en producción.

- Vite no chequea tipos: los errores de TypeScript aparecen recién en el build de producción (`docker compose up --build frontend`).
- Si cambia `package.json`, los `node_modules` viejos siguen en un volumen: `docker compose --profile dev up --build -V frontend-dev`.
- Para bajarlo: `docker compose --profile dev down`. Un `down` sin el perfil no toca `frontend-dev`.

### Verificación de la arquitectura

```bash
python -m venv .venv                        # Python 3.12
.venv/Scripts/activate                      # en Linux o macOS: source .venv/bin/activate
pip install -r tests/requirements.txt
pytest -m static                            # no necesita nada levantado
docker compose up -d --wait && pytest       # todo menos slow, con el sistema levantado
pytest -m slow                              # persistencia y reconexión: baja y levanta el sistema (~7 min)
pytest services/recommender                 # tests unitarios del recommender, aparte (ver abajo)
pytest services/backend                     # tests unitarios del backend, aparte
pytest services/chat                        # tests unitarios del chat, aparte
```

Los tests del `recommender`, del `backend` y del `chat` corren cada uno en una invocación aparte, con su propio `pytest.ini`: todos tienen un paquete `app`, igual que el `cleaning-agent`, y en un mismo proceso de pytest solo se puede importar uno.

La arquitectura esperada (redes, puertos, servicios y qué nombres resuelve y alcanza cada uno) está como datos en [tests/architecture/spec.py](tests/architecture/spec.py), y la topología de RabbitMQ en [topology.py](libs/common/dcicflix_common/topology.py).

## Servicios

| Servicio | Responsabilidad |
| :--- | :--- |
| `frontend` | Interfaz web. Solo se comunica con `backend`. |
| `backend` | Gateway/API: lecturas del catálogo, publicación de interacciones, estado del sistema, auditoría y proxy hacia `recommender` y `chat`. |
| `mongodb` | Base de datos (imagen oficial). Carga el dataset inicial desde `dataset/`. |
| `rabbitmq` | Message broker (imagen oficial). |
| `topology-init` | Declara exchanges y colas de RabbitMQ al arrancar y termina. |
| `ingest-consumer` | Worker sin API HTTP: consume votos y reseñas de la cola y los persiste en MongoDB. |
| `cleaning-agent` | Diagnostica y sanea el dataset, registra la auditoría y emite la señal de datos limpios. |
| `recommender` | Entrena o indexa al recibir la señal y sirve recomendaciones desde estructuras en memoria. |
| `chat` | Asistente: responde preguntas sobre el catálogo con un LLM, que consulta la base con herramientas de búsqueda. |

Tecnologías: los servicios propios del lado servidor están en Python 3.12 (FastAPI para `backend`, `recommender` y `chat`) y comparten un helper en [libs/common](libs/common). El `frontend` usa React + TypeScript (Vite), servido por nginx.

El `backend` concentra varias responsabilidades de lectura a propósito: actúa como único punto de entrada para el `frontend`, lo que simplifica el aislamiento de redes.

## Arquitectura de redes

```
        navegador
            │  (único puerto publicado)
      ┌─────▼─────┐
      │ frontend  │   sirve la UI y reenvía /api al backend
      └─────┬─────┘
            │                         public-net
      ┌─────▼─────┐
      │  backend  │
      └─────┬─────┘
 ───────────┼──────────────────────────────────────────────────────────────────── internal-net (sin salida a internet)
            │
   ┌────────┼──────────┬──────────────┬───────────────┬────────────────┐
   │        │          │              │               │                │
┌──▼────┐ ┌─▼──────┐ ┌─▼───────────┐ ┌▼────────────┐ ┌▼─────────────┐ ┌▼─────┐
│mongodb│ │rabbitmq│ │ recommender │ │ingest-      │ │cleaning-agent│ │ chat │
│       │ │        │ │             │ │consumer     │ │              │ │      │
└───────┘ └────────┘ └─────────────┘ └─────────────┘ └───────┬──────┘ └──┬───┘
                                                             │           │
                                                             └─────┬─────┘  egress-net
                                                                   ▼
                                                         API del LLM (Gemini)
```

| Red | Servicios | Propósito |
| :--- | :--- | :--- |
| `public-net` | `frontend`, `backend` | Única vía del `frontend` hacia el sistema. |
| `internal-net` (`internal: true`) | `backend`, `mongodb`, `rabbitmq`, `recommender`, `ingest-consumer`, `cleaning-agent`, `chat` | Datos y mensajería, sin salida a internet. |
| `egress-net` | `cleaning-agent`, `chat` | Salida hacia la API del LLM. |

Justificación:

- **El `frontend` no comparte ninguna red con `mongodb`**, por lo que no puede conectarse ni resolver su nombre de host. Tampoco alcanza a `rabbitmq`, a `recommender` ni a `chat`.
- **`internal-net` no tiene salida a internet.** `mongodb` y `rabbitmq` quedan inaccesibles desde afuera y sin capacidad de iniciar conexiones externas.
- **`egress-net` existe porque el LLM se consume por API externa.** El `cleaning-agent` y el `chat` necesitan salida a internet, y `internal-net` no la tiene. No están en `public-net` para que el `frontend` no los alcance: al `chat` le llega a través del `backend`.
- **Solo se publica el puerto del `frontend`.** Este reenvía `/api` al `backend`, que no queda expuesto al host.

## Comunicación entre servicios

| Origen | Destino | Mecanismo | Contenido |
| :--- | :--- | :--- | :--- |
| `frontend` | `backend` | HTTP | Catálogo, estado, votos, recomendaciones, auditoría |
| `backend` | `mongodb` | Lectura; escribe solo `users` | Catálogo, reseñas, auditoría, marca de limpieza, usuarios |
| `backend` | `rabbitmq` | Publica | Votos y reseñas |
| `backend` | `recommender` | HTTP | Recomendaciones y `/health` |
| `backend` | `chat` | HTTP | Mensajes del asistente y `/health` |
| `chat` | `mongodb` | Lectura | Películas, reseñas y usuarios para las herramientas |
| `chat` | `recommender` | HTTP | Búsqueda por trama (`/search`) y similares |
| `chat`, `cleaning-agent` | API del LLM | HTTPS (`egress-net`) | Gemini: el asistente y el rating de las reseñas |
| `ingest-consumer` | `rabbitmq`, `mongodb` | Consume, escribe | Persistencia de interacciones |
| `cleaning-agent` | `mongodb` | Lectura y escritura | Limpieza, auditoría, marca de limpieza |
| `cleaning-agent` | `rabbitmq` | Publica | Evento `data.cleaned` |
| `recommender` | `rabbitmq`, `mongodb` | Consume, lectura | Señal de limpieza, datos para entrenar |

Criterio para elegir el mecanismo:

- **RabbitMQ** para trabajo o avisos que no se pueden perder: guardar un voto, anunciar que los datos están limpios.
- **HTTP** para consultas que necesitan respuesta inmediata: catálogo, recomendaciones (objetivo < 100 ms), estado, salud y el asistente (alguien espera la respuesta en pantalla).

### Mensajería

| Nombre | Tipo | Publica | Consume | Uso |
| :--- | :--- | :--- | :--- | :--- |
| `interactions` | Cola durable | `backend` | `ingest-consumer` | Votos con reseña. Mensajes persistentes y confirmación manual. |
| `data.cleaned` | Evento | `cleaning-agent` | `recommender` | Dispara el entrenamiento o indexación inicial. |

Los mensajes de `interactions` que no se pueden guardar se derivan por dead-letter a la cola `interactions.errors`. `data.cleaned` es un exchange fanout: cada suscriptor tiene su propia cola (hoy, `recommender.data-cleaned`).

`topology-init` declara toda la topología, definida en un único archivo ([topology.py](libs/common/dcicflix_common/topology.py)), y los servicios la verifican al arrancar y cada 10 s, sin declararla. Así hay un solo responsable y no hay configuración manual del broker. Si falta una cola o un exchange, el servicio termina y Docker lo reinicia hasta que la topología vuelva: `docker compose up -d` corre otra vez `topology-init`.

### Estado del sistema

El estado que ve el `frontend` se arma a partir de dos fuentes con distinta naturaleza:

| Fuente | Dónde vive | Valores | Naturaleza |
| :--- | :--- | :--- | :--- |
| Marca de limpieza | MongoDB, colección `cleaning`, documento `_id: "state"`, campo `status` (persiste en el volumen) | `pending` (o sin documento), `running`, `done` | Duradera: sobrevive a reinicios. |
| Salud del recomendador | `GET /health` de `recommender` | listo o no | Del proceso: se recalcula en cada arranque. |

El `backend` las combina en `GET /status`:

| Estado | Condición | Efecto en el `frontend` |
| :--- | :--- | :--- |
| `cleaning` | Marca de limpieza distinta de `done` | Catálogo navegable con aviso; recomendaciones y votos deshabilitados. |
| `indexing` | Marca `done`, recomendador no listo | Igual que `cleaning`, con el mensaje correspondiente. |
| `ready` | Marca `done`, recomendador listo | Todas las funciones habilitadas. |

Los eventos disparan trabajo entre servicios; `GET /status` responde siempre a partir del estado real. Por eso un reinicio del `backend` o del `recommender` no deja el sistema en un estado inconsistente.

El `frontend` consulta `GET /status` cada pocos segundos mientras el estado no sea `ready`, y luego deja de consultar.

Respuesta de `GET /status` (en el `frontend`, `/api/status`):

- `200 {"state": "cleaning" | "indexing" | "ready"}`.
- `503 {"detail": "..."}` si no puede leer la marca (Mongo no responde). No responde `cleaning`: sería informar un estado que no conoce.

Que el recomendador esté listo sale del campo `ready` de su `/health`, no del código HTTP: mientras embebe o indexa responde 200 (está sano, pero no listo). El `backend` lo anota en el chequeo que ya hace cada 10 s para su propio `/health`, así el costo de `/status` no depende de cuántos navegadores consulten. El paso a `ready` puede verse hasta 10 s tarde.

Un 503 del `recommender` (perdió Mongo o RabbitMQ) cuenta como no listo, aunque conserve el índice en memoria. Como los dos chequean cada 10 s por separado, después de una caída breve el estado puede quedar en `indexing` entre 10 y 20 s más. Es a propósito: se prefiere informar que no está listo de más y no de menos.

Si el `recommender` se cae después de `ready`, el estado vuelve a `indexing`, pero el `frontend` ya no consulta. El `backend` igual rechaza votos y recomendaciones; cuando una de esas acciones falla por el estado (409), el `frontend` vuelve a consultar `/status` hasta recuperar `ready`. El estado se consulta en un solo lugar (`StatusProvider`) y lo leen el aviso, el formulario de voto, las películas similares y las filas de la portada.

### Catálogo

La consigna pide que el catálogo se pueda recorrer en todo momento, también mientras se limpia. En ese rato `movies` tiene los datos crudos (años y géneros como texto, duplicados, sin `deleted`) y el `cleaning-agent` los va reemplazando.

**Criterio: el `backend` valida, no corrige.** Cada campo se devuelve solo si cumple lo que garantiza el contrato limpio ([ANOMALIAS.md](analysis/ANOMALIAS.md), sección 7); si no, sale `null` y el `frontend` no lo muestra. Corregir es trabajo del `cleaning-agent`: repetir sus reglas en el `backend` sería mantenerlas en dos lugares para cubrir los segundos que dura la limpieza. Mientras tanto pueden verse duplicados o datos faltantes; al terminar, el catálogo muestra los datos limpios sin hacer nada.

- Se filtra con `deleted != true` y no con `deleted: false`: los documentos crudos todavía no tienen el campo.
- Se ordena de más a menos votada en IMDb. Los votos que no son número (en el crudo, `"1,208"`) cuentan como desconocidos y van al final: si no, Mongo los ordenaría primero. El `_id` desempata, para que ninguna película se repita o falte entre páginas.
- La búsqueda reemplaza los caracteres no ASCII de la consulta por `è`, como hizo la fuente con los títulos (A13): "Amélie" encuentra "Amèlie".
- El filtro por género busca el nombre exacto del dataset (`Sci-Fi`) solo dentro de listas: durante la limpieza, los géneros todavía en texto no se reconocen (la tarjeta tampoco los muestra), así que aparecen solo las películas ya limpias y el resultado se completa al terminar.
- Las carátulas que no cargan (≈12 %) se reemplazan en el `frontend` por una genérica con el título.

`GET /movies` (en el `frontend`, `/api/movies`):

- Parámetros: `q` (texto del título, hasta 100 caracteres; opcional), `genre` (un género, hasta 50 caracteres; opcional, se combina con `q`) y `page` (desde 1). Fuera de rango: 422.
- `200 {"items": [{"id", "title", "year", "poster", "genres", "imdbRating"}], "page", "pageSize": 24, "total"}`. Una página más allá del final trae `items` vacío.
- `503 {"detail": "..."}` si Mongo no responde.

La búsqueda, el género y la página viven en la URL del `frontend` (`/?q=…&genre=Drama&page=3`): al volver de una ficha, el catálogo queda donde estaba.

### Ficha

Cada película tiene su página en `/movies/{id}`, con sus datos, la sinopsis y las reseñas. Como el catálogo, se puede ver en todo momento y sigue el mismo criterio: **el `backend` valida, no corrige**.

- **Copias duplicadas:** si el id es de una copia descartada en la fusión (A5), el `backend` devuelve la película ganadora (`mergedInto`), con su id, y el `frontend` corrige la URL. Así, un link guardado antes de la limpieza sigue funcionando. El contrato garantiza que `mergedInto` apunta a una película activa: se sigue un solo salto.
- **Reseñas durante la limpieza:** se muestran las crudas, validadas. Pueden verse comentarios basura, anónimas o votos repetidos hasta que termine; el aviso de estado lo explica.
- **Reseñas incompletas:** el soft delete es lo único que saca una reseña. `commentHidden` oculta solo el texto (quedan nombre, estrellas y fecha), y `rating: null` (sin rating ni del texto ni del LLM) solo las estrellas ("Sin puntaje").
- **Total:** sale del conteo de reseñas activas, no de `num_mflix_comments`, que no cuenta las de comentario oculto.
- **Nombre:** las reseñas del dataset lo traen. Las que crea el `ingest-consumer` tienen solo `user_id`, y el nombre se busca en `users`: una consulta para todas, y ninguna si no hay de esas.
- **Privacidad:** la API no devuelve `user_email`.
- **Reseña propia:** cada reseña trae `userId`, porque los nombres se repiten (hay 136 casos de dos o más reseñas activas de una película con el mismo nombre). Las anónimas (B4) traen `null`.

`GET /movies/{id}` (en el `frontend`, `/api/movies/{id}`):

- `200` con los campos del catálogo más `plot` (`fullplot` si existe, si no `plot`), `type` (`movie` o `series`), `runtime` (minutos; en las series a veces es un episodio y a veces el total, por eso la ficha no lo muestra), `rated`, `directors`, `cast`, `countries`, `languages`, `imdbVotes` y `awards` (texto). Lo que no cumple el contrato sale `null` o lista vacía. El `id` puede no ser el pedido (copia fusionada).
- `404 {"detail": "..."}` si el id no es válido o no existe.
- `503 {"detail": "..."}` si Mongo no responde.

`GET /movies/{id}/reviews` (en el `frontend`, `/api/movies/{id}/reviews`):

- `200 {"items": [{"id", "userId", "userName", "rating", "comment", "date", "datePrecision"}], "total"}`. Las activas, de la más reciente a la más vieja; sin fecha válida, al final. Hasta 100 (hoy el máximo es 55 por película); `total` cuenta todas. `date` es ISO en UTC; con `datePrecision: "year"` (las `circa`) se muestra solo el año.
- No comprueba que la película exista: un id que no es de ninguna da `items` vacío.
- `404` si el id no es válido; `503` si Mongo no responde.

### Usuarios

No hay registro: en el `frontend` se elige un usuario de la lista. Son los 2.000 del dataset, que solo figuran repetidos en cada reseña, y 5 nuevos (`usr_2001` a `usr_2005`) sin ningún voto, para probar el arranque en frío del recomendador.

La colección `users` la carga el `backend` cada vez que arranca: `{_id, name, email, preloaded}`, con el `user_id` como `_id`.

- **Por qué al arrancar el `backend`:** es automático, sirve también con un volumen ya cargado y no agrega un contenedor para un trabajo de menos de un segundo. Descartados: un servicio aparte; un endpoint, que alguien tendría que llamar; un script en `dataset/`, que solo corre con el volumen vacío y es la carpeta de la cátedra; y el `cleaning-agent`, que no corre si la base ya está limpia.
- **Idempotente:** agrega los usuarios que faltan y no toca los que están. Por eso completa una carga cortada a la mitad y admite dos `backend` a la vez.
- **No espera a la limpieza:** en el crudo, cada `user_id` tiene un solo nombre y un solo email. Solo se saltean las reseñas anónimas (B4), por id, y las del `ingest-consumer`, que no tienen nombre.
- **Si Mongo no responde,** reintenta cada 5 s. El resto del `backend` no espera.
- **Privacidad:** el email sirve para buscar, pero la API no lo devuelve. Los nombres se repiten (432 los comparten varios usuarios): lo que distingue a dos usuarios es el id.
- **En el `frontend`:** se elige desde el encabezado, en cualquier pantalla, y queda guardado en el navegador (`localStorage`), no en la URL: un link compartido no lleva tu usuario. Lo usan el voto y las recomendaciones.
- **Géneros (onboarding):** a un usuario sin votos al que nunca se le preguntó, la portada le pide de 1 a 3 géneros en un modal, que se puede saltear, también mientras el sistema no está listo. Se guardan en el mismo documento de `users`, campo `genres` (sin el campo: nunca se le preguntó; `[]`: salteó), y la carga de usuarios no los pisa. Ordenan las filas de la portada y, mientras no vote, arman su fila "Para vos"; no entran en el puntaje por contenido. Se cambian desde el selector de usuario ("Cambiar mis géneros"). Detalle en [docs/portada-para-vos.md](docs/portada-para-vos.md).

`GET /users` (en el `frontend`, `/api/users`):

- Parámetro: `q` (texto contenido en el nombre, el email o el id, hasta 100 caracteres; opcional). Más largo: 422.
- `200 {"items": [{"id", "name", "preloaded"}], "total"}`. Hasta 20, con los nuevos (`preloaded`) primero y después por nombre; `total` cuenta todos los que coinciden.
- `503 {"detail": "..."}` si los usuarios todavía se están cargando o Mongo no responde.

`GET /genres`: `200 {"items": [...]}`, los 22 géneros que se ofrecen, de más a menos películas (sin Short, News ni Talk-Show; [docs/recomendador.md](docs/recomendador.md), 3.5).

`GET /users/{id}/genres`: `200 {"genres": [...] | null, "hasVotes"}`. El `frontend` abre el onboarding con `genres: null` y `hasVotes: false`.

`PUT /users/{id}/genres` con `{"genres": [...]}`: de 1 a 3 géneros de los que se ofrecen, sin repetir, o `[]` para saltear. Reemplaza la elección y responde `200 {"genres"}`; `422` si no es válida.

Los tres funcionan aunque el sistema no esté listo. Los de usuario responden `404` si el usuario no existe y `503` si los usuarios se están cargando o Mongo no responde.

### Errores en pantalla

Cuando un pedido falla, el mensaje muestra el código HTTP junto a "Reintentar", por ejemplo "No pudimos cargar las reseñas (HTTP 502)". Es a propósito: el código dice qué tramo falló sin tener que abrir los logs.

| En pantalla | Qué pasó |
|---|---|
| `HTTP 502` | nginx no llega al `backend` (caído o arrancando) |
| `HTTP 504` | nginx tenía la dirección del `backend`, pero no contestó en 3 s (recién detenido) |
| `HTTP 503` | el `backend` responde, pero algo de lo que depende no: Mongo, RabbitMQ, el `recommender` o el `chat` |
| sin respuesta | no hubo respuesta en 8 s |
| error de red | el navegador no llega al `frontend` |

Donde el 503 tiene un significado más preciso, se traduce a un texto: los usuarios ("todavía no están disponibles"), el voto ("el servicio no responde") y el chat ("El asistente no responde ahora"). Ante un 409 (el sistema dejó de estar listo), el `frontend` vuelve a consultar `/status`: el voto y la auditoría lo explican con un texto, y las filas de recomendaciones se ocultan hasta que el estado vuelve a `ready`.

Se descartó un mensaje genérico del tipo "algo salió mal", porque ocultaba si el problema era el `backend` o una de sus dependencias.

## Flujos

### Arranque en frío

1. `mongodb` carga el dataset y `rabbitmq` levanta. `topology-init` declara las colas y termina. Los demás servicios esperan esos pasos y reintentan la conexión.
2. `cleaning-agent` lee la marca de limpieza, no la encuentra y comienza a limpiar, registrando la auditoría.
3. `recommender` se suscribe a `data.cleaned`, lee la marca, ve que no es `done` y espera.
4. El `frontend` recibe `cleaning`: muestra el catálogo con el aviso, sin recomendaciones ni votos.
5. `cleaning-agent` termina, guarda la marca `done` y publica `data.cleaned`.
6. `recommender` recibe el evento y entrena o indexa. El estado pasa a `indexing`.
7. `recommender` termina y su `/health` responde listo. El estado pasa a `ready`.
8. El `frontend` ve `ready`, habilita todas las funciones y deja de consultar.

### Segundo arranque

1. `cleaning-agent` lee la marca `done` y no ejecuta la limpieza.
2. `recommender` lee la marca `done` y prepara el modelo sin esperar ningún evento.
3. `GET /status` responde `ready` en cuanto `recommender` termina de cargar.

La caída de `recommender` o de `backend` se recupera por este mismo camino, con `restart: unless-stopped`. `recommender` se suscribe a la cola antes de leer la marca, para no perder la señal si la limpieza termina entre ambos pasos.

### Caída de `cleaning-agent` a mitad de la limpieza

1. Antes de escribir nada, `cleaning-agent` copia `movies` y `reviews` a `moviesRaw` y `reviewsRaw`, y cada corrida lee de esa copia.
2. Si se cae (o falla al escribir), termina con código 1 y `restart: unless-stopped` lo levanta. Encuentra la marca en `running` y **repite la limpieza completa** desde la copia: los documentos y la auditoría se reemplazan por `_id`, sin duplicarse.
3. Si se cae entre guardar `done` y publicar `data.cleaned`, la marca lo indica (`eventPublished: false`) y publica al arrancar. El evento puede llegar repetido, nunca perderse: el `recommender` lo tolera porque reindexa desde la base.

El detalle y las alternativas descartadas están en [ANOMALIAS.md](analysis/ANOMALIAS.md), sección 7.

### Voto con reseña

1. El `frontend` envía usuario, película, estrellas y texto al `backend`.
2. El `backend` comprueba el formato, que el estado sea `ready` y que existan el usuario y la película; si no, rechaza la petición.
3. El `backend` publica el mensaje en `interactions`, con solo el `user_id` del usuario. Cuando RabbitMQ confirma que lo recibió, responde "aceptado", sin esperar a que se guarde en MongoDB.
4. `ingest-consumer` toma el mensaje, lo guarda reemplazando el voto previo del mismo usuario para esa película y actualiza el contador de reseñas. Recién entonces confirma el mensaje.
5. Si el mensaje no se puede guardar (formato inválido, película inexistente o un error inesperado), se deriva a `interactions.errors` y la cola sigue. Si el problema es que MongoDB no responde, el mensaje espera y se reintenta.

RabbitMQ puede entregar el mismo voto más de una vez, por ejemplo si el consumer se cae entre guardar y confirmar. Guardarlo otra vez no cambia nada. Las decisiones y las pruebas de fallas están en [docs/ingest-consumer.md](docs/ingest-consumer.md).

La reseña no aparece al instante en la ficha, porque el 202 llega antes de que se guarde. Releer en ese momento podría mostrar el voto anterior, y preguntar hasta que aparezca sumaría pedidos por cada voto. Por eso el `frontend` no relee: muestra lo que aceptó el `backend` como "Enviada", en memoria, hasta que una lectura traiga la reseña con fecha igual o posterior a `votedAt`.

En la ficha, "Tu voto" vota en nombre del usuario elegido en el encabezado (sección "Usuarios"):

- **Sin usuario,** invita a elegir uno y abre el selector.
- **Voto anterior:** la reseña propia se reconoce por `userId` y se marca "(vos)". El formulario se precarga con ella (o con la enviada, si todavía no se leyó) y el botón dice "Actualizar voto". Cambiar de usuario no vuelve a leer las reseñas.
- **Mientras el estado no es `ready`,** el formulario se ve deshabilitado, con el motivo (limpieza, recomendaciones o estado desconocido), y se habilita solo al llegar a `ready`.
- **Estrellas:** cinco radios, que funcionan con el teclado (flechas) y con lectores de pantalla. El comentario tiene el mismo tope que el `backend`, 5.000 caracteres.
- **Ante un error,** lo escrito se conserva. Con 503 o sin respuesta (8 s), el botón ofrece reintentar.
- **Límite:** "Enviada" sobrevive a navegar dentro de la app, pero no a recargar. Si se recarga antes de que se guarde (con el `ingest-consumer` detenido, por ejemplo), se ve el voto anterior hasta que se guarda. El voto no se pierde.

Las decisiones del `frontend` y las pruebas con el navegador están en [docs/frontend-votos.md](docs/frontend-votos.md).

`POST /movies/{id}/reviews` (en el `frontend`, `/api/movies/{id}/reviews`), con `{"userId", "rating", "comment"}` (`comment` es opcional):

| Código | Cuándo | Qué hace el `frontend` |
| :--- | :--- | :--- |
| `202 {"movieId", "userId", "rating", "comment", "votedAt"}` | Aceptado: no se va a perder, aunque todavía no esté guardado | La muestra como enviada |
| `422` | Formato inválido | Muestra el error |
| `404` | No existe el usuario o la película, o la película no está activa | Muestra el error |
| `409` | El estado no es `ready` | Vuelve a consultar `/status` |
| `503` | Mongo o RabbitMQ no responden, o los usuarios se están cargando | Ofrece reintentar |

- El 409 distingue "el sistema funciona, pero todavía no se puede votar" de una caída (503).
- Ante un 503, reintentar es seguro: si el voto había llegado, el nuevo lo reemplaza.
- La hora la pone el `backend`; si el cuerpo trae `votedAt`, se ignora.
- Un JSON mal formado da 400 o 422 con `detail` como lista, y un cuerpo de más de 1 MB, 413 en HTML (nginx): conviene guiarse por el código.

Por qué se comprueba antes y qué se delega está en [docs/ingest-consumer.md](docs/ingest-consumer.md), sección 8.

### Recomendaciones

1. El `frontend` pide "Recomendadas para vos" o "Películas similares" al `backend`.
2. El `backend` solicita los identificadores a `recommender`, que los obtiene de estructuras ya calculadas en memoria.
3. El `backend` completa los datos de cada película desde MongoDB y responde.

Ninguna petición reentrena el modelo ni calcula similitudes contra todo el catálogo.

El `recommender` expone `GET /users/{user_id}/recommendations`, `GET /movies/{movie_id}/similar`, `GET /rankings` y `GET /genres`, todos solo en `internal-net`. Mientras no termina de indexar responden 503. El detalle está en [docs/recomendador.md](docs/recomendador.md), sección 9.4.

El `backend` expone:

- `GET /movies/{id}/similar`: las 12 similares de una película, con la misma tarjeta que el catálogo.
- `GET /rankings`: las filas por género que se ven arriba del catálogo (sin búsqueda, en la página 1): `{rows: [{genre, items}]}`, 12 películas por fila, de los géneros más grandes a los más chicos. Quedan afuera Short, News y Talk-Show, como en el onboarding ([docs/recomendador.md](docs/recomendador.md), 3.5). Pide los rankings al `recommender` en paralelo y arma todas las tarjetas con una sola consulta a MongoDB. Con `?user_id=`, los géneros que eligió el usuario van primero, en el orden en que los eligió.
- `GET /users/{id}/recommendations`: la fila "Para vos", arriba de las filas por género: `{source, items}`, con la tarjeta del catálogo más `because` (`{id, title}` de la película votada que más aportó, o `null`).

  | `source` | Cuándo | Fila |
  | :-- | :-- | :-- |
  | `content` | Sus votos dicen algo de su gusto | La del `recommender` por contenido |
  | `genres` | Si no, y eligió géneros | Lo mejor (`WR`) dentro de sus géneros, sin lo que ya votó |
  | `none` | Sin votos ni géneros | Vacía: las filas por género ya muestran lo mismo |

  El `recommender` no se entera de los géneros: el `backend` une los rankings de cada uno ([docs/portada-para-vos.md](docs/portada-para-vos.md)).

Igual que los votos, responden `409` si el estado no es `ready` y `503` si el `recommender` no responde; en los dos casos el `frontend` vuelve a consultar `/status`. Los que reciben un usuario responden `404` si no existe y `503` mientras se cargan los usuarios.

### Chat

El asistente es un panel flotante, abajo a la derecha en todas las pantallas. Responde preguntas sobre el catálogo: por título, director o actor, por de qué tratan, qué opinan los usuarios, o qué ver. Las películas que nombra aparecen como tarjetas con link a la ficha. Si hay un usuario elegido, recomienda según sus votos.

1. El `frontend` manda la conversación entera: el historial vive en el navegador (`sessionStorage`).
2. El `backend` comprueba el usuario y le pasa al `chat` sus ids de "Para vos".
3. El `chat` le da al LLM herramientas para consultar la base, en vez del catálogo entero: búsqueda con filtros, búsqueda por trama (`GET /search` del `recommender`, con los mismos embeddings de las recomendaciones), la ficha con reseñas, similares y el perfil del usuario. El LLM decide qué buscar, hasta 5 vueltas, y responde con el texto y los ids de las películas que nombra.
4. El `chat` descarta los ids que no devolvió ninguna herramienta, y el `backend` arma las tarjetas.

El `backend` expone:

- `POST /chat` (en el `frontend`, `/api/chat`) con `{mensajes: [{rol, texto, peliculas?}], user_id?}`: `200 {texto, peliculas: [tarjeta]}`. `409` si el estado no es `ready`, `404` si el usuario no existe, `422` si el pedido no tiene la forma esperada (el detalle lo da el `chat`) y `503` si el `chat`, el LLM o Mongo no responden, o si no hay API key.
- `GET /chat/status`: `{available, reason}`, para que el panel sepa si se puede escribir. `reason` es `cleaning`, `indexing`, `unavailable` (el `chat` no responde) o `no-llm` (falta `LLM_API_KEY`).

Los modelos de Gemini se prueban en orden y se cambian con `CHAT_LLM_MODELS`, aparte de los de la limpieza. Una respuesta tarda de 1 a 6 s. Cómo funciona, las decisiones, las mediciones y los límites están en [docs/chat.md](docs/chat.md).

## Limpieza de datos

El `cleaning-agent` limpia el dataset una sola vez, en el primer arranque. El detalle de cada anomalía, sus números y el contrato del esquema limpio están en [analysis/ANOMALIAS.md](analysis/ANOMALIAS.md).

- **Criterio:** se corrige solo lo que se recupera sin adivinar, con código determinista antes que con un LLM. Lo que no se puede recuperar queda en `null` ("no se sabe").
- **Cómo:** copia `movies` y `reviews` a `moviesRaw` y `reviewsRaw`, lee de esa copia y limpia en memoria con funciones puras de Python. Primero aplica las reglas de campo y después las que cruzan documentos: fusión de películas duplicadas, reasignación de reseñas, votos duplicados y contadores. Después reemplaza cada documento por `_id`. Contra Mongo tarda ≈12 s desde cero.
- **Nada se borra:** los descartes son soft delete (`deleted: true` y `deletedReason`). Todo servicio que lee filtra `{ deleted: false }`.
- **Auditoría:** un registro por documento en `audit`, con campo, regla, valor original y valor nuevo de cada cambio. Es lo que muestra `/audit`.
- **Caídas:** si se cae a mitad, repite todo desde el crudo, porque correr la limpieza dos veces da lo mismo que una. `data.cleaned` sale al menos una vez.
- **Reseñas con el mismo texto:** los comentarios del dataset salen de plantillas, y un mismo texto tiene siempre el mismo rating. A las reseñas activas cuyo rating no recupera la regex se les copia el de las reseñas con exactamente el mismo comentario, si todas coinciden (regla B16). Así se completan 1.879 de 1.884.
- **LLM (Google Gemini):** a las 5 reseñas que quedan sin rating, el LLM les infiere uno del comentario, con una justificación que queda en la auditoría (regla B15). Va en lotes de 25 con respuesta en JSON validada y prueba varios modelos en orden si uno no responde (`LLM_MODELS`). Las respuestas se guardan en `llmCache`, así que repetir la limpieza no las vuelve a pagar. Sin `LLM_API_KEY`, o si se agota la cuota de todos los modelos, las que falten quedan con `rating: null` y la limpieza termina igual. El detalle está en [ANOMALIAS](analysis/ANOMALIAS.md), sección 7.

### Auditoría (`/audit`)

La consigna pide una ruta **oculta**: `http://localhost:8080/audit` no tiene enlace en la barra, se entra escribiendo la URL. Muestra:

- **Tablero:** películas y reseñas revisadas, con cambios y descartadas (por motivo); las anomalías que nombra la consigna (deduplicadas, años, géneros, ratings de IMDb, comentarios basura, huérfanas, notas del LLM, votos duplicados); y una tabla con todas las reglas, con cuántos cambios y en cuántos documentos. Cada regla está explicada en castellano; los códigos son los de [ANOMALIAS](analysis/ANOMALIAS.md).
- **Registros:** filtrables por colección y regla, de a 20. Cada uno se despliega y muestra campo, regla, valor de antes y de después y, en las notas del LLM (B15), su justificación. En las reseñas se ve el comentario, aunque esté oculto (B7), para poder revisar de qué texto se infirió la nota. El valor de antes es el crudo del dataset (una fecha epoch se ve como número): se audita lo que había.

`GET /audit/summary` y `GET /audit/records?collection=&rule=&page=` (en el `frontend`, `/api/audit/...`):

- `200` con el resumen o la página de registros. Las reseñas creadas por votos después de la limpieza no cuentan como revisadas.
- `409 {"detail": "..."}` mientras la limpieza no terminó: los números a medias confunden. Ya responde durante la indexación.
- `422` si `collection` no es `movies` ni `reviews`. `503` si Mongo no responde.

La duración que muestra es la de la última corrida: si la limpieza se repitió tras una caída, reusando la caché del LLM, es la de esa repetición.

## Motor de recomendaciones

El `recommender` arma tres listas: el ranking de la portada (y sus filas por género), "Para vos" y "Películas similares". La estrategia es un **híbrido de contenido y calidad**: el contenido (trama, géneros y personas) expresa el gusto del usuario, y un ranking bayesiano que parte de IMDb mide la calidad. No usa filtrado colaborativo. El flujo de una petición y la API están en [Recomendaciones](#recomendaciones). Las decisiones, las alternativas descartadas y los scripts que reproducen cada número están en [docs/recomendador.md](docs/recomendador.md).

### Qué dicen los datos

- **Pocos votos por película:** mediana de 2, el 40 % de las votadas tiene uno solo, unas 7.400 no tienen ninguno, y la matriz usuario × película está ocupada en un 0,24 %. El filtrado colaborativo ("a quienes les gustó X también les gustó Y") necesita muchos votantes en común y no puede ubicar películas sin votos, así que se descarta. Con él se descarta también el híbrido contenido + colaborativo.
- **Mucha metadata:** `plot`, `genres`, `directors`, `cast` y `writers` en casi todas, e `imdb.rating` con `imdb.votes` en 19.705 de 19.842.
- **Los votos del dataset no reflejan gustos.** Para cada usuario se escondió una película que le gustó y se miró si cada señal la acercaba más a sus otras películas bien votadas que a las mal votadas (50 % es azar). Con los votos tal cual, la cercanía en `imdb.rating` acierta el 84 % sin mirar el contenido. Restando a cada voto lo que cualquiera le pondría a esa película según IMDb, todas las señales caen a ≈ 50 %. Los usuarios puntúan la calidad de la película más ruido: parecen sintéticos (es una inferencia, el dataset no lo dice). Por eso **sus votos sirven para medir calidad, pero no para ajustar el modelo de gustos** ([sección 6](docs/recomendador.md#6-evaluación-r13)).

### Calidad: promedio bayesiano sobre IMDb

Ordenar por promedio de estrellas pone primera a una película con un solo 5. Se usa el promedio bayesiano del ranking de IMDb, pero partiendo de lo que IMDb dice de cada película en lugar del promedio global:

```
WR = (v·R + m·Q₅) / (v + m)
```

`R` y `v` son el promedio y la cantidad de votos propios. `Q₅` es el `imdb.rating` con su propio bayesiano (cuentan `imdb.votes`, con `M = 3.000`), pasado a 1–5 con una regresión que se recalcula al indexar. Con `m = 5` votos propios, la película pesa mitad lo propio y mitad IMDb.

- **Por qué IMDb como punto de partida:** sin él, las ~7.400 películas sin votos quedan empatadas en el promedio global. Con IMDb solo, los votos que se hacen en la app no moverían la portada.
- **Evidencia:** se escondió la mitad de los votos de cada película con 2 o más y se predijeron con la otra mitad (RMSE, menor es mejor):

  | Predicción | RMSE |
  | :-- | --: |
  | Promedio global para todas | 0,883 |
  | Solo votos propios | 0,778 |
  | Solo IMDb | 0,751 |
  | **IMDb + votos propios, `m = 5`** | **0,725** |

  `m = 5` es el mejor de la grilla. `M = 3.000` (≈ la mediana de `imdb.votes`) es por criterio: el error mínimo es con `M = 0`, apenas un 0,7 % menor, pero deja en el top 10 películas con 9,3 en IMDb y 41 votos. El dataset no sirve para decidirlo, porque sus usuarios siguen a `imdb.rating` sin importar cuántos votos tiene.
- **Dónde se usa:** el ranking de usuario sin votos, las filas por género y el piso de calidad de las recomendaciones personalizadas. Se recalcula cada 60 s en segundo plano: un voto nuevo mueve la portada en menos de un minuto.
- **Onboarding:** el usuario nuevo elige de 1 a 3 géneros. Solo ordenan la portada y arman su "Para vos" inicial (lo mejor dentro de sus géneros). No entran en el puntaje por contenido: el gusto lo dan los votos.

### Gustos: similitud por contenido

```
similitud(A, B) = 0,2·plot + 0,4·géneros + 0,4·personas
```

| Señal | Representación | Qué aporta |
| :-- | :-- | :-- |
| Plot | Embedding del texto (`all-MiniLM-L6-v2`, local, dentro del contenedor) | De qué trata. Es la única señal que generaliza: dos tramas de atracos quedan cerca sin compartir personas. Sus 10 vecinas comparten algún género en el 71 % de los casos, contra el 49 % al azar |
| Géneros | Una posición por género | Señal gruesa |
| Personas | `directors`, `cast` y `writers`, ponderadas por rareza (TF-IDF) | Autor, estilo y época. Compartir a alguien de 3 películas dice más que a alguien de 60 |

- **Calibración:** cada señal se divide por el valor típico de su 10.º vecino, porque las escalas no son comparables (géneros varía tres veces más que el plot). El aporte de personas tiene tope, para que compartir a alguien muy raro no tape lo demás.
- **Perfil del usuario:** cada voto pesa `estrellas − punto medio del usuario`, con su promedio corregido hacia el global (`k = 5`). Un 5 acerca, un 1 aleja y un 3 no aporta. Para quien pone 4 a todo, un 4 cuenta como tibio. Con un solo voto ya hay perfil.
- **Ajuste final:** al puntaje se le suma un bonus por calidad, 0,2·WR estandarizado, para que entre dos igual de parecidas gane la mejor (lo recomendado pasa de un WR promedio de 3,37 a 3,64). Después la lista se arma de a una con MMR (λ = 0,8): cada candidata pierde puntos si se parece mucho a una ya elegida, para no devolver tres secuelas seguidas.
- **Explicación:** cada recomendada trae la película votada que más aportó ("porque te gustó *Heat*").
- **"Películas similares"** usa la misma similitud, el mismo piso y el mismo MMR.

### Cómo se eligieron los pesos

Como los votos del dataset no tienen gustos, se armaron casos con respuesta conocida: un usuario ficticio vota con 5 ★ tres películas de un conjunto que "va junto" (mismo director, misma saga o misma combinación de géneros; 412 conjuntos) y se mide qué parte del resto aparece en sus 20 primeras recomendaciones (recall@20):

| Pesos (plot · géneros · personas) | Recall@20 |
| :-- | --: |
| 0,1 · 0,4 · 0,5 (el mejor de la grilla) | 94,9 % |
| **0,2 · 0,4 · 0,4 (elegido)** | **89,0 %** |
| ⅓ · ⅓ · ⅓ | 75,0 % |
| Solo personas · solo géneros · solo plot | 63,9 % · 39,7 % · 26,3 % |

No se eligió el mejor porque la prueba no puede medir lo que aporta el plot: los conjuntos se definen con los campos `directors` y `genres`, y un conjunto "por tema" solo podría armarse con el propio plot, a su favor. El criterio fue el mayor peso del plot que conserva el 90 % del recall máximo. El mismo criterio fijó el piso de calidad, y con el MMR el resultado final es **83,5 %**.

### Rendimiento

- **Ninguna petición calcula contra todo el catálogo:** al indexar se guardan las 100 películas más parecidas a cada una (16–19 s, 16 MB; la matriz completa ocuparía 1,6 GB). "Para vos" suma sobre las listas de lo que votó el usuario y aplica MMR entre ≈ 200 candidatas.
- **Medido desde el `backend`:** "Para vos", mediana 10–11 ms; "Similares", 5,4 y 36,1 ms (objetivo: < 100 ms).
- **Sin reentrenar:** un voto cambia "Para vos" en la petición siguiente, porque se leen los votos del usuario en cada una.
- **Embeddings:** en el primer arranque es lo que más tarda (≈ 7,5 min en Docker para 19.135 plots). Empiezan sin esperar la limpieza, que no toca `plot`, y quedan en un volumen por hash del texto: el segundo arranque no embebe nada.

### Limitaciones

- La prueba de conjuntos escondidos mide coherencia ("recomienda lo del mismo tipo"), no si a una persona le gusta lo recomendado. No hubo evaluación con personas.
- El peso del plot es por criterio, no medido.
- Al sumar sobre vecinas precalculadas, se recomienda lo que se parece **mucho a alguna** película votada, no lo que se parece un poco a todas, y un voto negativo solo hunde a sus vecinas.

## Pendiente

- **Traducción con LLM (opcional):** la otra integración con LLM en la interfaz. No es obligatoria y puede que no se haga. El chat está hecho ([docs/chat.md](docs/chat.md)).
