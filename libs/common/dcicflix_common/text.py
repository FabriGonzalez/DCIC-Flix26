"""Búsqueda de texto sobre los datos del dataset (contrato de ANOMALIAS, sección 7, "texto").

El dataset perdió los caracteres no ASCII: los reemplazó por `è` (A13). Buscar "Amélie"
tiene que encontrar "Amèlie", así que la consulta se normaliza igual. Los datos no se tocan.

Lo usan el catálogo del backend y las herramientas del chat.
"""

import re


def as_stored(query: str) -> str:
    """La consulta como la guardaría el dataset: sin espacios en los bordes y todo carácter no ASCII → è."""
    return "".join(c if c.isascii() else "è" for c in query.strip())


def contains(query: str) -> dict | None:
    """Condición de Mongo "contiene el texto, sin distinguir mayúsculas"; None si la consulta queda vacía.

    Sobre un campo lista (directors, cast), Mongo la cumple si algún elemento la cumple.
    """
    normalized = as_stored(query)
    if not normalized:
        return None
    # re.escape: lo que se busca es texto, no una expresión regular.
    return {"$regex": re.escape(normalized), "$options": "i"}
