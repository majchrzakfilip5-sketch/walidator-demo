"""Tryb replay: odpowiedzi modelu zapisane wcześniej w pliku JSON, odtwarzane bez wywołań API.

Służy do dema, które ma działać zawsze tak samo, bez klucza API i bez kosztów. Zapisane odpowiedzi
przechodzą przez tę samą walidację co odpowiedź na żywo (schema.parse_response: kategoria z drzewa,
pewność 0-1, kompletność pól), a potem przez te same progi i strażników w pipeline.

Odpowiedź jest przypisana do numeru wiersza i do nazwy produktu z pliku wejściowego. Gdy plik
wejściowy się zmieni, odpowiedź nie zostanie użyta po cichu dla innego produktu: wiersz dostaje
powód "brak zapisanej odpowiedzi" i trafia do ręcznej weryfikacji.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..config import AIConfig
from .schema import parse_response
from .types import ClassificationRun, LogFn, TextItem


class ReplayError(Exception):
    pass


class ReplayClassifier:
    mode = "replay"

    def __init__(self, ai: AIConfig, path: str | Path) -> None:
        self.ai = ai
        self.path = Path(path)
        if not self.path.exists():
            raise ReplayError(f"Nie znaleziono pliku z zapisanymi odpowiedziami AI: {self.path}")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.meta = {k: v for k, v in data.items() if k != "odpowiedzi"}
        self.records = {int(r["id"]): r for r in data.get("odpowiedzi", [])}
        self.model_name = f"odpowiedzi AI zapisane wcześniej ({self.path.name})"

    def classify(self, items: list[TextItem], log: LogFn) -> ClassificationRun:
        run = ClassificationRun()
        if not items:
            return run
        matched = []
        for item in items:
            rec = self.records.get(item.id)
            if rec is None:
                run.failures[item.id] = "brak zapisanej odpowiedzi AI dla tego wiersza"
            elif rec.get("name") != item.name:
                run.failures[item.id] = "zapisana odpowiedź AI dotyczy innej nazwy (plik wejściowy się zmienił)"
            else:
                matched.append(rec)
        ids = [r["id"] for r in matched]
        valid, errors = parse_response(json.dumps({"results": matched}, ensure_ascii=False), ids,
                                       self.ai.categories, self.ai.segments)
        run.results.update(valid)
        run.failures.update({i: f"niepoprawna zapisana odpowiedź AI ({why})" for i, why in errors.items()})
        log(f"odtworzono zapisane odpowiedzi AI: {len(valid)}/{len(items)} poprawnych ({self.path.name})")
        return run
