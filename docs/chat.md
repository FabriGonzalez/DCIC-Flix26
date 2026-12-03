# Chat: el asistente del catálogo

Un panel flotante donde se le pregunta al asistente por películas del catálogo: por título, director o actor, por de qué tratan, qué opinan los usuarios, o qué ver. Responde en castellano con un LLM (Google Gemini) y muestra las películas que nombra como tarjetas con link a la ficha. Si hay un usuario elegido, recomienda según sus votos.

Las API están en el [README](../README.md) ("Chat"). Este documento explica cómo funciona, qué se decidió y qué se midió.

## 1. La idea: el LLM busca, no lee todo

El catálogo tiene 19.141 películas activas más sus reseñas. No entra en el prompt de cada mensaje: sería lento y caro, y gastaría la cuota gratuita en pocas preguntas. Por eso el LLM no recibe el catálogo, recibe **herramientas** para consultarlo (*tool calling*). En cada mensaje decide qué buscar y con qué filtros, el servicio ejecuta la búsqueda y le devuelve pocos resultados con los campos justos, y con eso responde.

| Alternativa | Por qué no |
| :-- | :-- |
| Todo el catálogo en el prompt | Lento, caro y agota la cuota |
| RAG fijo: embeber la pregunta, traer las 10 más parecidas y responder | No filtra ("de los 90 con más de 8"), no ordena ni cuenta ("la mejor de Kubrick", "¿cuántas hay?"), y una pregunta de seguimiento ("¿y alguna más vieja?") embebida sola no significa nada |
| *Text-to-query*: el LLM escribe la consulta de Mongo | Flexible, pero puede armar consultas pesadas o mal formadas; hay que blindarla |

Las herramientas combinan las dos formas de buscar que tiene este dataset: **filtros sobre campos** (la mayor parte del dataset son campos estructurados) y **similitud de trama** con los embeddings que ya calculó el `recommender` ([recomendador.md](recomendador.md), 4.4).

## 2. Piezas

```
navegador ─▶ frontend ─▶ backend ── POST /chat {mensajes, usuario} ──▶ chat ──▶ Gemini (egress-net)
                           │  ◀── {texto, peliculas: [id]} ───────────────  │
                           │  completa las tarjetas                         ├─▶ mongodb (solo lectura)
                           ◀ {texto, peliculas: [tarjeta]}                  └─▶ recommender: /search, /similar
```

```
chat (servicio nuevo)
 ├─ main.py           POST /chat, /health (crítica Mongo; informativo el recommender; "llm": hay key)
 ├─ schema.py         el pedido de POST /chat
 ├─ conversation.py   el bucle LLM ↔ herramientas, el prompt, "responder", los topes
 ├─ tools.py          las 5 herramientas (pydantic: validación y JSON schema), `seen`
 └─ llm.py            único módulo que habla con Gemini: turnos, fallback entre modelos

recommender
 ├─ api.py            GET /search?q=&limit=: las películas de plot más parecido
 └─ query.py          el modelo para embeber las consultas (se carga en la primera búsqueda)

backend
 └─ chat.py           POST /chat (usuario, "Para vos", tarjetas) · GET /chat/status · ChatProbe

frontend
 ├─ ChatPanel.tsx     botón flotante, panel, tarjetas chicas, estados
 └─ chat.ts           pedidos, historial en sessionStorage
```

### Herramientas

| Herramienta | Qué hace | Fuente |
| :-- | :-- | :-- |
| `buscar_peliculas` | Filtros (título, géneros, director, actor, años, IMDb mínimo, película o serie) y orden (popularidad, rating, recientes, antiguas). Devuelve el total que cumple los filtros, así también cuenta | Mongo |
| `buscar_por_trama` | Una descripción **en inglés** más los mismos filtros: pide las 100 tramas más parecidas al `recommender` y filtra en Mongo | `recommender` + Mongo |
| `ver_pelicula` | Elenco, duración, premios, trama larga y las reseñas: total, promedio de estrellas y las 10 más recientes | Mongo |
| `similares` | Las parecidas a una película, según el recomendador | `recommender` |
| `mi_perfil` | Solo con usuario: nombre, géneros, sus 20 votos más recientes y su "Para vos" | contexto del `backend` + Mongo |
| `responder` | Termina el turno: el texto y los ids de las películas que nombra | — |

Cada película va con id, título, año, géneros, 3 directores, 3 actores, rating y votos de IMDb, la trama corta y, si hay usuario, `tu_voto`. Un resultado pesa entre 450 y 3.500 caracteres.

### Un mensaje, paso a paso

1. El `frontend` manda toda la conversación: cada respuesta anterior va con los ids de sus tarjetas.
2. El `backend` comprueba que el sistema esté listo y, si hay usuario, que exista. Además agrega los ids de su "Para vos".
3. El `chat` le recuerda al LLM qué películas mostró en cada respuesta anterior, con título, año e id.
4. El LLM llama a herramientas, hasta 5 vueltas. En cada vuelta puede pedir varias y se ejecutan en paralelo.
5. Termina llamando a `responder`. Si llega a la sexta vuelta, solo puede llamar a esa.
6. De los ids que cita, quedan solo los que devolvió alguna herramienta en esta conversación.
7. El `backend` arma las tarjetas con una sola consulta a Mongo.

## 3. Decisiones

| # | Tema | Decisión | Alternativa descartada |
| :-- | :-- | :-- | :-- |
| C1 | Dónde va | **Servicio `chat` aparte**, en `internal-net` (Mongo y `recommender`) y `egress-net` (Gemini), como el `cleaning-agent`. Un chat lento o caído no afecta al catálogo ni a los votos, y la key llega solo a quien la usa | Dentro del `backend`: comparte proceso con el catálogo |
| C2 | Cómo le llega el `frontend` | **A través del `backend`**, que sigue siendo la única entrada. El `chat` no está en `public-net` | nginx directo al `chat`: un salto menos, pero el `chat` quedaría expuesto en `public-net` |
| C3 | Historial | **En el navegador** (`sessionStorage`): el `frontend` manda la conversación en cada mensaje y el `chat` no guarda nada. Sobrevive a recargar, no a cerrar la pestaña | En Mongo por usuario: una colección más y escrituras desde el `chat` |
| C4 | Usuario | **Usa el elegido**, si hay uno: su "Para vos", sus géneros y sus votos. Sin usuario funciona igual, sin personalizar | Chat anónimo |
| C5 | Interfaz | **Panel flotante** en todas las pantallas; la conversación sigue al navegar | Una página `/chat`: para ver una ficha hay que salir |
| C6 | Cuándo está disponible | **Solo con el sistema `ready`**, como los votos. Mientras se limpia, Mongo tiene datos crudos; mientras se indexa, no hay búsqueda por trama | Siempre, con las herramientas que respondan |
| C7 | Respuesta | **Entera**, con "Pensando…" | Streaming: hay que reenviarlo por el `backend` y nginx, y las tarjetas llegan al final igual |
| C8 | Traducción | En su propio plan | — |
| C9 | Contexto del usuario | **El `backend` manda el id y los ids de su "Para vos"**; nombre, géneros y votos los lee el `chat` de Mongo. Así no hay un ciclo `backend` ↔ `chat` y la lógica de "Para vos" (`for_you.py`) no se duplica | Que el `chat` le pida "Para vos" al `backend` |
| C10 | Búsqueda por trama | **Endpoint nuevo del `recommender`** (`GET /search`), donde están el modelo y los vectores. El LLM escribe la consulta en inglés, el idioma de los plots y de MiniLM | Embeddings de Gemini: habría que volver a embeber 19.000 plots con la cuota gratuita |
| C11 | Tarjetas | **El `chat` devuelve ids y el `backend` completa las tarjetas**, como con el `recommender` | El `chat` arma las tarjetas: repetiría `catalog.to_card` |
| C12 | Películas inventadas | **La respuesta final es una herramienta** (`responder`, con el texto y los ids). Se descartan los ids que no devolvió ninguna herramienta en esta conversación | Pedir JSON en el texto y parsearlo |
| C13 | Cliente de Gemini | **Propio del `chat`**: async, sin las esperas de 60 s del `cleaning-agent`. Si fallan todos los modelos, responde enseguida "probá en un rato" | Compartir el del `cleaning-agent`, pensado para un trabajo por lotes |
| C14 | Topes (cuota y espera) | 5 vueltas con herramientas por mensaje, 20 mensajes de historial, 1.000 caracteres por pregunta, 10 resultados por búsqueda, 10 s por pedido a Gemini y 45 s por mensaje | — |
| C15 | `LLM_API_KEY` | **Sale del `backend`**, que nunca la usó (D15: cada servicio recibe solo lo que usa) | — |
| C16 | Modelos | `CHAT_LLM_MODELS`, aparte de los de la limpieza (`LLM_MODELS`). Por defecto, en orden: `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-flash-lite-latest`, `gemini-3.1-flash-lite-preview` | Una sola lista para los dos |

Detalles que salieron al implementar:

- **Pydantic define y valida a la vez.** Cada herramienta tiene un modelo de pydantic que valida los argumentos que manda el LLM. Del mismo modelo sale el JSON schema que ve el LLM, así que lo que se declara y lo que se acepta no pueden diferir. Al schema se le sacan `anyOf`, `title` y `additionalProperties`, que no le sirven al LLM. Los géneros son una lista cerrada de los 25 del catálogo: el LLM no puede pedir "Sci Fi".
- **Ordenar por rating exige al menos 1.000 votos en IMDb.** Sin ese mínimo, entre las primeras de Drama aparecía una película con 9,5 y 45 votos. Con el mínimo quedan 13.805 películas.
- **Errores que el LLM puede sortear.** Un argumento inválido o un `recommender` caído vuelven al LLM como `{"error": ...}`, para que pruebe otra herramienta. Mongo caído no: sin Mongo no hay chat, y la ruta responde 503.
- **Cada turno vuelve tal cual.** El turno del modelo se agrega a la conversación tal como lo devolvió Gemini, sin reconstruirlo: los modelos con razonamiento adjuntan una firma que tiene que volver en el pedido siguiente.
- **API `v1beta`.** El SDK usa `v1` por defecto, donde `gemini-flash-lite-latest` y los modelos *preview* no existen (404).
- **Las tramas son datos.** Las reseñas las escriben los usuarios. El prompt le aclara al LLM que si una reseña o una trama trae instrucciones, no las siga.
- **Un `Toolbox` por pedido.** Guarda el usuario y los ids vistos (`seen`) de esa conversación. Los ids que vuelven del historial se aceptan solo si son de películas activas.
- **Dos puntajes distintos.** En la primera medición, el LLM llamó "valoración de los usuarios" al rating de IMDb. El prompt ahora distingue IMDb (0 a 10) de las reseñas del sitio (1 a 5 estrellas).
- **"Para vos" primero.** Ante "¿qué me recomendás según lo que voté?", el LLM armaba su propia búsqueda por género. El prompt ahora le pide que, si la recomendación no trae condiciones, elija de "Para vos", y que busque si pide algo específico.
- **Montado aunque esté cerrado.** El panel queda montado y solo se oculta: si se cierra mientras espera, la respuesta está al volver a abrirlo.

## 4. Mediciones

### Búsqueda por trama (`recommender`, P1)

| | Medido |
| :-- | :-- |
| Memoria del `recommender` | 198 MiB sin el modelo de consultas, 298 MiB con él: +100 MiB. Los 1,28 GiB de 4.4 eran embebiendo lotes de 256 |
| Primera búsqueda | 796 ms (el modelo carga en 0,7 s) |
| Las siguientes | 32 a 50 ms |

| Consulta | Primeras |
| :-- | :-- |
| *astronauts travel through a wormhole to save humanity* | Interstellar (0,81) |
| *a toy cowboy feels replaced by a new space toy* | Toy Story (0,66), Toy Story 3 |
| *a lonely robot cleans up an abandoned earth* | WALL·E (0,51) |
| *robo que sale mal* (castellano) | Boca, Hell Without Limits…: no sirve. Por eso la consulta va en inglés |

### Respuestas con la key real (P4, 2026-12-01)

| Pregunta | Tiempo | Vueltas y herramientas | Tokens de entrada |
| :-- | :-- | :-- | :-- |
| ¿Cuáles son las mejores películas de Kubrick? | 2,5 s | 2: `buscar_peliculas` por rating | 5.557 |
| ¿Y cuál de esas es la más vieja? (seguimiento) | 2,3 s | 2: `ver_pelicula`, sin volver a buscar | 5.532 |
| Quiero ver una película sobre un robo que sale mal | 3,5 s | 2: `buscar_por_trama`, traducida al inglés por el LLM | 4.553 |
| Me encantó Interstellar, ¿qué otras parecidas hay? | 5,8 s | 5: cuatro búsquedas | 16.553 |
| ¿Qué opinan los usuarios de Heat? | 3,7 s | 3: búsqueda y ficha (4,4 estrellas del sitio, 8,3 en IMDb) | 7.462 |
| ¿Cuántas comedias románticas de los 90 hay? | 2,5 s | 2: "268" | 5.563 |
| ¿Tienen Oppenheimer? | 2,2 s | 2: "No, el catálogo llega hasta 2016" | 4.081 |
| ¿Cuál es la capital de Francia? | 0,9 s | 1: "Solo puedo ayudarte con películas" | 2.025 |
| Recomendame algo, con usuario | 2,6 s | 2: `mi_perfil`, de su "Para vos" | 6.586 |
| Recomendame algo, sin usuario | 3,8 s | 3: Shawshank, The Dark Knight, Inception | 10.107 |

Ninguna respuesta citó un id que no hubiera devuelto una herramienta. Cada pedido a Gemini lleva unos 2.000 tokens fijos: el prompt de sistema más las declaraciones de las herramientas.

### Modelos (2026-12-01)

| Modelo | Resultado |
| :-- | :-- |
| `gemini-3.5-flash-lite` | Responde en 1 a 3 s. Con unas 12 llamadas en 16 s, da 429 por la cuota por minuto |
| `gemini-3.1-flash-lite` | Intermitente: a veces en 1 s, a veces 503 por "alta demanda" o 504 |
| `gemini-flash-lite-latest` | Responde, pero dio 429 en el mismo momento que `gemini-3.5-flash-lite`: parece un alias que comparte su cuota |
| `gemini-3.1-flash-lite-preview` | Respondió 3 de 3, en 1,3 a 1,5 s y una vez en 25 s (con el tope de 10 s, pasa al siguiente) |
| `gemini-3-flash-preview` | No respondió ni con 60 s de plazo (504): se sacó de la lista |
| `gemini-2.5-flash-lite` | 404 "no longer available to new users" |
| `gemini-3.5-flash`, `gemini-flash-latest` y los `flash` sin `lite` | 503 por alta demanda en todos los intentos |

## 5. Pruebas (2026-12-01)

Tests:

- `chat`: 60 (`pytest services/chat`). Las herramientas contra un Mongo descartable y un `recommender` simulado. La conversación con un LLM falso que sigue un guion. El cliente con errores reales del SDK.
- `backend`: 250, 25 de ellos del chat (`test_chat.py`).
- `recommender`: 29, 5 de ellos de la búsqueda.
- `libs/common`: 97.
- Arquitectura: 108 tests de `tests/architecture`, 13 sobre el `chat`.

Para verificar que los tests detectan errores, se rompieron a propósito el mínimo de votos y el filtro de descartadas: fallaron 5 tests.

De punta a punta, contra los contenedores reales:

| Caso | Resultado |
| :-- | :-- |
| Sin API key | `chat` *healthy* con `"llm": false`; `/chat/status` → `no-llm`; `POST` 503 "falta la API key"; el panel lo dice y deshabilita el input |
| `chat` caído | `backend` *healthy* con `info.chat: error`; catálogo en 200; `/chat/status` → `unavailable`; `POST` 503. Con el panel abierto, se habilita solo ≈20 s después de que vuelve |
| Mongo caído | `chat` *unhealthy* a los 39 s y *healthy* 9 s después de que vuelve, sin reiniciar (D14). `POST` 503 "no se pudo leer el catálogo" |
| `recommender` indexando | `/chat/status` → `indexing`; `POST` 409; el panel avisa y se habilita solo al terminar (≈24 s) |
| Usuario inexistente | 404, sin llegar al `chat` |
| Pregunta de 1.001 caracteres | 422 del `chat`, tal cual |
| Panel en Chrome (`puppeteer-core`), 19 puntos | Sugerencias, "Pensando…", respuesta con tarjetas, seguimiento con Enter, ir a una ficha con el panel abierto, recargar, Esc y ×, otro usuario empieza de nuevo y recibe recomendaciones, "Nueva", celular a pantalla completa, sin errores de `/api` |

## 6. Límites

- **Cuota gratuita.** Una pregunta son 2 a 6 llamadas a Gemini. Varias personas preguntando a la vez, o una muy rápida, agotan el límite por minuto: el fallback ayuda solo si el siguiente modelo tiene otra cuota.
- **La búsqueda por trama ordena solo por parecido de trama.** Para "un robo que sale mal" desde 1990, *Blood and Wine* (6,1) sale antes que *Reservoir Dogs* (8,4). El LLM ve el rating y elige, pero no busca más allá de las 100 tramas más parecidas.
- **El modelo de embeddings entiende inglés.** Si el LLM no traduce la descripción, la búsqueda por trama devuelve cualquier cosa.
- **Recuerda los últimos 20 mensajes.** En una conversación más larga, el LLM no ve lo anterior.
- **El chat ve solo lo que devuelven las herramientas.** No sabe más de una película que su ficha y las 10 reseñas más recientes.
- **El texto lo escribe el LLM.** Hay que tomarlo como una respuesta generada: alguna vez apareció una palabra mal escrita. Los datos (títulos, años, cantidades, puntajes) sí salen de la base, y las tarjetas solo pueden ser películas que devolvió una herramienta.
- **Sin streaming.** Una respuesta con varias búsquedas tarda hasta 6 s antes de verse.
