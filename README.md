# News Parser — РБК + Первый канал

Парсер новостей на базе Selenium с AdBlock, обёрнутый в HTTP API. Поддерживает запуск локально на Linux и через Docker с интеграцией в [n8n](https://n8n.io).

---

## Что делает проект

- Открывает Chrome в headless-режиме (без графического интерфейса)
- Парсит новости с **РБК** и **Первого канала** через Selenium
- AdBlock отключает рекламу и трекеры во время парсинга
- Сохраняет результат в JSON-файл `news_YYYY-MM-DD.json`
- Предоставляет HTTP API для интеграции с внешними сервисами (n8n, Zapier и др.)

### Структура проекта

```
news_parser.py        # Основной парсер (Selenium + Chrome)
api.py                # HTTP API обёртка (FastAPI)
bot.py                # Telegram-бот (опционально)
allowed_sites.json    # Настройки сайтов для парсинга
requirements.txt      # Python-зависимости
Dockerfile            # Образ для Docker
docker-compose.yml    # Запуск в Docker (парсер API)
run_linux.sh          # Скрипт быстрого запуска на Linux
setup_linux.sh        # Установка зависимостей на Linux
```

---

## Требования

| Способ запуска | Что нужно |
|---|---|
| Локально (Linux) | Python 3.12+, Google Chrome |
| Docker | Docker + Docker Compose |

---

## Способ 1 — Docker (рекомендуется)

Самый простой способ. Не нужно ничего устанавливать вручную.

### 1. Клонировать репозиторий

```bash
git clone https://github.com/your-username/selenium_parser.git
cd selenium_parser
```

### 2. Собрать и запустить

```bash
docker compose up --build -d
```

Контейнер запустится, API будет доступно на порту **8080**.

### 3. Проверить что работает

```bash
curl http://localhost:8080/health
```

Ожидаемый ответ:
```json
{"status": "ok", "parsing": false, "last_error": null, "cached_count": 0}
```

### 4. Запустить парсинг

```bash
curl -X POST "http://localhost:8080/parse"
```

### 5. Получить новости

```bash
curl http://localhost:8080/news
```

Парсинг занимает **2–5 минут** (Chrome скачивает страницы в фоне). Пока парсинг идёт, `parsing_in_progress: true`.

### Остановка

```bash
docker compose down
```

---

## Способ 2 — Локально на Linux (Ubuntu/Debian)

### 1. Клонировать репозиторий

```bash
git clone https://github.com/your-username/selenium_parser.git
cd selenium_parser
```

### 2. Запустить установку и парсер одной командой

```bash
bash run_linux.sh
```

Скрипт автоматически:
- Установит системные зависимости (Chrome, библиотеки)
- Создаст виртуальное окружение `.venv`
- Установит Python-пакеты
- Запустит парсер

Результат сохранится в файл `news_YYYY-MM-DD.json`.

### Ручной запуск API (без Docker)

```bash
# Активировать окружение
source .venv/bin/activate

# Запустить API сервер
PARSER_HEADLESS=1 uvicorn api:app --host 0.0.0.0 --port 8080
```

---

## HTTP API — эндпоинты

Сервер запущен на `http://localhost:8080`.

### `GET /health` — состояние сервиса

```bash
curl http://localhost:8080/health
```

```json
{
  "status": "ok",
  "parsing": false,
  "last_error": null,
  "cached_count": 11
}
```

---

### `POST /parse` — запустить парсинг

Парсинг запускается **в фоне**, запрос возвращается сразу.

```bash
curl -X POST "http://localhost:8080/parse"
```

Параметры (опционально):

| Параметр | По умолчанию | Описание |
|---|---|---|
| `max_results` | `300` | Максимум новостей с каждого сайта |
| `query` | `` | Поисковый запрос (пусто = все новости) |
| `fetch_full_text` | `true` | Загружать полный текст статей |

Пример с параметрами:
```bash
curl -X POST "http://localhost:8080/parse?query=доллар&max_results=50"
```

---

### `GET /news` — получить новости

```bash
curl http://localhost:8080/news
```

С фильтрацией по ключевому слову:
```bash
curl "http://localhost:8080/news?query=доллар"
```

Ответ:
```json
{
  "count": 11,
  "parsing_in_progress": false,
  "news": [
    {
      "source": "RBC Short News",
      "title": "ЦБ поднял курс доллара выше ₽80",
      "url": "https://www.rbc.ru/...",
      "snippet": "Краткое описание...",
      "content": "Полный текст статьи..."
    }
  ]
}
```

---

### Swagger UI (документация API)

После запуска откройте в браузере:

```
http://localhost:8080/docs
```

---

## Интеграция с n8n

### Вариант 1: запускать парсинг по расписанию

1. Откройте n8n → **New Workflow**
2. Добавьте ноду **Schedule Trigger** (например, каждые 2 часа)
3. Добавьте ноду **HTTP Request**:
   - Method: `POST`
   - URL: `http://localhost:8080/parse`
4. Добавьте ноду **Wait** (подождать 5 минут пока парсер работает)
5. Добавьте ноду **HTTP Request** для получения результата:
   - Method: `GET`
   - URL: `http://localhost:8080/news`
6. Дальше обрабатывайте новости как нужно (отправка в Telegram, Slack, БД и т.д.)

### Вариант 2: получать готовые новости

Если парсинг уже запущен (вручную или по расписанию), просто делайте GET-запрос:

- В ноде **HTTP Request** укажите URL: `http://localhost:8080/news`

---

## Настройка источников новостей

Источники задаются в файле `allowed_sites.json`. Можно добавить любой сайт:

```json
[
  {
    "name": "Название источника",
    "base_url": "https://example.com/news/",
    "result_item_selector": "article",
    "title_selector": "h2",
    "link_selector": "a",
    "snippet_selector": "p",
    "article_selector": "article",
    "article_text_selector": "p",
    "url_patterns": ["/news/", "/article/"]
  }
]
```

---

## Telegram-бот (опционально)

В проекте есть готовый Telegram-бот (`bot.py`). Для его запуска:

```bash
# Локально
source .venv/bin/activate
TELEGRAM_BOT_TOKEN=ваш_токен python bot.py
```

Или через Docker (добавьте в `docker-compose.yml`):

```yaml
  bot:
    build: .
    environment:
      - TELEGRAM_BOT_TOKEN=ваш_токен
    command: ["python", "bot.py"]
```

---

## Переменные окружения

| Переменная | Значение | Описание |
|---|---|---|
| `PARSER_HEADLESS` | `1` | Запускать Chrome без GUI (обязательно на сервере) |
| `PARSER_SKIP_SYSTEM_INSTALL` | `1` | Не устанавливать системные пакеты (если Chrome уже есть) |
| `TELEGRAM_BOT_TOKEN` | `токен` | Токен Telegram-бота |
| `PYTHONUNBUFFERED` | `1` | Немедленный вывод логов |

---

## Возможные проблемы

### Скрипты не запускаются (`pipefail: invalid option`)

Файлы могут быть сохранены с Windows-окончаниями строк. Исправляется:

```bash
sed -i 's/\r//' setup_linux.sh run_linux.sh
```

### `No module named 'distutils'` (Python 3.12)

В Python 3.12 убрали `distutils`. Исправляется:

```bash
pip install setuptools
```

Или это уже включено в `requirements.txt`.

### `error: externally-managed-environment`

Используйте виртуальное окружение (скрипты его создают автоматически), либо Docker.

### Chrome не запускается в Docker

Убедитесь, что в `docker-compose.yml` указано `shm_size: "2gb"` — Chrome требует достаточно разделяемой памяти.

---

## Make-команды (Linux)

```bash
make setup-linux   # Установить зависимости
make run-linux     # Запустить парсер локально
make docker-build  # Собрать Docker-образ
make docker-up     # Запустить через Docker
```
