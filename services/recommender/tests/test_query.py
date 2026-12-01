"""El modelo de las consultas de /search: se carga una vez y queda cargado."""

import threading

import numpy as np

from app.query import QueryEmbedder


class FakeModel:
    def embed(self, texts):
        for text in texts:
            yield np.array([len(text), 0.0, 1.0])


def test_loads_the_model_once_on_the_first_query():
    loads = []
    embedder = QueryEmbedder(load=lambda: loads.append(1) or FakeModel())
    assert not embedder.loaded
    first = embedder.embed("a heist")
    second = embedder.embed("a heist that goes wrong")
    assert embedder.loaded and len(loads) == 1
    assert first.dtype == np.float32 and first.tolist() == [7.0, 0.0, 1.0]
    assert second[0] == 23.0


def test_concurrent_first_queries_load_the_model_once():
    loads = []
    started = threading.Barrier(4)
    embedder = QueryEmbedder(load=lambda: loads.append(1) or FakeModel())

    def query():
        started.wait()
        embedder.embed("x")

    threads = [threading.Thread(target=query) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(loads) == 1
