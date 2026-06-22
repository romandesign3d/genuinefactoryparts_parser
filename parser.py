"""
Парсер каталогу genuinefactoryparts.com (ARI PartStream) -> Google Sheet.

Шлях за ТЗ:
  MTD Merged Data Staging -> Troy-Bilt -> 11-Push Walk-Behind Mowers
  -> {YEARS} -> кожна модель -> мануал "Assemblies" -> кожна схема -> деталі.

Особливості:
  - запис у Google Sheet рядок за рядком (бережемо квоту);
  - шапка створюється при старті, якщо її немає;
  - resume: вже розпарсені схеми (за full_path) пропускаються;
  - логування в LOGS/ (час парсингу кожного рядка, помилки);
  - --limit N: обмежити кількість НОВИХ рядків (для тестів).

Параметри (таблиця, аркуш, роки, шлях каталогу) — у config.py.

Запуск:
  ./venv/bin/python parser.py
  ./venv/bin/python parser.py --limit 20         # тестовий прогін на 20 рядків
  HEADFUL=1 ./venv/bin/python parser.py           # видимий браузер
"""

import argparse
import csv
import logging
import os
import time
from datetime import datetime
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from playwright.sync_api import sync_playwright

import config

ROOT = Path(__file__).parent
MAIN_URL = "https://www.genuinefactoryparts.com/en_US/ari-partstream.html"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADFUL = os.environ.get("HEADFUL") == "1"
PARSER_NAME = "manuals_parser"

log = logging.getLogger(PARSER_NAME)


# ============================================================ логування
def setup_logging():
    logs_dir = ROOT / "LOGS"
    logs_dir.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    logfile = logs_dir / f"{PARSER_NAME}_{ts}.log"
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    log.setLevel(logging.INFO)
    fh = logging.FileHandler(logfile, encoding="utf-8"); fh.setFormatter(fmt)
    sh = logging.StreamHandler(); sh.setFormatter(fmt)
    log.addHandler(fh); log.addHandler(sh)
    log.info("log file: %s", logfile)
    return ts


# ======================================================= Google Sheets I/O
class StopParsing(Exception):
    """Сигнал штатної зупинки (досягнуто --limit)."""


class RestartSession(Exception):
    """Схему не вдалося розпарсити — потрібен перезапуск із відкриття сторінки."""
    def __init__(self, full_path):
        super().__init__(full_path)
        self.full_path = full_path


class GSheetWriter:
    """Записує рядки в Google Sheet батчами. Кожен рядок одразу дублюється в локальний
    backup-CSV — навіть при повній відмові Sheets дані не втрачаються.
    done_paths оновлюється лише після успішного запису батча в таблицю."""

    def __init__(self, run_ts):
        self.sid = config.SPREADSHEET_ID
        self.sheet = config.SHEET_NAME
        self.header = config.HEADER
        self.batch_size = config.BATCH_SIZE
        self.buffer = []           # рядки, ще не записані в таблицю
        self.buffer_paths = set()  # full_path, що є в buffer
        self.done_paths = set()    # посилання встановить run(); поповнюється після flush
        token = str(ROOT / config.TOKEN_FILE)
        creds = Credentials.from_authorized_user_file(token, config.SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            Path(token).write_text(creds.to_json())
            log.info("OAuth token refreshed")
        self.svc = build("sheets", "v4", credentials=creds)
        # локальний backup
        self.backup_path = ROOT / "LOGS" / f"{PARSER_NAME}_{run_ts}.backup.csv"
        new = not self.backup_path.exists()
        self._bf = self.backup_path.open("a", newline="", encoding="utf-8-sig")
        self._bw = csv.writer(self._bf)
        if new:
            self._bw.writerow(self.header)
            self._bf.flush()

    def _retry(self, request, what):
        """Виконує запит з експоненційним backoff при ліміті/недоступності API."""
        delay = 2
        for attempt in range(config.API_RETRIES):
            try:
                return request.execute()
            except HttpError as e:
                code = getattr(e, "status_code", None) or e.resp.status
                if code in (429, 500, 502, 503) and attempt < config.API_RETRIES - 1:
                    log.warning("Sheets API %s on %s — retry in %ss", code, what, delay)
                    time.sleep(delay); delay = min(delay * 2, 60)
                else:
                    raise

    def ensure_header(self):
        rng = f"{self.sheet}!A1:{chr(64 + len(self.header))}1"
        resp = self._retry(self.svc.spreadsheets().values().get(
            spreadsheetId=self.sid, range=rng), "read header")
        first = (resp.get("values") or [[]])
        first = first[0] if first else []
        if first == self.header:
            log.info("header already present")
            return
        self._retry(self.svc.spreadsheets().values().update(
            spreadsheetId=self.sid, range=f"{self.sheet}!A1",
            valueInputOption="RAW", body={"values": [self.header]}), "write header")
        log.info("header written")

    def existing_full_paths(self):
        """Множина вже розпарсених full_path (колонка A, без шапки) — для resume."""
        resp = self._retry(self.svc.spreadsheets().values().get(
            spreadsheetId=self.sid, range=f"{self.sheet}!A2:A"), "read existing")
        vals = resp.get("values", [])
        return {row[0] for row in vals if row}

    def add_schema(self, rows, full_path):
        """Додає ВСІ рядки схеми як єдине ціле (атомарно). Спочатку в backup,
        потім у буфер. Flush спрацьовує лише на межі схем — тому рядки,
        записані в таблицю, завжди належать повністю розібраній схемі, і
        resume ніколи не позначить схему готовою з частковими даними."""
        if not rows:
            return
        for values in rows:
            self._bw.writerow(values)
        self._bf.flush()
        self.buffer.extend(rows)
        self.buffer_paths.add(full_path)
        if len(self.buffer) >= self.batch_size:
            self.flush()

    def flush(self):
        """Записує буфер у таблицю одним запитом. При успіху — позначає full_path як
        готові (resume) і очищає буфер. При невиправній відмові Sheets буфер НЕ
        втрачаємо (залишається в пам'яті + вже збережений у backup), спробуємо на наступному flush."""
        if not self.buffer:
            return
        try:
            self._retry(self.svc.spreadsheets().values().append(
                spreadsheetId=self.sid, range=f"{self.sheet}!A1",
                valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
                body={"values": self.buffer}), "append batch")
        except HttpError as e:
            log.error("flush failed (%s rows kept in buffer + backup): %s",
                      len(self.buffer), e)
            return
        log.info("flushed %d rows to sheet", len(self.buffer))
        self.done_paths.update(self.buffer_paths)
        self.buffer.clear()
        self.buffer_paths.clear()

    def close(self):
        try:
            self.flush()
        finally:
            self._bf.close()
        if self.buffer:
            log.warning("%d rows could not be written to sheet — see backup %s",
                        len(self.buffer), self.backup_path)


# ============================================================ Playwright nav
def catalog_frame(page):
    for fr in page.frames:
        try:
            if fr.locator("#ariPartStream").count():
                return fr
        except Exception:
            pass
    return None


def accept_cookies(page):
    for _ in range(4):
        for ctx in [page] + page.frames:
            for sel in ["#onetrust-accept-btn-handler",
                        "button:has-text('Accept All Cookies')"]:
                try:
                    loc = ctx.locator(sel)
                    for j in range(loc.count()):
                        if loc.nth(j).is_visible():
                            loc.nth(j).click(timeout=1500, force=True)
                            log.info("cookies accepted"); time.sleep(1)
                except Exception:
                    pass
        time.sleep(0.5)


def hlvl_items(fr, parent_aria):
    loc = fr.locator(f"#ari-hlvl-{parent_aria} > li.ari-hlvlItem")
    res = []
    for i in range(loc.count()):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            res.append(((el.inner_text() or "").strip(),
                        el.get_attribute("aria"), el.get_attribute("rel")))
        except Exception:
            pass
    return res


def click_hlvl(fr, parent_aria, title, wait=4):
    loc = fr.locator(f"#ari-hlvl-{parent_aria} > li.ari-hlvlItem")
    for i in range(loc.count()):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            if (el.inner_text() or "").strip() == title:
                aria = el.get_attribute("aria")
                el.scroll_into_view_if_needed(timeout=3000)
                el.click(force=True, timeout=6000)
                time.sleep(wait)
                return aria
        except Exception:
            pass
    return None


def assembly_items(fr):
    loc = fr.locator('#ari_assemblies .item[rel="assembly"]')
    res = []
    for i in range(loc.count()):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            res.append(((el.get_attribute("title") or "").strip(),
                        el.get_attribute("aria")))
        except Exception:
            pass
    return res


def assembly_visible(fr, aria):
    el = fr.locator(f'#ari_assemblies .item[rel="assembly"][aria="{aria}"]')
    try:
        return el.count() and el.first.is_visible()
    except Exception:
        return False


def click_breadcrumb(fr, aria, wait=3):
    fr.locator(f'#ari-breadCrumb .ari-breadCrumbItem[aria="{aria}"]').first.click(
        force=True, timeout=6000)
    time.sleep(wait)


def wait_for(cf, selector, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        fr = cf()
        if fr:
            try:
                loc = fr.locator(selector)
                for i in range(loc.count()):
                    if loc.nth(i).is_visible():
                        return fr
            except Exception:
                pass
        time.sleep(0.5)
    return cf()


def wait_for_parts(cf, timeout=20, settle=1.0):
    """Чекає, поки список деталей з'явиться І перестане зростати (ліниве завантаження):
    повертає фрейм, коли кількість рядків >0 і не змінюється `settle` секунд."""
    end = time.time() + timeout
    last = -1
    last_change = time.time()
    while time.time() < end:
        fr = cf()
        try:
            cnt = fr.locator("#ariPartList li.ariPartInfo").count() if fr else 0
        except Exception:
            cnt = 0
        if cnt != last:
            last = cnt
            last_change = time.time()
        elif cnt > 0 and time.time() - last_change >= settle:
            return fr
        time.sleep(0.25)
    return cf()


def ensure_grid(cf, grid_parent_aria, want_aria, tries=4):
    for _ in range(tries):
        fr = cf()
        if fr and assembly_visible(fr, want_aria):
            return fr
        try:
            click_breadcrumb(cf(), grid_parent_aria, wait=2)
        except Exception:
            pass
        fr = wait_for(cf, '#ari_assemblies .item[rel="assembly"]', timeout=12)
        if fr and assembly_visible(fr, want_aria):
            return fr
    return cf()


def click_assembly(fr, aria, wait=2):
    el = fr.locator(f'#ari_assemblies .item[rel="assembly"][aria="{aria}"]').first
    el.scroll_into_view_if_needed(timeout=5000)
    el.click(force=True, timeout=6000)
    time.sleep(wait)


def parse_parts(fr):
    rows = []
    loc = fr.locator("#ariPartList li.ariPartInfo")
    for i in range(loc.count()):
        li = loc.nth(i)
        try:
            ref = ""
            tag = li.locator(".ariPLTag")
            if tag.count():
                ref = (tag.first.inner_text() or "").replace("Ref:", "").strip()
            oem = ""
            pn = li.locator(".ariPartNumber")
            if pn.count():
                oem = (pn.first.get_attribute("name")
                       or pn.first.inner_text() or "").strip()
            desc = ""
            d = li.locator(".ariPLDesc")
            if d.count():
                desc = d.first.evaluate(
                    "el => { for (const n of el.childNodes) "
                    "if (n.nodeType===3 && n.textContent.trim()) "
                    "return n.textContent.trim(); return el.textContent.trim(); }")
            price = ""
            pc = li.locator(".ariPLSku")
            if pc.count():
                price = (pc.first.get_attribute("adjustedprice") or "").strip()
            if oem or desc:
                rows.append({"ref": ref, "oem": oem,
                             "description": desc, "price": price})
        except Exception as e:
            log.warning("  part parse error: %s", str(e)[:120])
    return rows


# ============================================================ orchestration
class Counter:
    def __init__(self, limit):
        self.limit = limit
        self.n = 0
        self.last_ts = time.perf_counter()

    def row_done(self):
        self.n += 1
        now = time.perf_counter()
        dt = now - self.last_ts
        self.last_ts = now
        return dt


class Stats:
    """Збір «тихих» пропусків для фінального зведення."""
    def __init__(self):
        self.skipped_models = {}   # "year / model" -> причина
        self.giveup_schemas = set()

    def skip_model(self, key, reason):
        if key not in self.skipped_models:
            self.skipped_models[key] = reason
            log.error("SKIPPED MODEL: %s — %s", key, reason)

    def giveup_schema(self, full_path):
        self.giveup_schemas.add(full_path)

    def summary(self, counter, done_paths):
        log.info("==================== SUMMARY ====================")
        log.info("new rows written this run : %d", counter.n)
        log.info("full_paths in sheet total : %d", len(done_paths))
        log.info("models skipped            : %d", len(self.skipped_models))
        for k, r in self.skipped_models.items():
            log.warning("  SKIPPED MODEL: %s — %s", k, r)
        log.info("schemas given up          : %d", len(self.giveup_schemas))
        for s in self.giveup_schemas:
            log.warning("  GAVE UP SCHEMA: %s", s)
        log.info("=================================================")


def parse_schema_once(cf, grid_parent_aria, sch_aria):
    """Одна спроба: відкрити схему і розпарсити деталі. Повертає список деталей."""
    fr = ensure_grid(cf, grid_parent_aria, sch_aria)
    click_assembly(fr, sch_aria, wait=2)
    fr = wait_for_parts(cf, timeout=20, settle=1.0)
    return parse_parts(fr)


def process_model(cf, year_aria, year, model_title, model_aria,
                  writer, done_paths, counter, attempts, stats):
    model_key = f"{year} / {model_title}"
    fr = cf()
    click_hlvl(fr, year_aria, model_title, wait=5)
    fr = cf()

    manuals = hlvl_items(fr, model_aria)
    grid_parent_aria = model_aria
    asm_label = f"Assemblies for {model_title}"

    if manuals:
        asm = next((m for m in manuals if m[0].lower().startswith("assemblies")), None)
        if not asm:
            stats.skip_model(model_key,
                             f"no 'Assemblies' manual; manuals={[m[0] for m in manuals]}")
            click_breadcrumb(cf(), year_aria, wait=4)
            return
        asm_label = asm[0]
        grid_parent_aria = asm[1]
        click_hlvl(fr, model_aria, asm[0], wait=5)
        fr = cf()

    fr = wait_for(cf, '#ari_assemblies .item[rel="assembly"]', timeout=25)
    schemas = assembly_items(fr)
    log.info("   model '%s': %d schemas", model_title, len(schemas))
    if not schemas:
        stats.skip_model(model_key, "0 schemas found (empty assemblies grid)")
        click_breadcrumb(cf(), year_aria, wait=4)
        return

    for sch_title, sch_aria in schemas:
        full_path = " - ".join([config.BRAND, config.BRAND_CATEGORY, config.GROUP,
                                 year, model_title, asm_label, sch_title])
        if full_path in done_paths or full_path in writer.buffer_paths:
            log.info("      schema '%s': SKIP (already parsed)", sch_title)
            continue

        # кілька спроб розпарсити схему
        parts = None
        for attempt in range(1, config.SCHEMA_RETRIES + 1):
            try:
                parts = parse_schema_once(cf, grid_parent_aria, sch_aria)
                if parts:
                    break
                log.warning("      schema '%s' attempt %d/%d: 0 parts",
                            sch_title, attempt, config.SCHEMA_RETRIES)
            except Exception as e:
                log.warning("      schema '%s' attempt %d/%d failed: %s",
                            sch_title, attempt, config.SCHEMA_RETRIES, str(e)[:120])
            try:
                click_breadcrumb(cf(), grid_parent_aria, wait=2)
            except Exception:
                pass

        if not parts:
            # спроби вичерпано — перезапуск сесії (або пропуск, якщо вже не допомагає)
            attempts[full_path] = attempts.get(full_path, 0) + 1
            if attempts[full_path] >= config.SCHEMA_GIVEUP_RESTARTS:
                log.error("      schema '%s': giving up after %d restarts — SKIP",
                          sch_title, attempts[full_path])
                done_paths.add(full_path)
                stats.giveup_schema(full_path)
                continue
            log.error("      schema '%s': failed all attempts — restart session",
                      sch_title)
            raise RestartSession(full_path)

        # успіх — збираємо всі рядки схеми й пишемо їх атомарно (схема цілком)
        rows = []
        for pt in parts:
            rows.append([full_path, config.BRAND, config.BRAND_CATEGORY, config.GROUP,
                         year, model_title, sch_title, pt["ref"], pt["oem"],
                         pt["description"], pt["price"]])
            dt = counter.row_done()
            log.info("      row #%d (%.2fs) | %s | oem=%s | %s",
                     counter.n, dt, sch_title, pt["oem"], pt["description"][:50])
        writer.add_schema(rows, full_path)
        log.info("      schema '%s': %d parts buffered", sch_title, len(parts))
        click_breadcrumb(cf(), grid_parent_aria, wait=2)
        # --limit перевіряємо на межі схеми — не розриваємо схему посередині
        if counter.limit and counter.n >= counter.limit:
            log.info("reached --limit %d, stopping (schema boundary)", counter.limit)
            raise StopParsing

    click_breadcrumb(cf(), year_aria, wait=4)


def crawl(cf, writer, done_paths, counter, attempts, stats):
    """Повний обхід каталогу (одна сесія браузера). Може кинути
    RestartSession (потрібен перезапуск) або StopParsing (--limit)."""
    fr = cf()
    fr.locator(".brandLogoBox").first.click(force=True, timeout=6000)
    time.sleep(5); fr = cf()
    tb = fr.locator(
        f'#ari_assemblies .ari-browse-catalog .item[title="{config.BRAND_CATEGORY}"]').first
    tb_aria = tb.get_attribute("aria")
    tb.click(force=True, timeout=6000)
    time.sleep(5); fr = cf()
    group_aria = click_hlvl(fr, tb_aria, config.GROUP, wait=5)
    fr = cf()
    log.info("at group: %s", config.GROUP)

    counter.last_ts = time.perf_counter()  # стартову навігацію не враховуємо в таймінгу
    for year in config.YEARS:
        year_aria = click_hlvl(fr, group_aria, year, wait=5)
        fr = cf()
        if not year_aria:
            log.warning("year not found: %s", year); continue
        models = hlvl_items(fr, year_aria)
        log.info("=== %s: %d models ===", year, len(models))
        for mt, _, _ in models:
            log.info("   - %s", mt)
        for mt, model_aria, _ in models:
            try:
                process_model(cf, year_aria, year, mt, model_aria,
                               writer, done_paths, counter, attempts, stats)
            except (StopParsing, RestartSession):
                raise
            except Exception as e:
                log.error("model '%s' failed: %s", mt, str(e)[:160])
                try:
                    click_breadcrumb(cf(), year_aria, wait=4)
                except Exception:
                    pass
            fr = cf()
        click_breadcrumb(cf(), group_aria, wait=4)
        fr = cf()


def run(limit, run_ts):
    writer = GSheetWriter(run_ts)
    writer.ensure_header()
    done_paths = writer.existing_full_paths()
    writer.done_paths = done_paths     # flush буде поповнювати цю множину
    log.info("resume: %d full_paths already in sheet", len(done_paths))
    counter = Counter(limit)
    attempts = {}
    stats = Stats()

    try:
        with sync_playwright() as p:
            for attempt in range(config.MAX_RESTARTS + 1):
                browser = p.chromium.launch(headless=not HEADFUL)
                ctx = browser.new_context(
                    viewport={"width": 1440, "height": 1600}, user_agent=UA)
                page = ctx.new_page()
                try:
                    page.goto(MAIN_URL, wait_until="domcontentloaded", timeout=60000)
                    time.sleep(6)
                    accept_cookies(page)
                    time.sleep(2)
                    crawl(lambda: catalog_frame(page), writer, done_paths,
                          counter, attempts, stats)
                    log.info("crawl finished")
                    break
                except StopParsing:
                    break
                except RestartSession as e:
                    log.warning("session restart %d/%d (schema: %s)",
                                attempt + 1, config.MAX_RESTARTS, e.full_path)
                    writer.flush()                       # зберігаємо прогрес перед рестартом
                except Exception as e:
                    log.error("session restart %d/%d (error: %s)",
                              attempt + 1, config.MAX_RESTARTS, str(e)[:200])
                    writer.flush()
                finally:
                    browser.close()
            else:
                log.error("exhausted %d restarts — stopping", config.MAX_RESTARTS)
    finally:
        writer.close()
        stats.summary(counter, done_paths)

    log.info("DONE. %d new rows written this run.", counter.n)


def main():
    ap = argparse.ArgumentParser(description="genuinefactoryparts -> Google Sheet")
    ap.add_argument("--limit", type=int, default=None,
                    help="обмежити кількість НОВИХ рядків (для тестів)")
    args = ap.parse_args()
    run_ts = setup_logging()
    if args.limit:
        log.info("LIMIT mode: %d rows", args.limit)
    try:
        run(args.limit, run_ts)
    except Exception as e:
        log.exception("fatal: %s", e)
        raise


if __name__ == "__main__":
    main()
