import hashlib
import json
import math
import time
from pathlib import Path
import requests

YANDEX_EMBEDDING_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/textEmbedding"
DOC_MODEL = "text-search-doc/latest"
QUERY_MODEL = "text-search-query/latest"
REQUEST_TIMEOUT = 30

BASE_DIR = Path(__file__).resolve().parent


def _resolve_embeddings_path() -> Path:
    """Хранит кэш векторов рядом с questions.xlsx в папке Data/."""
    candidates = [
        BASE_DIR.parent / "Data",
        BASE_DIR / "Data",
        BASE_DIR / "Source" / "Data",
    ]
    for folder in candidates:
        if folder.is_dir():
            return folder / "embeddings.json"
    return candidates[0] / "embeddings.json"


DEFAULT_CACHE_PATH = _resolve_embeddings_path()


def _make_row_text(question: str, answer: str) -> str:
    """
    Объединяет вопрос и ответ для индексации, чтобы вектор учитывал
    термины и синонимы из обоих столбцов.
    """
    return f"Вопрос: {question.strip()}\nОтвет: {answer.strip()}"


def _make_row_hash(question: str, answer: str) -> str:
    """Хэш содержимого строки: если в Excel поправят текст, вектор пересчитается сам."""
    raw = _make_row_text(question, answer).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_embedding(
    api_key: str,
    folder_id: str,
    text: str,
    is_query: bool = False,
) -> list[float] | None:
    """
    Получает векторное представление текста от Yandex Cloud.
    is_query=False -> text-search-doc (для строк базы Excel)
    is_query=True  -> text-search-query (для вопроса студента)
    """
    model_name = QUERY_MODEL if is_query else DOC_MODEL
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Api-Key {api_key}",
        "x-folder-id": folder_id,
    }
    payload = {
        "modelUri": f"emb://{folder_id}/{model_name}",
        "text": text.strip(),
    }

    try:
        response = requests.post(
            YANDEX_EMBEDDING_URL,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )
        if not response.ok:
            print(
                f"[Vector] Ошибка API ({response.status_code}): {response.text}"
            )
            return None

        data = response.json()
        embedding = data.get("embedding")
        if isinstance(embedding, list) and embedding:
            return [float(x) for x in embedding]
        return None
    except requests.RequestException as exc:
        print(f"[Vector] Ошибка сети при запросе эмбеддинга: {exc}")
        return None
    except (ValueError, TypeError) as exc:
        print(f"[Vector] Ошибка разбора ответа эмбеддинга: {exc}")
        return None


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Вычисляет косинусное сходство двух векторов (обычно от 0 до 1)."""
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0

    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _load_cache(cache_path: Path) -> dict[str, list[float]]:
    if not cache_path.exists():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[Vector] Не удалось прочитать кэш {cache_path.name}, пересоздаю: {exc}")
    return {}


def _save_cache(cache_path: Path, cache: dict[str, list[float]]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(cache, ensure_ascii=False),
        encoding="utf-8",
    )


def sync_embeddings(
    api_key: str,
    folder_id: str,
    rows: list[dict],
    cache_path: Path = DEFAULT_CACHE_PATH,
) -> list[dict]:
    """
    При запуске бота проверяет все строки Excel:
    - для уже проиндексированных берёт вектор из Data/embeddings.json;
    - для новых или изменённых запрашивает вектор в Yandex API и сохраняет кэш;
    - удаляет из кэша устаревшие записи, которых больше нет в Excel.

    Возвращает список словарей с добавленным полем "embedding".
    """
    old_cache = _load_cache(cache_path)
    new_cache: dict[str, list[float]] = {}
    indexed_rows: list[dict] = []

    computed_count = 0
    reused_count = 0

    for item in rows:
        question = item["question"]
        answer = item["answer"]
        row_hash = _make_row_hash(question, answer)

        vector = old_cache.get(row_hash)
        if isinstance(vector, list) and vector:
            reused_count += 1
        else:
            print(f"[Vector] Индексирую строку {item.get('row', '?')}: {question[:60]}...")
            doc_text = _make_row_text(question, answer)
            vector = get_embedding(api_key, folder_id, doc_text, is_query=False)
            if not vector:
                print(f"[Vector] Пропуск строки {item.get('row', '?')} — не удалось получить вектор.")
                continue
            computed_count += 1
            # Небольшая пауза, чтобы не упираться в лимит запросов/сек на больших таблицах
            time.sleep(0.15)

        new_cache[row_hash] = vector
        indexed_item = dict(item)
        indexed_item["embedding"] = vector
        indexed_rows.append(indexed_item)

    if computed_count > 0 or len(new_cache) != len(old_cache):
        _save_cache(cache_path, new_cache)
        print(f"[Vector] Кэш обновлён и сохранён в {cache_path}")

    print(
        f"[Vector] Индексация завершена: из кэша — {reused_count}, "
        f"вычислено новых — {computed_count}, всего в поиске — {len(indexed_rows)}."
    )
    return indexed_rows


def rank_questions(
    api_key: str,
    folder_id: str,
    user_question: str,
    indexed_rows: list[dict],
    top_n: int = 15,
) -> list[dict]:
    """
    Переводит вопрос студента в вектор (text-search-query) и возвращает
    TOP-N самых близких по смыслу вопросов с оценкой сходства.
    """
    if not indexed_rows:
        return []

    query_vec = get_embedding(api_key, folder_id, user_question, is_query=True)
    if not query_vec:
        return []

    scored: list[dict] = []
    for item in indexed_rows:
        doc_vec = item.get("embedding")
        if not doc_vec:
            continue
        sim = cosine_similarity(query_vec, doc_vec)
        scored.append(
            {
                "row": item.get("row"),
                "question": item["question"],
                "answer": item["answer"],
                "similarity": round(sim, 4),
            }
        )

    scored.sort(key=lambda x: x["similarity"], reverse=True)
    return scored[:top_n]


def find_top_matches(
    api_key: str,
    folder_id: str,
    user_question: str,
    indexed_rows: list[dict],
    top_n: int = 15,
) -> list[list[str]]:
    """
    Возвращает двумерный массив TOP-15 вида [[вопрос, ответ], ...]
    для передачи в Alisa_gpt.evaluate_candidates().
    """
    ranked = rank_questions(api_key, folder_id, user_question, indexed_rows, top_n=top_n)
    return [[item["question"], item["answer"]] for item in ranked]


# ==========================================================
# ЛОКАЛЬНЫЙ ТЕСТ ВЕКТОРНОГО ПОИСКА (НА РАЗГОВОРНЫХ ЗАПРОСАХ)
# ==========================================================
if __name__ == "__main__":
    from settings_manager import load_or_create_alisa_settings
    from excel_handler import load_questions

    api_key, folder_id = load_or_create_alisa_settings()
    rows = load_questions()

    print("=== 1. Синхронизация векторов с Excel ===")
    indexed = sync_embeddings(api_key, folder_id, rows)

    test_queries = [
        "Начальник зажал бабки за летнюю практику",
        "Отпустят ли с работы на сессию сдавать экзамены?",
        "Сколько максимум можно пахать в день школьнику или студенту?",
    ]

    print("\n=== 2. Поиск по разговорным формулировкам (без совпадения слов) ===")
    for q in test_queries:
        print(f"\nЗапрос: «{q}»")
        top = rank_questions(api_key, folder_id, q, indexed, top_n=3)
        for idx, item in enumerate(top, start=1):
            print(f"  {idx}. [{item['similarity']:.3f}] {item['question']}")