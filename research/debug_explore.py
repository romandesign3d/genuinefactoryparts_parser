"""
Debug-скрипт для дослідження сайту genuinefactoryparts.com.

Що робить:
  1. Відкриває головну сторінку ari-partstream.html
  2. Закриває 2 вікна з cookies
  3. Знаходить iframe з каталогом
  4. Зберігає скриншоти та HTML (і сторінки, і iframe) у ./debug_out

Запуск:
  ./venv/bin/python debug_explore.py
  HEADFUL=1 ./venv/bin/python debug_explore.py   # з видимим браузером
"""

import os
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).parent / "debug_out"
OUT.mkdir(exist_ok=True)
MAIN_URL = "https://www.genuinefactoryparts.com/en_US/ari-partstream.html"
HEADFUL = os.environ.get("HEADFUL") == "1"


def log(*a):
    print("[debug]", *a, flush=True)


def save(name, text):
    p = OUT / name
    p.write_text(text, encoding="utf-8")
    log("saved", p, f"({len(text)} bytes)")


def dump_frames(page, tag):
    """Логуємо дерево фреймів і зберігаємо їхній html."""
    log(f"--- frames @ {tag} ---")
    for i, fr in enumerate(page.frames):
        log(f"  frame[{i}] name={fr.name!r} url={fr.url}")
        try:
            html = fr.content()
            save(f"{tag}_frame{i}.html", html)
        except Exception as e:
            log(f"    cannot read frame[{i}]: {e}")


def try_close_cookies(page):
    """Намагаємося закрити спливні cookie-банери різними способами."""
    candidates = [
        "button:has-text('Accept All')",
        "button:has-text('Accept all')",
        "button:has-text('Accept')",
        "button:has-text('I Accept')",
        "button:has-text('Agree')",
        "button:has-text('Got it')",
        "button:has-text('Allow all')",
        "button:has-text('OK')",
        "#onetrust-accept-btn-handler",
        ".onetrust-close-btn-handler",
        "[aria-label='Close']",
        "button[aria-label='Close']",
        ".cookie-accept",
        "#hs-eu-confirmation-button",
    ]
    closed = 0
    # пробуємо також у всіх фреймах
    contexts = [page] + page.frames
    for _ in range(3):  # кілька проходів — вікон може бути 2
        for ctx in contexts:
            for sel in candidates:
                try:
                    loc = ctx.locator(sel)
                    cnt = loc.count()
                    for j in range(cnt):
                        el = loc.nth(j)
                        if el.is_visible():
                            el.click(timeout=1500)
                            closed += 1
                            log(f"clicked cookie button: {sel} (ctx={getattr(ctx,'url','page')})")
                            time.sleep(0.8)
                except Exception:
                    pass
        time.sleep(0.5)
    log(f"cookie buttons clicked: {closed}")
    return closed


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not HEADFUL)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            user_agent=("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0 Safari/537.36"),
        )
        page = ctx.new_page()
        page.on("console", lambda m: log("CONSOLE", m.type, m.text[:200]))

        log("goto", MAIN_URL)
        page.goto(MAIN_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(3)
        page.screenshot(path=str(OUT / "01_loaded.png"), full_page=True)
        save("01_main.html", page.content())
        dump_frames(page, "01_initial")

        # закриваємо cookie-вікна
        try_close_cookies(page)
        time.sleep(2)
        page.screenshot(path=str(OUT / "02_after_cookies.png"), full_page=True)

        # чекаємо на появу каталожного iframe
        log("waiting for catalog iframe...")
        time.sleep(5)
        dump_frames(page, "02_after_cookies")
        page.screenshot(path=str(OUT / "03_after_wait.png"), full_page=True)

        # скриншоти кожного фрейму окремо
        for i, fr in enumerate(page.frames):
            if "ari" in (fr.url or "") or "genuine" in (fr.url or ""):
                try:
                    fe = fr.frame_element()
                    fe.screenshot(path=str(OUT / f"04_frame{i}.png"))
                    log(f"frame[{i}] screenshot saved, url={fr.url}")
                except Exception as e:
                    log(f"frame[{i}] screenshot failed: {e}")

        log("DONE. Inspect ./debug_out")
        if HEADFUL:
            time.sleep(30)
        browser.close()


if __name__ == "__main__":
    main()
