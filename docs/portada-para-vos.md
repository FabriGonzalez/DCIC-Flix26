# Portada personalizada: "Para vos" y onboarding de géneros

Cómo la portada se adapta al usuario elegido: una fila "Para vos" arriba de las filas por género, el orden de esas filas y la pantalla de onboarding que pide de 1 a 3 géneros. El diseño (qué muestra cada caso y por qué) está en [recomendador.md](recomendador.md), sección 3.5 (R6, R7); las API, en el [README](../README.md) ("Usuarios" y "Recomendaciones").

## 1. Qué ve cada usuario

| Usuario | Onboarding | Fila "Para vos" | Filas por género |
| :-- | :-- | :-- | :-- |
| Sin votos, nunca se le preguntó | Se abre solo en la portada | No hay | Orden por defecto |
| Sin votos, salteó | No vuelve | No hay | Orden por defecto |
| Sin votos, con géneros | No vuelve | "Para {nombre}: lo mejor de tus géneros" | Sus géneros primero, en el orden elegido |
| Con votos | Nunca | "Recomendadas para {nombre}", con "Porque votaste…" | Sus géneros primero, si eligió |

Los 2.000 usuarios del dataset tienen votos, así que el onboarding lo ven los 5 nuevos (`usr_2001` a `usr_2005`) hasta que votan: es lo que se pensó para que la cátedra pruebe el arranque en frío.

## 2. Piezas

```
backend
 ├─ user_genres.py   GET /genres · GET/PUT /users/{id}/genres · campo `genres` en users
 ├─ for_you.py       GET /users/{id}/recommendations: content | genres | none
 └─ rankings.py      GET /rankings?user_id=: put_first() con los géneros del usuario

frontend
App
 └─ StatusProvider
     └─ UserProvider
         └─ UserGenresProvider  userGenresContext.tsx   los géneros del usuario elegido; version; markVoted()
             ├─ UserPicker        "Cambiar mis géneros"
             ├─ portada           Catalog.tsx
             │    ├─ ForYouRow    ForYouRow.tsx, forYou.ts
             │    └─ GenreRows    pide ?user_id=
             ├─ ficha → VoteForm  con el 202, markVoted()
             └─ GenresDialogHost  GenresDialog.tsx, userGenres.ts: el modal
```

## 3. Decisiones

| # | Tema | Decisión | Alternativa descartada |
| :-- | :-- | :-- | :-- |
| G1 | Dónde se guardan | Campo `genres` en `users`. La carga de usuarios no lo pisa: agrega los que faltan y no toca los que están | Una colección `preferences` (3.5): un documento más por usuario, sin ganar nada |
| G2 | Saltear | Se guarda `genres: []`. Sin el campo, nunca se le preguntó; con `[]`, salteó y no vuelve, tampoco en otro navegador | No guardar nada: aparecería en cada visita |
| G3 | Forma | Modal sobre la portada | Una página aparte o un panel arriba de las filas |
| G4 | Pedidos de la portada | Dos: `/users/{id}/recommendations` y `/rankings?user_id=`. Tardan distinto (la fila lee votos en Mongo) y una no frena a la otra | Un `/home` con todo |
| G5 | Sin votos ni géneros | Sin fila "Para vos" (`source: "none"`) | El ranking global: repetiría las filas de abajo |
| G6 | Cuándo aparece | En la portada, aunque el sistema no esté `ready`. Los géneros se guardan igual, y la portada los usa cuando llegan las recomendaciones | Esperar a `ready` |
| G7 | Cómo se cierra | Solo con "Guardar" (1 a 3) o "Saltear": ni Esc ni un clic afuera, para no saltearlo sin querer | Cerrar = saltear |
| G8 | Editar después | "Cambiar mis géneros", en el selector de usuario y en cualquier pantalla. Botones "Guardar" y "Cancelar": "Saltear" borraría lo elegido | — |
| G9 | Géneros que se ofrecen | Lista fija de 22 en el `backend` (`GET /genres`), de más a menos películas. Guardar no depende del `recommender` | Sacarlos de `/genres` del `recommender` (9.4): sin él, no se podría guardar |
| G10 | Después de guardar | Las filas se vuelven a pedir sin recargar (`version` en el contexto) | Recargar la página |

Detalles que salieron al implementar:

- **"Sin votos" no es lo mismo que `source: "ranking"`.** El `recommender` también responde `ranking` cuando todos los votos del usuario están por debajo de su promedio (9.3). En ese caso, la fila por géneros saca lo que ya votó. Para que el resultado siga siendo exacto, a cada género se le piden 12 + v películas (v = votadas): como mucho v salen de cada lista, y las 12 mejores de la unión quedan entre las que se pidieron. El tope de `limit` del `recommender` es 100, así que con más de 88 votos así sería aproximado.
- **La fila "Para vos" guarda para qué usuario se pidió.** Al cambiar de usuario, el primer render pasa antes que el efecto que pide la fila nueva. Sin eso, se pintaba un instante la fila del anterior con el nombre del nuevo ("Para Nathan Perez: lo mejor de tus géneros", que era la de Carla). Lo encontró la prueba de navegador con un `MutationObserver`.
- **Las filas por género no se ocultan al cambiar de usuario:** son las mismas en otro orden, y ocultarlas mientras llega la respuesta haría saltar la página. "Para vos" sí se oculta: la del anterior estaría mal.
- **Chrome cierra un `<dialog>` modal con dos Esc seguidos,** aunque se cancele el evento `cancel`. El modal usa `closedby="none"` y, si igual se cierra, se vuelve a abrir.
- **Votar desde una ficha y después ir a la portada.** Un usuario nuevo elegido en una ficha leía sus géneros antes de votar (`hasVotes: false`) y, al llegar a la portada, le aparecía el onboarding. Con el 202, el formulario de voto lo anota en el contexto (`markVoted`), sin releer: el voto puede no estar guardado todavía (como "Enviada", S4 de [frontend-votos.md](frontend-votos.md)).
- **Un 503 al leer los géneros** (el `backend` todavía carga los usuarios) se reintenta cada 5 s, así el onboarding aparece igual.

## 4. Pruebas (2026-11-30)

`backend`: 214 tests (`pytest services/backend`), 42 nuevos (`test_for_you.py`, `test_user_genres.py` y los de `put_first` en `test_rankings.py`), con Mongo descartable. `frontend`: con Chrome manejado por `puppeteer-core`, contra los contenedores reales en producción (`:8080`). Los géneros de prueba se borran al final, y los votos de prueba también, recontando `num_mflix_comments` como el `ingest-consumer`.

| Caso | Resultado |
| :-- | :-- |
| `usr_0001` (con votos) | "Recomendadas para Casey", 12 tarjetas, "Porque votaste Batman Begins" (*The Dark Knight Rises*). ≈0,1 s |
| `usr_2001` (sin nada) | Sin fila; filas en el orden por defecto |
| Géneros Drama y Crime | La unión por `WR`, sin repetidas, coincide con el principio de las dos filas |
| Más un voto de 1 estrella a la primera (*Band of Brothers*) | Sale de la fila y entra la siguiente (*Pride and Prejudice*) |
| `recommender` detenido | 503 enseguida; 409 cuando `/status` pasa a `indexing`; ≈45 s después de volver, la misma fila |
| `PUT` con 4 géneros, con "Short", sin JSON; usuario inexistente | 422 con el motivo; 404 |
| Reinicio del `backend` | Los géneros siguen ahí |
| Onboarding de `usr_2004` | Se abre solo; Esc ×2 y clic afuera no lo cierran; con 3 elegidos se apagan los otros 19; al guardar aparece "Para vos" y sus géneros primero, sin recargar; no vuelve al recargar |
| "Cambiar mis géneros" | Abre con los suyos marcados; "Cancelar" no guarda; guardar otros reordena las filas |
| Saltear (`usr_2005`) | Guarda `[]`, sin fila, no vuelve |
| En una ficha | No aparece; al ir a la portada, sí |
| Usuario nuevo que vota desde una ficha y va a la portada | No aparece (antes de `markVoted`, aparecía) |
| `PUT` con 503 (simulado) | "No pudimos guardar tus géneros… Probá de nuevo", sigue abierto |
| Sistema en `indexing` (`recommender` reiniciado) | El onboarding aparece y guarda; ≈45 s después, ya listo, "Para vos" y su género primero, sin recargar |
| Cambiar de usuario desde el selector | Solo se pinta la fila del nuevo; las filas por género vuelven a su orden |

## 5. Límites

- **Ningún usuario del dataset tiene solo votos negativos** (todos tienen alguno de 3 estrellas o más), así que la fila por géneros con votos para excluir solo se ve con votos nuevos. Se probó con un voto temporal.
- **`hasVotes` se lee al elegir el usuario.** Un voto hecho en otra pestaña no se nota hasta recargar; en la misma pestaña, sí (`markVoted`).
- **La lista de 22 géneros es fija.** Si un dataset futuro trajera otros géneros, habría que actualizarla en `user_genres.py`. Un género guardado que el `recommender` no tenga se ignora (no rompe la fila).
