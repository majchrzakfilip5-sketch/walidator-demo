"""Eksport wyników dla strony statycznej i złożenie strony.

Uruchamia pełny przebieg narzędzia na pliku przykładowym z profilu demo/ i zapisuje:
  demo/data/index.json        lista plików i metadane eksportu
  demo/data/<id>.json         podsumowanie, każdy wiersz (przed / po / źródło zmiany / problemy / AI),
                              logi przebiegu
  demo/downloads/<id>/        clean_import.csv, error_report.xlsx, manual_review.xlsx, plik wejściowy,
                              zapisane odpowiedzi AI
a potem składa stronę: powłoka web/ + profil demo/ -> site/ (scripts/build_site.py) i wpisuje w nią
liczby, wiersze podglądu (hero) i schemat, żeby były widoczne od pierwszej klatki, także bez JavaScriptu.

Strona czyta wyłącznie te pliki: bez backendu, bez kluczy i bez wywołań API.

  python scripts/export_web.py               # AI: odpowiedzi zapisane wcześniej (tryb replay, domyślnie)
  python scripts/export_web.py --ai live     # AI na żywo (wymaga LLM_API_KEY w .env)
  python scripts/export_web.py --ai mock     # bez AI: reguły słownikowe
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from build_site import build  # noqa: E402
from walidator import fmt  # noqa: E402
from walidator.config import AppConfig, load_config, load_llm_settings  # noqa: E402
from walidator.issues import Severity  # noqa: E402
from walidator.master import KEY_LABELS  # noqa: E402
from walidator.models import Product, Status  # noqa: E402
from walidator.parsers import clean_text  # noqa: E402
from walidator.pipeline import AI_CODES, RunResult, category_outcome, run_pipeline  # noqa: E402

PROFILE = ROOT / "demo"
SITE = ROOT / "site"
HERO_SAMPLE = "01"
# (id, plik, etykieta, krótka etykieta, opis)
SAMPLES = [
    ("01", "produkty_sklep.xlsx", "Sklep: dom i majsterkowanie", "Dom i majsterkowanie",
     "Połowa kategorii pusta, reszta pomieszana; skróty w nazwach, błędne EAN, dziwne ceny, braki wag, duplikaty."),
]
SEVERITY_KEY = {Severity.CRITICAL: "critical", Severity.WARNING: "warning", Severity.FIXED: "fixed"}
STATUS_KEY = {Status.READY: "ready", Status.REVIEW: "review", Status.SKIPPED: "skipped"}
FROM_MASTER = {"ean": "EAN_Z_KARTOTEKI", "weight": "WAGA_Z_KARTOTEKI", "size": "ROZMIAR_Z_KARTOTEKI",
               "color": "KOLOR_Z_KARTOTEKI", "name": "NAZWA_Z_KARTOTEKI"}
# Kolumny strony biorą się z mapping.yaml: są tylko te pola, które wdrożenie ma, pod jego nazwami.
KOLEJNOSC = ("name", "ean", "size", "color", "weight", "price", "delivery", "category")


def pola(config: AppConfig) -> list[tuple[str, str]]:
    zdefiniowane = config.source.fields
    return [(k, zdefiniowane[k].label) for k in KOLEJNOSC if k in zdefiniowane]


# --- wiersz po wierszu: wartość w pliku, wartość po walidacji, źródło zmiany ------------------

def _fixed(p: Product, field: str) -> bool:
    return any(i.field == field and i.severity is Severity.FIXED for i in p.issues)


def _has(p: Product, code: str) -> bool:
    return any(i.code == code for i in p.issues)


def _after(p: Product, key: str) -> tuple[str, str | None]:
    """Wartość po walidacji i to, co ją zmieniło: "reguła", "kartoteka", "cennik", "AI" albo None.
    Dla kategorii poniżej progu pewności zwraca propozycję AI (komórka jest wtedy "do sprawdzenia")."""
    if key in FROM_MASTER and _has(p, FROM_MASTER[key]):
        value = {"name": p.name, "ean": p.ean or "", "weight": f"{p.weight_g} g" if p.weight_g else "",
                 "size": p.size or "", "color": p.color or ""}[key]
        return value, "kartoteka"
    if key == "name":
        if _has(p, "NAZWA_Z_AI"):
            return p.final_name, "AI"
        return p.name, "reguła" if p.name != p.original["name"] else None
    if key == "ean":
        return p.ean or "", "reguła" if _fixed(p, "ean") else None
    if key == "weight":
        return (f"{p.weight_g} g" if p.weight_g else ""), "reguła" if _fixed(p, "weight") else None
    if key == "price":
        value = fmt.num(p.price, 2) if p.price is not None else ""
        return value, "cennik" if _has(p, "CENA_Z_CENNIKA") else "reguła" if _fixed(p, "price") else None
    if key == "size":
        return p.size or "", "reguła" if _fixed(p, "size") else None
    if key == "color":
        return p.color or "", "reguła" if _fixed(p, "color") else None
    if key == "delivery":
        return (p.delivery.isoformat() if p.delivery else ""), "reguła" if _fixed(p, "delivery") else None
    if key == "category":
        if _has(p, "PROPOZYCJA_AI_PONIZEJ_PROGU"):
            return p.classification.category, "AI"
        value = p.category or ""
        if value == p.original["category"]:
            return value, None
        if _has(p, "KATEGORIA_UZUPELNIONA_AI") or _has(p, "KATEGORIA_ZMIENIONA_AI"):
            return value, "AI"
        if p.in_master:
            return value, "kartoteka"
        return value, "reguła" if _fixed(p, "category") else None
    raise KeyError(key)


def row_record(p: Product, config: AppConfig) -> dict:
    cells = []
    for key, label in pola(config):
        before = p.original[key]
        after, source = _after(p, key)
        field_issues = [i for i in p.issues if i.field == key]
        if any(i.is_critical for i in field_issues):
            state = "error"
        elif any(i.severity is Severity.WARNING for i in field_issues):
            state = "warning"
        elif source and before != after:
            state = "changed"
        else:
            state = "same"
        cells.append({"key": key, "label": label, "before": before, "after": after,
                      "source": source if source and before != after else None,
                      "state": state})
    c = p.classification
    return {
        "row": p.row,
        "sku": p.sku,
        "status": STATUS_KEY[p.status],
        "name": p.final_name or p.original["name"] or "(brak nazwy)",
        "summary": row_summary(p, cells, config),
        "cells": cells,
        "issues": [{"severity": SEVERITY_KEY[i.severity], "title": i.title, "field": config.source.label(i.field),
                    "detail": i.detail, "fix": i.fix or ""}
                   for i in sorted(p.issues, key=lambda i: ["critical", "warning", "fixed"].index(SEVERITY_KEY[i.severity]))],
        "ai": {"category": c.category, "name": c.normalized_name, "confidence": c.confidence,
               "reasoning": c.reasoning, "segment": c.segment, "applied": p.ai_applied,
               "name_changed": _has(p, "NAZWA_Z_AI")} if c else None,
        "category_outcome": category_outcome(p),
        "data_error": p.has_critical and p.status is Status.REVIEW,
        "fixed": any(i.severity is Severity.FIXED for i in p.issues),
        "reasons": p.all_review_reasons if p.status is Status.REVIEW else [],
        "master": [KEY_LABELS[k] for k in p.master_keys] if p.in_master else None,
        "to_ai": p.classification is not None or (not p.in_master and p.duplicate_of is None and bool(p.name)),
        "duplicate_of": p.duplicate_of,
    }


def _short(category: str) -> str:
    """"Ogród > Doniczki" -> "Doniczki": w wąskiej kolumnie wystarczy kategoria bez działu."""
    return category.split(" > ")[-1]


def row_summary(p: Product, cells: list[dict], config: AppConfig) -> str:
    """Jedna linia pod nazwą wiersza na liście: co się z nim stało."""
    if p.status is Status.SKIPPED:
        return f"identyczny z wierszem {p.duplicate_of}: pominięty"
    if p.has_critical:
        first = next(i for i in p.issues if i.is_critical)
        more = sum(i.is_critical for i in p.issues) - 1
        return first.title + (f" (+{more})" if more else "")
    c = p.classification
    if p.status is Status.REVIEW:
        if c and not p.ai_applied:
            return f"AI niepewne: {_short(c.category)}, {fmt.percent(c.confidence)}"
        return p.review_reasons[0] if p.review_reasons else "brak odpowiedzi AI"
    parts = []
    if c and p.ai_applied:
        what = {"filled": "kategoria", "fixed": "nowa kategoria", "kept": "kategoria OK"}.get(category_outcome(p), "")
        parts.append(f"AI: {what} {fmt.percent(c.confidence)}" + (" + nazwa" if _has(p, "NAZWA_Z_AI") else ""))
    parts += [f"{x['before']} → {x['after']}" for x in cells
              if x["source"] == "reguła" and x["key"] in ("weight", "price") and x["before"] != x["after"]]
    opis = ""
    for czesc in parts:
        kandydat = f"{opis}, {czesc}" if opis else czesc
        if len(kandydat) > 40 and opis:
            break
        opis = kandydat
    return opis or "bez zmian"


def review_groups(products: list[Product]) -> list[dict]:
    """Wiersze do ręcznej weryfikacji pogrupowane według powodu (najliczniejsze grupy najpierw)."""
    groups: dict[str, list[int]] = {}
    for p in products:
        if p.status is not Status.REVIEW:
            continue
        if p.has_critical:
            titles = [i.title for i in p.issues if i.is_critical]
        else:
            titles = [r.split(" (")[0].split(":")[0] for r in p.review_reasons] or ["brak odpowiedzi AI"]
        for t in dict.fromkeys(titles):
            groups.setdefault(t[:1].upper() + t[1:], []).append(p.row)
    return [{"title": t, "rows": rows} for t, rows in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[1][0]))]


# --- budowa JSON ----------------------------------------------------------------------------

def sample_payload(sample_id: str, label: str, result: RunResult, config: AppConfig) -> dict:
    s = result.summary
    products = result.products
    rows = [row_record(p, config) for p in products]
    labels = dict(pola(config))
    ai_changes = Counter(labels[c["key"]] for r in rows for c in r["cells"]
                         if c.get("source") == "AI" and c["state"] == "changed")
    outcomes: dict[str, list[int]] = {"filled": [], "fixed": [], "kept": [], "review": []}
    for p in products:
        o = category_outcome(p)
        if o:
            outcomes[o].append(p.row)
    rule_fixes = [i for p in products for i in p.issues
                  if i.severity is Severity.FIXED and i.code not in AI_CODES and i.code != "DUPLIKAT_WIERSZA"]
    return {
        "id": sample_id,
        "file": result.source.name,
        "label": label,
        "run": {
            "recorded_at": result.started_at.isoformat(timespec="seconds"),
            "mode": result.mode,
            "model": result.model,
            "duration_s": round(result.duration_s, 2),
            "cost_usd": round(result.cost_usd, 6),
            "cost_pln": round(result.cost_pln, 6),
            "requests": result.usage.requests,
            "threshold": config.ai.confidence_threshold,
        },
        "summary": {
            "rows_in": s.rows_in, "ready": s.ready, "review": s.review, "review_data": s.review_data,
            "review_ai": s.review - s.review_data,
            "fixed_rows": s.fixed_rows, "critical": s.critical_issues, "warnings": s.warnings, "fixes": s.fixes,
            "rule_fixes": s.rule_fixes, "ai_fixes": s.ai_fixes,
            "rule_fixed_rows": len({i.row for i in rule_fixes}),
            "sent_to_ai": s.sent_to_ai, "skipped": s.skipped, "in_master": s.in_master,
            "ai_applied": s.ai_applied, "ai_below": s.ai_below,
            "cat_filled": s.cat_filled, "cat_fixed": s.cat_fixed, "cat_kept": s.cat_kept,
            "cat_review": s.cat_review, "names_ai": s.names_ai,
            "cat_fixed_ai": sum(_has(p, "KATEGORIA_ZMIENIONA_AI") for p in products),
            "cat_fixed_rule": sum(category_outcome(p) == "fixed" and not _has(p, "KATEGORIA_ZMIENIONA_AI")
                                  for p in products),
            "cat_empty": sum(not clean_text(p.original["category"]) for p in products),
            "categories": len(config.ai.categories),
            "from_ai": sum(ai_changes.values()),
        },
        "category_rows": outcomes,
        "ai_changes": dict(ai_changes.most_common()),
        "fixes_by_field": dict(Counter(config.source.label(i.field) for i in rule_fixes).most_common()),
        "review_groups": review_groups(products),
        "log": [{"t": e.t, "kind": e.kind, "text": e.text} for e in result.log],
        "rows": rows,
        "downloads": {
            "input": f"downloads/{sample_id}/{result.source.name}",
            "csv": f"downloads/{sample_id}/{result.outputs['csv'].name}",
            "errors": f"downloads/{sample_id}/{result.outputs['errors'].name}",
            "review": f"downloads/{sample_id}/{result.outputs['review'].name}",
            "ai": f"downloads/{sample_id}/{Path(config.ai.replay_file).name}" if config.ai.replay_file else None,
        },
    }


def check_totals(payload: dict) -> None:
    """Liczby na stronie muszą się sumować. Jeśli nie, eksport się zatrzymuje."""
    s = payload["summary"]
    problems = []
    if s["ready"] + s["review"] + s["skipped"] != s["rows_in"]:
        problems.append("gotowe + weryfikacja + duplikaty != wiersze")
    if s["cat_filled"] + s["cat_fixed"] + s["cat_kept"] + s["cat_review"] != s["rows_in"] - s["skipped"]:
        problems.append("kategorie: uzupełnione + poprawione + bez zmian + do weryfikacji != wiersze bez duplikatów")
    if {k: len(v) for k, v in payload["category_rows"].items()} != {
            "filled": s["cat_filled"], "fixed": s["cat_fixed"], "kept": s["cat_kept"], "review": s["cat_review"]}:
        problems.append("listy wierszy kategorii nie zgadzają się z licznikami")
    if s["ai_applied"] + s["ai_below"] != s["sent_to_ai"]:
        problems.append("AI: powyżej + poniżej progu != wiersze wysłane do AI")
    if s["cat_fixed_ai"] + s["cat_fixed_rule"] != s["cat_fixed"]:
        problems.append("kategorie poprawione: AI + reguła != poprawione")
    if s["rule_fixes"] + s["ai_fixes"] != s["fixes"]:
        problems.append("poprawki reguł + AI != wszystkie poprawki")
    if sum(r["status"] == "review" for r in payload["rows"]) != s["review"]:
        problems.append("liczba wierszy do weryfikacji w tabeli != podsumowanie")
    if problems:
        raise SystemExit("Liczby się nie zgadzają: " + "; ".join(problems))


# --- hero strony: liczby i wiersze wpisane w HTML ----------------------------------

CHIP = {"ready": ("st--ready", "Gotowy", 3), "review": ("st--review", "Do weryfikacji", 2),
        "skipped": ("st--skip", "Pominięty", 1)}


def pick_hero_rows(rows: list[dict], count: int = 10) -> list[dict]:
    """Mieszanka, która od razu pokazuje, co robi narzędzie: kategorie uzupełnione i poprawione przez AI,
    nazwa od AI, błąd w danych, niepewna propozycja AI i pominięty duplikat."""
    ready = [r for r in rows if r["status"] == "ready"]
    filled = [r for r in ready if r["category_outcome"] == "filled"]
    fixed = [r for r in ready if r["category_outcome"] == "fixed" and any(
        c["key"] == "category" and c["source"] == "AI" for c in r["cells"])]
    named = [r for r in ready if r["ai"] and r["ai"]["name_changed"]]
    seen, data_errors = set(), []
    for r in rows:
        if r["data_error"] and r["summary"] not in seen:
            seen.add(r["summary"])
            data_errors.append(r)
    ai_review = [r for r in rows if r["status"] == "review" and not r["data_error"]]
    skipped = [r for r in rows if r["status"] == "skipped"]
    chosen: list[dict] = []
    for r in named[:2] + filled[:2] + fixed[:2] + ai_review[:2] + data_errors[:1] + skipped[:1] + ready:
        if r not in chosen:
            chosen.append(r)
        if len(chosen) == count:
            break
    return sorted(chosen, key=lambda r: r["row"])


def hero_rows_html(rows: list[dict]) -> str:
    out = []
    for r in rows:
        cls, label, tone = CHIP[r["status"]]
        out.append(
            f'<li class="ui-win__row" data-row><span class="ui-avatar" data-tone="{tone}">{r["row"]}</span>'
            f'<span class="ui-win__who">{html.escape(r["name"])}</span>'
            f'<span class="ui-win__sub">{html.escape(r["summary"])}</span>'
            f'<span class="ui-win__st {cls}" data-st>{label}</span>'
            f'<span class="ui-win__age">{html.escape(r["sku"])}</span></li>')
    return "\n                ".join(out)


# --- "Jak działa": schemat z liczbami pliku ------------------------------------------------

def diagram_spec(payload: dict) -> dict:
    """Plik i drzewo kategorii wchodzą do reguł (Python; reguły ujednolicają zapis kategorii), dalej AI wybiera
    kategorię z tego samego drzewa, na końcu trzy wyniki."""
    s = payload["summary"]
    rows = lambda n: fmt.plural(n, "wiersz", "wiersze", "wierszy")  # noqa: E731
    fixes = fmt.plural(s["fixes"], "zmiana", "zmiany", "zmian")
    return {
        "layout": "free",
        "controls": False,
        "alt": (f"Plik Excel z {fmt.plural(s['rows_in'], 'wierszem', 'wierszami', 'wierszami')} trafia do reguł "
                f"w Pythonie, a potem do AI, które wybiera kategorię z drzewa {s['categories']} kategorii sklepu. "
                f"Wynik: {rows(s['ready'])} do importu, {rows(s['review'])} do ręcznej weryfikacji, "
                f"{rows(s['skipped'])} pominięte jako duplikaty, a raport opisuje {fixes}."),
        "nodes": [
            {"id": "plik", "label": "Plik Excel", "icon": "xlsx", "sub": rows(s["rows_in"]), "role": "input", "kind": "card", "kindCompact": "tile",
             "at": [0.15, 0.5], "atCompact": [0.27, 0.1]},
            {"id": "drzewo", "label": "Drzewo kategorii", "icon": "ui:database",
             "sub": fmt.plural(s["categories"], "kategoria", "kategorie", "kategorii"), "role": "input", "kind": "card", "kindCompact": "tile",
             "at": [0.4, 0.17], "atCompact": [0.73, 0.1]},
            {"id": "reguly", "label": "Reguły", "icon": "python", "role": "core", "at": [0.4, 0.5],
             "atCompact": [0.5, 0.32]},
            {"id": "ai", "label": "AI", "icon": "ui:sparkles", "role": "core", "at": [0.62, 0.5],
             "atCompact": [0.5, 0.54]},
            {"id": "import", "label": "Import do sklepu", "icon": "ui:package-check", "sub": rows(s["ready"]), "kind": "card", "kindCompact": "tile",
             "done": True, "at": [0.86, 0.25], "atCompact": [0.18, 0.84]},
            {"id": "weryfikacja", "label": "Weryfikacja", "icon": "ui:user-check", "sub": rows(s["review"]), "kind": "card", "kindCompact": "tile",
             "done": True, "at": [0.86, 0.5], "atCompact": [0.5, 0.84]},
            {"id": "raport", "label": "Raport zmian", "icon": "ui:clipboard-list", "sub": fixes, "kind": "card", "kindCompact": "tile",
             "done": True, "at": [0.86, 0.75], "atCompact": [0.82, 0.84]},
        ],
        "edges": [
            {"from": "plik", "to": "reguly"},
            {"from": "drzewo", "to": "reguly"},
            {"from": "reguly", "to": "ai"},
            {"from": "ai", "to": "import", "curve": "elbow"},
            {"from": "ai", "to": "weryfikacja"},
            {"from": "ai", "to": "raport", "curve": "elbow"},
        ],
    }


def _verb(n: int, one: str, many: str) -> str:
    """Zgoda czasownika z liczebnikiem: 1 i 5+ "trafia", 2-4 (bez 12-14) "trafiają"."""
    return many if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else one


def page_facts(payload: dict) -> dict[str, str]:
    s = payload["summary"]
    thr = fmt.percent(payload["run"]["threshold"])
    return {
        **{k: str(v) for k, v in s.items()},
        "file": payload["file"],
        "threshold": thr,
        "lead": (f"Z {s['rows_in']} wierszy {s['ready']} {_verb(s['ready'], 'trafia', 'trafiają')} od razu do importu, "
                 f"{s['review']} do ręcznej weryfikacji, a "
                 + fmt.plural(s["skipped"], "duplikat zostaje pominięty", "duplikaty zostają pominięte",
                              "duplikatów zostaje pominiętych") + "."),
        "fixes_phrase": fmt.plural(s["rule_fixes"], "poprawka formatu", "poprawki formatu", "poprawek formatu"),
        "cat_phrase": f"{s['cat_filled']} uzupełnionych, {s['cat_fixed']} poprawionych",
        "ai_phrase": f"{s['cat_review']} poniżej progu {thr}",
        "ready_rows": f"{s['ready']} do importu",
        "review_rows": f"{s['review']} do weryfikacji",
        "skipped_rows": fmt.plural(s["skipped"], "duplikat pominięty", "duplikaty pominięte", "duplikatów pominiętych"),
    }


def update_page(page: Path, payload: dict) -> None:
    text = page.read_text(encoding="utf-8")
    for key, value in page_facts(payload).items():
        text = re.sub(rf'(data-fact="{key}"[^>]*>)[^<]*(<)', lambda m: f"{m.group(1)}{html.escape(value)}{m.group(2)}", text)
    rows = hero_rows_html(pick_hero_rows(payload["rows"]))
    text = re.sub(r"(<!-- hero-rows -->).*?(<!-- /hero-rows -->)",
                  lambda m: f"{m.group(1)}\n                {rows}\n                {m.group(2)}", text, flags=re.S)
    spec = json.dumps(diagram_spec(payload), ensure_ascii=False)
    text = re.sub(r'(<script type="application/json" id="how-diagram">).*?(</script>)',
                  lambda m: f"{m.group(1)}{spec}{m.group(2)}", text, flags=re.S)
    page.write_text(text, encoding="utf-8", newline="\n")


# --- pomocnicze -------------------------------------------------------------------------------

def repo_url(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    try:
        url = subprocess.run(["git", "config", "--get", "remote.origin.url"], cwd=ROOT, capture_output=True,
                             text=True, check=False).stdout.strip()
    except OSError:
        return None
    if url.startswith("git@github.com:"):
        url = "https://github.com/" + url.removeprefix("git@github.com:")
    return url.removesuffix(".git") or None


def assert_no_secret(paths: list[Path], secret: str | None) -> None:
    """Klucz API nie może trafić do plików strony. Sprawdzamy bajty każdego zapisanego pliku."""
    if not secret:
        return
    needle = secret.encode()
    leaked = [p for p in paths if p.is_file() and needle in p.read_bytes()]
    if leaked:
        for p in paths:
            if p.is_file():
                p.unlink(missing_ok=True)
        raise SystemExit(f"Przerwano: klucz API znaleziony w {', '.join(str(p) for p in leaked)}.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Eksport wyników i złożenie strony (demo/ -> site/).")
    parser.add_argument("--ai", choices=("replay", "live", "mock"), default="replay",
                        help="źródło odpowiedzi AI (domyślnie replay: zapisane wcześniej, bez API)")
    parser.add_argument("--repo-url", default=None, help="adres repozytorium (domyślnie z git remote origin)")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    config = load_config(PROFILE / "mapping.yaml")
    settings = load_llm_settings(config.ai)
    data_dir, downloads_dir = PROFILE / "data", PROFILE / "downloads"
    shutil.rmtree(downloads_dir, ignore_errors=True)
    shutil.rmtree(data_dir, ignore_errors=True)
    data_dir.mkdir(parents=True)
    written: list[Path] = []
    index = {"generated_at": datetime.now().isoformat(timespec="seconds"), "repo_url": repo_url(args.repo_url),
             "samples": []}
    hero = None

    with tempfile.TemporaryDirectory() as tmp:
        for sample_id, filename, label, short, description in SAMPLES:
            source = PROFILE / filename
            result = run_pipeline(source, config, settings, output_dir=Path(tmp) / sample_id, ai_mode=args.ai)
            target = downloads_dir / sample_id
            target.mkdir(parents=True, exist_ok=True)
            files = [source, result.outputs["csv"], result.outputs["errors"], result.outputs["review"]]
            if config.ai.replay_file:
                files.append(Path(config.ai.replay_file))
            for path in files:
                written.append(Path(shutil.copy2(path, target / path.name)))
            payload = sample_payload(sample_id, label, result, config)
            check_totals(payload)
            data_path = data_dir / f"{sample_id}.json"
            data_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                 newline="\n")
            written.append(data_path)
            if sample_id == HERO_SAMPLE:
                hero = payload
            index["samples"].append({"id": sample_id, "file": filename, "label": label, "short": short,
                                     "description": description, "rows": result.summary.rows_in})
            s = result.summary
            print(f"{filename:<24} wejście {s.rows_in} | gotowe {s.ready} | weryfikacja {s.review} "
                  f"(błędy w danych {s.review_data}, AI poniżej progu {s.review - s.review_data}) | "
                  f"duplikaty {s.skipped} | kategorie: uzupełnione {s.cat_filled}, poprawione {s.cat_fixed}, "
                  f"bez zmian {s.cat_kept}, do weryfikacji {s.cat_review} | nazwy od AI {s.names_ai} | {result.mode}")

    index_path = data_dir / "index.json"
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    written.append(index_path)

    build(str(PROFILE), str(SITE))
    update_page(SITE / "index.html", hero)
    written += [p for p in SITE.rglob("*") if p.is_file() and ".vercel" not in p.parts]
    assert_no_secret(written, settings.api_key)
    print(f"Zapisano dane w {PROFILE.relative_to(ROOT)}/ i stronę w {SITE.relative_to(ROOT)}/ "
          f"(sprawdzono: brak klucza API w plikach)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
