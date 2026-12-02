"""Embedding de las consultas de la búsqueda por trama (GET /search, docs/chat.md).

    texto de la consulta ──▶ el mismo modelo que los plots ──▶ vector (384)

A diferencia de PlotEmbeddings, que carga el modelo para embeber y lo suelta, acá el
modelo se carga en la primera búsqueda y queda cargado: cargarlo tarda ≈ 11 s (4.4), y
el chat no puede esperar eso en cada pregunta.

Es bloqueante (ONNX): se llama desde un hilo, nunca desde el event loop. El lock hace que
dos búsquedas simultáneas no carguen el modelo dos veces.

`load` es model.load: se recibe en vez de importarse para que los tests corran sin
fastembed, con un modelo falso.
"""

import logging
import threading
import time
from collections.abc import Callable

import numpy as np

log = logging.getLogger(__name__)


class QueryEmbedder:
    def __init__(self, load: Callable[[], object]):
        self._load = load
        self._model = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def embed(self, text: str) -> np.ndarray:
        with self._lock:
            if self._model is None:
                started = time.monotonic()
                self._model = self._load()
                log.info("modelo de consultas cargado en %.1f s", time.monotonic() - started)
            vector = next(iter(self._model.embed([text])))
        return np.asarray(vector, dtype=np.float32)
