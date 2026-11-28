"""Test integracyjny dema: liczby z pliku przykładowego muszą się zgadzać i sumować."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from walidator.config import PROJECT_ROOT, LLMSettings, load_config
from walidator.models import Status
from walidator.pipeline import category_outcome, run_pipeline
from walidator.reader import SourceRow
from walidator.rules import validate_row

DEMO = PROJECT_ROOT / "demo"
INPUT = DEMO / "produkty_sklep.xlsx"
NO_KEY = LLMSettings(base_url=None, model="", api_key=None)

EXPECTED = {"rows_in": 40, "ready": 23, "review": 14, "review_data": 10, "skipped": 3,
            "cat_filled": 16, "cat_fixed": 15, "cat_kept": 2, "cat_review": 4,
            "names_ai": 16, "ai_applied": 33, "ai_below": 4, "sent_to_ai": 37}


def run(tmp_path: Path, config=None, mode: str = "replay"):
    return run_pipeline(INPUT, config or load_config(DEMO / "mapping.yaml"), NO_KEY, output_dir=tmp_path, ai_mode=mode)


def assert_sums(s) -> None:
    assert s.ready + s.review + s.skipped == s.rows_in
    assert s.cat_filled + s.cat_fixed + s.cat_kept + s.cat_review == s.rows_in - s.skipped
    assert s.rule_fixes + s.ai_fixes == s.fixes


def test_demo_numbers(tmp_path):
    result = run(tmp_path)
    assert result.mode == "replay"
    s = result.summary
    assert {k: getattr(s, k) for k in EXPECTED} == EXPECTED
    assert_sums(s)
    # połowa pliku ma pustą kategorię
    assert sum(not p.original["category"].strip() for p in result.products) == 20


def test_review_rows_are_exactly_data_errors_and_uncertain_ai(tmp_path):
    products = run(tmp_path).products
    review = {p.row for p in products if p.status is Status.REVIEW}
    data = {p.row for p in products if p.has_critical}
    uncertain = {p.row for p in products if p.classification and not p.ai_applied}
    assert data == {9, 15, 19, 22, 27, 29, 35, 36, 37, 39}
    assert uncertain == {30, 31, 32, 33}
    assert review == data | uncertain
    assert {p.row for p in products if p.duplicate_of} == {38, 40, 41}


def test_below_threshold_changes_nothing(tmp_path):
    products = {p.row: p for p in run(tmp_path).products}
    organizer = products[30]                                  # pewność 48%, w pliku "Pozostałe"
    assert organizer.classification.confidence < 0.8
    assert organizer.category is None and organizer.final_name == organizer.name
    assert category_outcome(organizer) == "review"
    gloves = products[33]                                     # kategoria z drzewa, AI niepewne
    assert gloves.category == "Ogród > Narzędzia ogrodowe"   # zostaje z pliku, ale wiersz czeka na człowieka
    assert gloves.status is Status.REVIEW


def test_above_threshold_is_applied_automatically(tmp_path):
    products = {p.row: p for p in run(tmp_path).products}
    assert products[2].category == "Narzędzia > Ręczne" and category_outcome(products[2]) == "filled"
    assert products[20].category == "Ogród > Narzędzia ogrodowe"      # sekator: z działu Narzędzia do Ogrodu
    assert category_outcome(products[20]) == "fixed"
    assert products[3].final_name == "Wkrętarka akumulatorowa 18 V, 2 akumulatory, walizka"
    assert products[3].status is Status.READY


@pytest.mark.parametrize("threshold", [0.0, 0.5, 0.9, 1.0])
def test_sums_hold_for_any_threshold(tmp_path, threshold):
    config = load_config(DEMO / "mapping.yaml")
    config.ai.confidence_threshold = threshold
    assert_sums(run(tmp_path, config).summary)


def test_sums_hold_without_ai(tmp_path):
    result = run(tmp_path, mode="mock")
    assert result.mode == "mock"
    assert_sums(result.summary)


def test_replay_never_reuses_answer_for_another_product(tmp_path):
    config = load_config(DEMO / "mapping.yaml")
    data = json.loads((DEMO / "ai_odpowiedzi.json").read_text(encoding="utf-8"))
    for rec in data["odpowiedzi"]:
        if rec["id"] == 2:
            rec["name"] = "inny produkt"
    fake = tmp_path / "ai.json"
    fake.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    config.ai.replay_file = str(fake)
    products = {p.row: p for p in run(tmp_path, config).products}
    assert products[2].classification is None
    assert products[2].status is Status.REVIEW
    assert "plik wejściowy się zmienił" in products[2].review_reasons[0]


def test_replay_answers_cover_every_row_sent_to_ai(tmp_path):
    result = run(tmp_path)
    assert all(p.classification is not None for p in result.products if p.duplicate_of is None)


def test_price_out_of_range_is_a_data_error():
    config = load_config(DEMO / "mapping.yaml")
    base = {"sku": "X-1", "ean": "5901234123457", "name": "Stolik", "weight": "6 kg", "category": None,
            "description": ""}
    too_high = validate_row(SourceRow(2, {**base, "price": "8999,00"}), config)
    assert [i.code for i in too_high.issues if i.is_critical] == ["CENA_POZA_ZAKRESEM"]
    ok = validate_row(SourceRow(2, {**base, "price": "899,00"}), config)
    assert ok.price == Decimal("899.00") and not ok.has_critical


def test_published_numbers_match_the_run(tmp_path):
    """Dane strony (demo/data/01.json) i tabela w README pokazują te same liczby co przebieg."""
    s = run(tmp_path).summary
    page = json.loads((DEMO / "data" / "01.json").read_text(encoding="utf-8"))["summary"]
    for key in EXPECTED:
        assert page[key] == getattr(s, key), key
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    row = re.search(r"^\| `produkty_sklep\.xlsx` \|(.+)\|$", readme, flags=re.M)
    assert row, "brak wiersza z wynikiem w README"
    numbers = [int(x) for x in re.findall(r"\d+", row.group(1))]
    assert numbers == [s.rows_in, s.ready, s.review, s.skipped, s.cat_filled, s.cat_fixed, s.cat_kept,
                       s.cat_review, s.names_ai]
