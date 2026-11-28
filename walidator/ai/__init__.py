"""Warstwa 2: AI dotyka wyłącznie tekstu nieustrukturyzowanego (nazwa, opis)."""

from __future__ import annotations

from ..config import AppConfig, LLMSettings
from .mock import MockClassifier
from .replay import ReplayClassifier, ReplayError
from .types import Classifier, ClassificationRun, TextItem, Usage, numbers_preserved

AI_MODES = ("auto", "replay", "live", "mock")


def make_classifier(config: AppConfig, settings: LLMSettings, force_mock: bool = False,
                    examples: list[tuple[str, str]] | None = None, mode: str = "auto") -> Classifier:
    """mode:
      replay - odpowiedzi zapisane wcześniej w pliku ai.replay_file (bez API, zawsze ten sam wynik),
      live   - zapytania do modelu (wymaga LLM_API_KEY),
      mock   - reguły słownikowe zamiast AI,
      auto   - replay, jeśli plik jest ustawiony; inaczej live, jeśli jest klucz; inaczej mock.
    examples: produkty z kartoteki z ich kategoriami, dopisywane do promptu jako wzór."""
    if mode not in AI_MODES:
        raise ValueError(f"nieznany tryb AI '{mode}' (dozwolone: {', '.join(AI_MODES)})")
    if force_mock:
        mode = "mock"
    if mode == "auto":
        mode = "replay" if config.ai.replay_file else "live" if settings.has_key else "mock"
    if mode == "replay":
        if not config.ai.replay_file:
            raise ReplayError("Tryb replay wymaga ustawienia ai.replay_file w mapping.yaml")
        return ReplayClassifier(config.ai, config.ai.replay_file)
    if mode == "mock":
        return MockClassifier(config.ai)
    if not settings.has_key:
        raise ValueError("Tryb live wymaga LLM_API_KEY w pliku .env albo w zmiennej środowiskowej")
    from .llm import LLMClassifier  # import tylko, gdy potrzebny klient API

    return LLMClassifier(settings, config.ai, examples=examples)


__all__ = ["AI_MODES", "Classifier", "ClassificationRun", "ReplayError", "TextItem", "Usage", "make_classifier",
           "numbers_preserved"]
