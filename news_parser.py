import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

def _pip_install(spec: str) -> None:
    in_venv = (
        hasattr(sys, "real_prefix")
        or (hasattr(sys, "base_prefix") and sys.base_prefix != sys.prefix)
    )
    base_cmd = [sys.executable, "-m", "pip", "install"]

    attempts = [base_cmd + [spec]] if in_venv else [base_cmd + ["--user", spec]]

    # Ubuntu/Debian с PEP 668: пробуем безопасный обход "externally managed".
    if sys.platform.startswith("linux"):
        if in_venv:
            attempts.append(base_cmd + ["--break-system-packages", spec])
        else:
            attempts.append(base_cmd + ["--user", "--break-system-packages", spec])
        attempts.append(base_cmd + ["--break-system-packages", spec])

    last_error = None
    for cmd in attempts:
        try:
            subprocess.check_call(cmd, stdout=sys.stdout, stderr=sys.stderr)
            return
        except subprocess.CalledProcessError as e:
            last_error = e
            continue

    if last_error:
        raise last_error


def _run_shell(command: str) -> bool:
    try:
        subprocess.check_call(["bash", "-lc", command])
        return True
    except Exception:
        return False


def _ensure_linux_system_deps() -> None:
    """
    Best-effort установка системных зависимостей на Linux:
    Chrome + библиотеки для запуска headless браузера.
    """
    if not sys.platform.startswith("linux"):
        return

    if os.environ.get("PARSER_SKIP_SYSTEM_INSTALL", "0").lower() in {"1", "true", "yes"}:
        return

    chrome_bins = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
    has_chrome = any(shutil.which(bin_name) for bin_name in chrome_bins)
    if has_chrome:
        return

    if shutil.which("apt-get") is None:
        # Для non-apt дистрибутивов оставляем только pip-часть.
        return

    # Если не root, пытаемся через sudo (если доступен).
    prefix = ""
    if hasattr(os, "geteuid"):
        try:
            if os.geteuid() != 0 and shutil.which("sudo"):
                prefix = "sudo "
        except Exception:
            pass

    # Устанавливаем базовые либы и Chrome. Ошибки не роняют процесс.
    _run_shell(
        f"{prefix}apt-get update && "
        f"{prefix}apt-get install -y --no-install-recommends "
        "python3-venv python3-pip "
        "ca-certificates curl gnupg unzip git "
        "fonts-liberation libasound2t64 libatk-bridge2.0-0 libatk1.0-0 libc6 "
        "libcairo2 libcups2 libdbus-1-3 libdrm2 libexpat1 libfontconfig1 "
        "libgbm1 libglib2.0-0 libgtk-3-0 libnspr4 libnss3 libpango-1.0-0 "
        "libpangocairo-1.0-0 libstdc++6 libx11-6 libx11-xcb1 libxcb1 "
        "libxcomposite1 libxcursor1 libxdamage1 libxext6 libxfixes3 libxi6 "
        "libxrandr2 libxrender1 libxss1 libxtst6 xdg-utils"
    )
    _run_shell(
        "mkdir -p /tmp/gchrome-key && "
        "curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | "
        "gpg --dearmor -o /tmp/gchrome-key/google-chrome.gpg"
    )
    _run_shell(
        f"{prefix}install -m 644 /tmp/gchrome-key/google-chrome.gpg /etc/apt/trusted.gpg.d/google-chrome.gpg"
    )
    _run_shell(
        "echo 'deb [arch=amd64] http://dl.google.com/linux/chrome/deb/ stable main' | "
        f"{prefix}tee /etc/apt/sources.list.d/google-chrome.list >/dev/null"
    )
    _run_shell(
        f"{prefix}apt-get update && {prefix}apt-get install -y --no-install-recommends google-chrome-stable"
    )


def _ensure_deps() -> None:
    """
    Авто-установка зависимостей при запуске.
    """
    _ensure_linux_system_deps()

    try:
        import selenium  # noqa: F401
    except Exception:
        _pip_install("selenium")

    try:
        import undetected_chromedriver  # noqa: F401
    except Exception:
        _pip_install("undetected-chromedriver")

    try:
        import SeleniumAdblock  # noqa: F401
    except Exception:
        # Официальная установка из README
        _pip_install("git+https://github.com/sandrocods/SeleniumAdblock.git")


# Глобальные ссылки на внешние модули (заполняются после _ensure_deps()).
uc = None
By = None
WebDriverWait = None
EC = None
SessionNotCreatedException = None
NoSuchWindowException = None


def _import_runtime_deps() -> None:
    global uc, By, WebDriverWait, EC, SessionNotCreatedException, NoSuchWindowException
    import undetected_chromedriver as _uc
    from selenium.common.exceptions import (
        SessionNotCreatedException as _SessionNotCreatedException,
        NoSuchWindowException as _NoSuchWindowException,
    )
    from selenium.webdriver.common.by import By as _By
    from selenium.webdriver.support.ui import WebDriverWait as _WebDriverWait
    from selenium.webdriver.support import expected_conditions as _EC

    uc = _uc
    By = _By
    WebDriverWait = _WebDriverWait
    EC = _EC
    SessionNotCreatedException = _SessionNotCreatedException
    NoSuchWindowException = _NoSuchWindowException


@dataclass
class NewsItem:
    source: str
    title: str
    url: str
    snippet: Optional[str] = None
    content: Optional[str] = None


class NewsParser:
    def __init__(
        self,
        allowed_sites_path: Path | str = "allowed_sites.json",
        headless: bool = True,
        page_load_timeout: int = 20,
        adblock_extension_path: Path | str | None = None,
    ) -> None:
        self.allowed_sites_path = Path(allowed_sites_path)
        self.headless = headless
        self.page_load_timeout = page_load_timeout
        self._driver = None
        self._sites = self._load_allowed_sites()
        self.adblock_extension_path = (
            Path(adblock_extension_path) if adblock_extension_path else None
        )
        self.adblock_paths: list[Path] = []
        if self.adblock_extension_path:
            self.adblock_paths.append(self.adblock_extension_path)

        # Токены дат для отсечения старых новостей (сегодня и вчера).
        today = date.today()
        yesterday = today - timedelta(days=1)
        self._fresh_tokens: set[str] = {
            today.strftime("%Y-%m-%d"),
            yesterday.strftime("%Y-%m-%d"),
            today.strftime("%d/%m/%Y"),
            yesterday.strftime("%d/%m/%Y"),
        }

    def _is_fresh_url(self, url: str) -> bool:
        """
        Быстрая проверка, что ссылка относится к последним ~24 часам,
        по вхождению даты в URL.
        """
        if not url:
            return False
        for tok in self._fresh_tokens:
            if tok in url:
                return True
        # Если ничего не нашли, считаем новость старой.
        return False

    def _collect_adblock_crx_paths(self) -> list[Path]:
        """
        Собирает список .crx-расширений из переданных путей и стандартных папок проекта.
        """
        candidates: list[Path] = []

        # Явно переданные пути
        candidates.extend(self.adblock_paths)

        # Стандартные места в проекте
        default_dirs = [
            Path("SeleniumAdblock-master") / "SeleniumAdblock",
            Path("adblock-plus-crx-master"),
        ]
        candidates.extend(default_dirs)

        found: list[Path] = []
        seen: set[str] = set()
        for path in candidates:
            p = Path(path)
            if not p.exists():
                continue
            if p.is_file() and p.suffix.lower() == ".crx":
                key = str(p.resolve())
                if key not in seen:
                    found.append(p)
                    seen.add(key)
                continue
            if p.is_dir():
                # Собираем .crx и в текущей папке, и в подпапках.
                for ext in p.glob("**/*.crx"):
                    key = str(ext.resolve())
                    if key not in seen:
                        found.append(ext)
                        seen.add(key)
        return found

    def _enable_network_ad_blocking(self, driver) -> None:
        """
        Сетевая блокировка рекламных/трекерных доменов через CDP.
        """
        blocked_urls = [
            "*://*.yandex.net/*",
            "*://*.yabs.yandex.ru/*",
            "*://*.an.yandex.ru/*",
            "*://*.adfox.ru/*",
            "*://*.doubleclick.net/*",
            "*://*.googlesyndication.com/*",
            "*://*.googleadservices.com/*",
            "*://*.taboola.com/*",
            "*://*.outbrain.com/*",
            "*://*.criteo.com/*",
            "*://*.adriver.ru/*",
            "*://*.rtb*.com/*",
            "*://*/get-yabs_*",
            "*://*/banner*",
            "*://*/adfox*",
        ]
        try:
            driver.execute_cdp_cmd("Network.enable", {})
            driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": blocked_urls})
        except Exception:
            # Не критично: если CDP блокировка недоступна, продолжаем.
            pass

    def adblock_healthcheck(self) -> dict:
        """
        Быстрая самопроверка adblock:
        - сколько .crx найдено и подключается
        - тест блокировки рекламного домена через загрузку изображения
        """
        driver = self._init_driver()
        crx_paths = self._collect_adblock_crx_paths()
        test_result = {"google": "unknown", "yandex": "unknown"}
        try:
            driver.get("about:blank")
            js = """
            const cb = arguments[arguments.length - 1];
            const test = (url) => new Promise((resolve) => {
              const img = new Image();
              img.onload = () => resolve('loaded');
              img.onerror = () => resolve('error');
              img.src = url;
            });
            (async () => {
              const google = await test('https://www.google.com/images/branding/googlelogo/1x/googlelogo_color_272x92dp.png');
              const yandex = await test('https://avatars.mds.yandex.net/get-direct-picture/3934366/kt7kJIvLarBJmVrF0D9XFg/optimize');
              cb({google, yandex});
            })();
            """
            r = driver.execute_async_script(js)
            if isinstance(r, dict):
                test_result = r
        except Exception:
            pass

        return {
            "crx_count": len(crx_paths),
            "crx_paths": [str(p) for p in crx_paths],
            "network_test": test_result,
            "adblock_ok": test_result.get("google") == "loaded" and test_result.get("yandex") == "error",
        }

    def _extract_keywords(self, query: str) -> list[str]:
        """
        Преобразуем фразу пользователя в набор ключевых слов.
        Убираем короткие и служебные слова, используем для более
        "умного" поиска по контексту.
        """
        raw = re.split(r"\W+", query.lower())
        words = [w for w in raw if len(w) >= 4]

        # Простые синонимы для некоторых частых запросов
        synonyms: dict[str, list[str]] = {
            "обстановка": ["ситуация", "положение", "обострение", "напряженность"],
            "мир": ["мировой", "международный", "зарубежный"],
            "война": ["боевые", "военный", "фронт", "операция"],
            "доллар": ["usd", "курс доллара", "валюта"],
        }

        expanded: list[str] = []
        for w in words:
            expanded.append(w)
            if w in synonyms:
                expanded.extend(synonyms[w])

        uniq: list[str] = []
        seen: set[str] = set()
        for w in expanded:
            if w not in seen:
                seen.add(w)
                uniq.append(w)
        return uniq

    def _close_overlays(self, driver, timeout: int = 5) -> None:
        """
        Пытаемся закрыть типичные модальные окна / баннеры:
        крестики, кнопки 'Закрыть', иконки с aria-label и т.п.
        Функция максимально безопасная: все ошибки глушатся.
        """
        base_candidates = [
            # Кнопки/иконки с текстом
            (By.XPATH, "//button[contains(translate(., 'ЗАКРЫТЬ', 'закрыть'), 'закрыть')]"),
            (By.XPATH, "//div[contains(translate(., 'ЗАКРЫТЬ', 'закрыть'), 'закрыть')]"),
            # Крестики / общие классы
            (By.CSS_SELECTOR, "button[aria-label*='Закрыть' i]"),
            (By.CSS_SELECTOR, "button[title*='Закрыть' i]"),
            (By.CSS_SELECTOR, "[class*='close' i]"),
            (By.CSS_SELECTOR, "[class*='popup-close' i]"),
            (By.CSS_SELECTOR, "[class*='modal__close' i]"),
            (By.CSS_SELECTOR, "[class*='banner-close' i]"),
        ]

        # Специальные селекторы для РБК (модальные окна/подписки)
        rbc_candidates = [
            (By.CSS_SELECTOR, ".rbc-popup__close"),
            (By.CSS_SELECTOR, ".js-rbc-popup-close"),
            (By.CSS_SELECTOR, ".ui-kit-popup__close"),
            (By.CSS_SELECTOR, ".modal__close, .modal__close-btn"),
        ]

        candidates = base_candidates
        try:
            current_url = driver.current_url
        except Exception:
            current_url = ""
        if "rbc.ru" in current_url:
            candidates = rbc_candidates + base_candidates

        deadline = time.time() + timeout
        while time.time() < deadline:
            clicked = False
            for by, value in candidates:
                try:
                    el = WebDriverWait(driver, 1).until(
                        EC.element_to_be_clickable((by, value))
                    )
                    el.click()
                    time.sleep(0.5)
                    clicked = True
                    break
                except Exception:
                    continue
            if clicked:
                # Дадим странице обновиться после закрытия окна
                time.sleep(0.5)
                break

        # Если баннер всё ещё перекрывает страницу, принудительно убираем
        # фиксированные/модальные оверлеи через JS.
        try:
            driver.execute_script(
                """
                // Явно вырезаем известные рекламные контейнеры.
                const badIds = ['canvas', 'animation_container'];
                for (const id of badIds) {
                  const el = document.getElementById(id);
                  if (el) {
                    el.style.display = 'none';
                    el.style.visibility = 'hidden';
                    el.style.pointerEvents = 'none';
                  }
                }
                // Yandex / адаптивные рекламные блоки по data-name
                const adaptive = document.querySelectorAll('[data-name=\"adaptiveImageContainer\"]');
                adaptive.forEach(el => {
                  el.style.display = 'none';
                  el.style.visibility = 'hidden';
                  el.style.pointerEvents = 'none';
                });
                // Явно убираем рекламные iframe/img по src
                const adSrcParts = ['yandex.net', 'adfox', 'doubleclick', 'googlesyndication', 'yabs'];
                const media = Array.from(document.querySelectorAll('iframe,img,video,source'));
                for (const el of media) {
                  const src = (el.getAttribute('src') || '').toLowerCase();
                  if (!src) continue;
                  if (adSrcParts.some(p => src.includes(p))) {
                    const parent = el.closest('div,section,aside') || el;
                    parent.style.display = 'none';
                    parent.style.visibility = 'hidden';
                    parent.style.pointerEvents = 'none';
                  }
                }

                const nodes = Array.from(document.querySelectorAll('div,section,aside,canvas'));
                for (const el of nodes) {
                  const s = window.getComputedStyle(el);
                  if (!s) continue;
                  const z = parseInt(s.zIndex || '0', 10);
                  const fixed = s.position === 'fixed' || s.position === 'sticky';
                  const fullScreen =
                    el.offsetWidth >= window.innerWidth * 0.8 &&
                    el.offsetHeight >= window.innerHeight * 0.6;
                  if ((fixed || fullScreen) && z >= 1000) {
                    el.style.display = 'none';
                    el.style.visibility = 'hidden';
                    el.style.pointerEvents = 'none';
                  }
                }
                document.body.style.overflow = 'auto';
                document.documentElement.style.overflow = 'auto';
                """
            )
        except Exception:
            pass

    def _load_allowed_sites(self) -> list[dict]:
        if not self.allowed_sites_path.exists():
            raise FileNotFoundError(
                f"Файл с разрешёнными сайтами не найден: {self.allowed_sites_path}"
            )
        with self.allowed_sites_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError("Файл allowed_sites.json должен содержать список сайтов.")
        return data

    def _scroll_page(self, driver, steps: int = 6, pause: float = 0.7) -> None:
        """
        Догружаем ленту новостей прокруткой (часто нужно для РБК).
        """
        try:
            last_height = driver.execute_script("return document.body.scrollHeight")
        except Exception:
            last_height = None

        for _ in range(max(0, steps)):
            try:
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            except Exception:
                break
            time.sleep(pause)
            self._close_overlays(driver, timeout=2)
            try:
                new_height = driver.execute_script("return document.body.scrollHeight")
            except Exception:
                new_height = None
            if last_height is not None and new_height is not None and new_height == last_height:
                break
            last_height = new_height

    def _normalize_url(self, url: str, site_base: str) -> str:
        if not url:
            return ""
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("/"):
            base = site_base.rstrip("/")
            return f"{base}{url}"
        return url

    def _extract_generic_news_items(
        self,
        driver,
        site: dict,
        max_results_per_site: int,
        already_seen: set[str],
        global_seen: set[str],
    ) -> List[NewsItem]:
        """
        Запасной режим: если основной селектор не сработал,
        собираем ссылки из всех <a> по паттернам URL.
        """
        collected: List[NewsItem] = []
        patterns = site.get("url_patterns", [])
        site_base = site.get("base_url", "")
        allowed_host = urlparse(site_base).netloc

        try:
            anchors = driver.find_elements(By.TAG_NAME, "a")
        except NoSuchWindowException:
            # Окно уже закрыто — заканчиваем сбор.
            return collected

        for a in anchors:
            if len(collected) >= max_results_per_site:
                break
            href = a.get_attribute("href") or ""
            href = self._normalize_url(href, site_base)
            if not href:
                continue

            if patterns and not any(p in href for p in patterns):
                continue

            parsed = urlparse(href)
            if not parsed.scheme.startswith("http"):
                continue

            # Отбрасываем внешние домены (реклама, трекеры и т.п.)
            if allowed_host and not parsed.netloc.endswith(allowed_host):
                continue

            if href in already_seen or href in global_seen:
                continue

            text = (a.text or "").strip()
            if len(text) < 10:
                continue

            already_seen.add(href)
            global_seen.add(href)
            collected.append(
                NewsItem(
                    source=site.get("name", site.get("base_url", "")),
                    title=text,
                    url=href,
                    snippet=None,
                    content=None,
                )
            )

        return collected

    def _init_driver(self):
        if self._driver is not None:
            return self._driver

        def _build_options() -> uc.ChromeOptions:
            # SeleniumAdblock по README: создаёт ChromeOptions с подключенными расширениями
            try:
                import SeleniumAdblock  # type: ignore

                opts = SeleniumAdblock.SeleniumAdblock()._startAdBlock()
            except Exception:
                opts = uc.ChromeOptions()

            opts.add_argument("--disable-gpu")
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-dev-shm-usage")
            opts.add_argument(
                "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/123.0.0.0 Safari/537.36"
            )

            # Добавляем все доступные adblock-расширения (.crx) из указанных/стандартных путей.
            for ext in self._collect_adblock_crx_paths():
                try:
                    opts.add_extension(str(ext))
                except Exception:
                    continue
            return opts

        def _start(version_main: int | None = None):
            return uc.Chrome(
                options=_build_options(),
                headless=self.headless,
                version_main=version_main,
                use_subprocess=True,
            )

        try:
            driver = _start()
        except SessionNotCreatedException as e:
            # Частая ситуация: скачался драйвер не под ту major-версию Chrome.
            # Пробуем вытащить major-версию из текста ошибки и запустить повторно.
            msg = str(e)
            m = re.search(r"Current browser version is (\d+)\.", msg)
            if not m:
                raise
            major = int(m.group(1))
            driver = _start(version_main=major)
        self._enable_network_ad_blocking(driver)
        driver.set_page_load_timeout(self.page_load_timeout)
        self._driver = driver
        return driver

    def close(self) -> None:
        if self._driver is not None:
            try:
                self._driver.quit()
            except OSError:
                # undetected-chromedriver иногда бросает WinError 6 при деструкторе/закрытии
                pass
            self._driver = None

    def __enter__(self) -> "NewsParser":
        self._init_driver()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _build_search_url(self, site_cfg: dict, query: str) -> str:
        template = site_cfg.get("search_url")
        base = site_cfg.get("base_url", "").rstrip("/")
        if template:
            # Если шаблон есть — подставляем {query}
            return template.replace("{query}", query)
        # Если search_url не задан, просто открываем базовый список новостей
        return base

    def search(
        self,
        query: str,
        max_results_per_site: int = 12,
        filter_by_query: bool = True,
        fetch_full_text: bool = False,
    ) -> List[NewsItem]:
        driver = self._init_driver()
        results: List[NewsItem] = []
        global_seen_urls: set[str] = set()

        for site in self._sites:
            site_results: List[NewsItem] = []
            seen_urls: set[str] = set()

            entry_urls = site.get("entry_urls")
            if not entry_urls:
                entry_urls = [self._build_search_url(site, query)]

            for entry_url in entry_urls:
                try:
                    driver.get(entry_url)
                except NoSuchWindowException:
                    # Браузерное окно закрыто (вручную или сайтом) — прекращаем весь поиск.
                    return results
                except Exception:
                    continue

                # Небольшая пауза, чтобы страница успела прогрузиться
                time.sleep(2)
                self._close_overlays(driver)
                # 4 шага прокрутки обычно хватает, чтобы догрузить суточную ленту,
                # и это быстрее, чем глубокая прокрутка.
                self._scroll_page(driver, steps=4, pause=0.8)

                result_selector = site.get("result_item_selector", "article")
                title_selector = site.get("title_selector", "h2, h3, a")
                link_selector = site.get("link_selector", "a")
                snippet_selector = site.get("snippet_selector", "p")

                try:
                    WebDriverWait(driver, 8).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, result_selector))
                    )
                    items = driver.find_elements(By.CSS_SELECTOR, result_selector)
                except Exception:
                    items = []

                for item in items:
                    if len(site_results) >= max_results_per_site:
                        break
                    try:
                        title_el = item.find_element(By.CSS_SELECTOR, title_selector)
                    except Exception:
                        continue

                    title = title_el.text.strip()
                    if not title:
                        continue

                    try:
                        if item.tag_name.lower() == "a":
                            link_el = item
                        else:
                            link_el = item.find_element(By.CSS_SELECTOR, link_selector)
                        url = link_el.get_attribute("href") or ""
                    except Exception:
                        url = ""

                    base_url = site.get("base_url", "")
                    url = self._normalize_url(url, base_url)
                    if not url:
                        continue

                    # Отбрасываем старые новости сразу по URL.
                    if not self._is_fresh_url(url):
                        continue

                    if url in seen_urls or url in global_seen_urls:
                        continue

                    # Фильтрация по домену: игнорируем внешние ссылки (реклама, трекеры).
                    parsed = urlparse(url)
                    allowed_host = urlparse(base_url).netloc
                    if allowed_host and not parsed.netloc.endswith(allowed_host):
                        continue

                    snippet = ""
                    try:
                        snippet_el = item.find_element(By.CSS_SELECTOR, snippet_selector)
                        snippet = snippet_el.text.strip()
                    except Exception:
                        snippet = ""

                    seen_urls.add(url)
                    global_seen_urls.add(url)
                    site_results.append(
                        NewsItem(
                            source=site.get("name", site.get("base_url", "")),
                            title=title,
                            url=url,
                            snippet=snippet or None,
                            content=None,
                        )
                    )

                # Если ленту не нашли или нашли мало, пытаемся вытащить новости из всех ссылок
                if len(site_results) < max_results_per_site:
                    extra = self._extract_generic_news_items(
                        driver=driver,
                        site=site,
                        max_results_per_site=max_results_per_site - len(site_results),
                        already_seen=seen_urls,
                        global_seen=global_seen_urls,
                    )
                    site_results.extend(extra)

                if len(site_results) >= max_results_per_site:
                    break

            # На этом этапе мы собрали список новостей с ленты.
            # Теперь, если нужно, фильтруем по запросу и при необходимости
            # заходим внутрь каждой новости и ищем совпадения уже в тексте.
            keywords = self._extract_keywords(query) if filter_by_query else []
            article_selector = site.get("article_selector")
            article_text_selector = site.get("article_text_selector")

            for idx, item in enumerate(site_results):
                # Если включено fetch_full_text — всегда заходим в статью и забираем текст,
                # даже когда filter_by_query=False (режим "все новости").
                if fetch_full_text and article_selector and item.url and idx < 80:
                    article_text = ""
                    try:
                        driver.get(item.url)
                        time.sleep(1)
                        self._close_overlays(driver)
                        self._scroll_page(driver, steps=3, pause=0.6)

                        if article_text_selector:
                            WebDriverWait(driver, 10).until(
                                EC.presence_of_element_located(
                                    (By.CSS_SELECTOR, article_text_selector)
                                )
                            )
                            parts = [
                                (el.text or "").strip()
                                for el in driver.find_elements(
                                    By.CSS_SELECTOR, article_text_selector
                                )
                            ]
                            parts = [p for p in parts if p]
                            article_text = "\n\n".join(parts)
                        else:
                            WebDriverWait(driver, 10).until(
                                EC.presence_of_element_located(
                                    (By.CSS_SELECTOR, article_selector)
                                )
                            )
                            article_el = driver.find_element(
                                By.CSS_SELECTOR, article_selector
                            )
                            article_text = (article_el.text or "").strip()
                    except Exception:
                        article_text = ""

                    if article_text:
                        item.content = article_text
                        snippet = article_text[:400]
                        if len(article_text) > 400:
                            snippet += "…"
                        item.snippet = snippet

                    # В режиме "все новости" добавляем статью независимо от текста,
                    # но content/snippet будут заполнены, если удалось вытащить текст.
                    if not filter_by_query:
                        results.append(item)
                        continue

                if not filter_by_query or not keywords:
                    results.append(item)
                    continue

                text_to_check = (item.title + " " + (item.snippet or "")).lower()
                if any(k in text_to_check for k in keywords):
                    results.append(item)
                    continue

                # Нужно ли загружать статью полностью:
                need_article = fetch_full_text or (filter_by_query and keywords)

                # Глубокий просмотр: переходим на страницу новости, читаем полный текст
                if article_selector and item.url and need_article:
                    try:
                        driver.get(item.url)
                        time.sleep(1)
                        self._close_overlays(driver)
                        # Иногда текст грузится ниже первого экрана
                        self._scroll_page(driver, steps=3, pause=0.6)
                        if article_text_selector:
                            WebDriverWait(driver, 10).until(
                                EC.presence_of_element_located(
                                    (By.CSS_SELECTOR, article_text_selector)
                                )
                            )
                            parts = [
                                (el.text or "").strip()
                                for el in driver.find_elements(
                                    By.CSS_SELECTOR, article_text_selector
                                )
                            ]
                            parts = [p for p in parts if p]
                            article_text = "\n\n".join(parts)
                        else:
                            WebDriverWait(driver, 10).until(
                                EC.presence_of_element_located(
                                    (By.CSS_SELECTOR, article_selector)
                                )
                            )
                            article_el = driver.find_element(
                                By.CSS_SELECTOR, article_selector
                            )
                            article_text = article_el.text.strip()
                    except Exception:
                        article_text = ""

                    if article_text:
                        full_text = (item.title + " " + article_text).lower()
                        # Если ищем по запросу — проверяем совпадения в полном тексте
                        if not filter_by_query or any(k in full_text for k in keywords):
                            # Полный текст статьи
                            item.content = article_text
                            # Сниппет — первые 400 символов
                            snippet = article_text[:400]
                            if len(article_text) > 400:
                                snippet += "…"
                            item.snippet = snippet
                            results.append(item)

        return results


if __name__ == "__main__":
    # Строгий режим без выбора: всегда собираем максимум новостей за последние ~24 часа
    # с разрешённых сайтов, печатаем в CMD и сохраняем в JSON с текущей датой.
    _ensure_deps()
    _import_runtime_deps()

    # Для Docker/серверов можно включить headless через PARSER_HEADLESS=1.
    headless_mode = os.environ.get("PARSER_HEADLESS", "0").lower() in {"1", "true", "yes"}

    # Для отладки по умолчанию headless выключен, в контейнере — включаем переменной.
    adblock_path = Path("SeleniumAdblock-master") / "SeleniumAdblock"
    if not adblock_path.exists():
        adblock_path = None

    with NewsParser(headless=headless_mode, adblock_extension_path=adblock_path) as parser:
        health = parser.adblock_healthcheck()
        print("[AdBlock] Extensions found:", health["crx_count"])
        print("[AdBlock] Network test:", health["network_test"])
        print("[AdBlock] Status:", "OK" if health["adblock_ok"] else "CHECK REQUIRED")
        news = parser.search("", max_results_per_site=300, filter_by_query=False, fetch_full_text=True)

    out = [
        {
            "source": n.source,
            "title": n.title,
            "url": n.url,
            "snippet": n.snippet,
            "content": n.content,
        }
        for n in news
    ]
    out_path = Path(f"news_{date.today().isoformat()}.json")
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    for item in news:
        print(f"[{item.source}] {item.title}\n{item.url}\n{item.snippet or ''}\n")
    print(f"Всего новостей: {len(news)}")
    print(f"Сохранено в файл: {out_path.resolve()}")

