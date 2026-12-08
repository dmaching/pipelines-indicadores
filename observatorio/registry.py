"""Catálogo declarativo. No necesita conexión para listar o validar."""

from dataclasses import dataclass
from pathlib import Path
import re
import tomllib
from urllib.parse import urlencode, urlsplit


@dataclass(frozen=True)
class Dataset:
    id: str
    provider: str
    title: str
    source_url: str
    methodology_url: str
    frequency: str
    geography: str
    notes: str
    table_id: str

    @property
    def url(self) -> str:
        # Sin nult: se solicita el histórico disponible completo de la tabla.
        return (
            f"https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/{self.table_id}?"
            + urlencode({"tip": "AM"})
        )


def load_catalog(path: Path) -> dict[str, Dataset]:
    with path.open("rb") as handle:
        config = tomllib.load(handle)
    if config.get("schema_version") != 1:
        raise ValueError("Versión de catálogo no admitida")
    result = {}
    for row in config.get("datasets", []):
        dataset = Dataset(**row)
        if not re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)*", dataset.id):
            raise ValueError(f"Identificador no válido: {dataset.id}")
        if dataset.id in result:
            raise ValueError(f"Identificador duplicado: {dataset.id}")
        if dataset.provider != "ine" or not re.fullmatch(r"[0-9]+", dataset.table_id):
            raise ValueError("Este primer conector admite tablas INE con ID numérico")
        for value in (dataset.source_url, dataset.methodology_url):
            parts = urlsplit(value)
            if parts.scheme != "https" or not parts.hostname:
                raise ValueError("Las referencias deben ser URLs HTTPS")
        result[dataset.id] = dataset
    if not result:
        raise ValueError("Catálogo vacío")
    return result
