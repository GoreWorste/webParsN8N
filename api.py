import json
import os
import threading
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, BackgroundTasks, Query
from fastapi.responses import JSONResponse

app = FastAPI(title="News Parser API", version="1.0.0")

_lock = threading.Lock()
_parsing = False
_last_error: Optional[str] = None
_last_result: List[dict] = []


def _news_file_path() -> Path:
    return Path(f"news_{date.today()}.json")


def _load_from_file() -> List[dict]:
    path = _news_file_path()
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []


def _run_parser(max_results: int, query: str, fetch_full_text: bool) -> None:
    global _parsing, _last_error, _last_result
    try:
        from news_parser import NewsParser
        with NewsParser(headless=True) as parser:
            items = parser.search(
                query=query,
                max_results_per_site=max_results,
                filter_by_query=bool(query),
                fetch_full_text=fetch_full_text,
            )
        result = [asdict(item) for item in items]
        with _lock:
            _last_result = result
            _last_error = None
        path = _news_file_path()
        path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        with _lock:
            _last_error = str(exc)
    finally:
        with _lock:
            _parsing = False


@app.get("/health")
def health():
    return {
        "status": "ok",
        "parsing": _parsing,
        "last_error": _last_error,
        "cached_count": len(_last_result) or len(_load_from_file()),
    }


@app.post("/parse")
def trigger_parse(
    background_tasks: BackgroundTasks,
    max_results: int = Query(default=300, ge=1, le=1000),
    query: str = Query(default=""),
    fetch_full_text: bool = Query(default=True),
):
    """Запустить парсинг в фоне. Результат будет доступен через GET /news."""
    global _parsing
    with _lock:
        if _parsing:
            return JSONResponse({"status": "already_running"}, status_code=409)
        _parsing = True

    background_tasks.add_task(_run_parser, max_results, query, fetch_full_text)
    return {"status": "started", "message": "Парсинг запущен. Проверяйте GET /news"}


@app.get("/news")
def get_news(query: Optional[str] = Query(default=None)):
    """Вернуть последние новости. Если есть query — фильтрация по заголовку/тексту."""
    with _lock:
        data = list(_last_result)

    if not data:
        data = _load_from_file()

    if query:
        q = query.lower()
        data = [
            item for item in data
            if q in (item.get("title") or "").lower()
            or q in (item.get("content") or "").lower()
            or q in (item.get("snippet") or "").lower()
        ]

    return {
        "count": len(data),
        "parsing_in_progress": _parsing,
        "news": data,
    }
