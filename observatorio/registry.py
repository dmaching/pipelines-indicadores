"""Catálogo declarativo. No necesita conexión para listar o validar."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

# Fuente -> forma de sus identificadores de tabla.
TABLE_IDS = {
    "ine": r"[0-9]+",
    "istac": r"[A-Z][0-9]{5}[A-Z]_[0-9]{6}",
}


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
        if self.provider == "istac":
            # Tabla completa, última versión. Sin metadatos a propósito: la API los
            # devuelve en orden distinto en cada petición (comprobado el 28/12/2026)
            # y RAW vería una revisión falsa en cada descarga. La versión de los
            # datos sigue en `urn`.
            return (
                "https://datos.canarias.es/api/estadisticas/statistical-resources/v1.0/"
                f"datasets/ISTAC/{self.table_id}/~latest.json?" + urlencode({"fields": "-metadata"})
            )
        # INE. Sin nult: se solicita el histórico disponible completo de la tabla.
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
        if dataset.provider not in TABLE_IDS:
            raise ValueError(f"Fuente sin conector: {dataset.provider}")
        if not re.fullmatch(TABLE_IDS[dataset.provider], dataset.table_id):
            raise ValueError(f"Tabla no válida para {dataset.provider}: {dataset.table_id}")
        for value in (dataset.source_url, dataset.methodology_url):
            parts = urlsplit(value)
            if parts.scheme != "https" or not parts.hostname:
                raise ValueError("Las referencias deben ser URLs HTTPS")
        result[dataset.id] = dataset
    if not result:
        raise ValueError("Catálogo vacío")
    return result
