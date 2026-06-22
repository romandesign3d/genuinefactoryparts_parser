"""
Debug-скрипт №2: проходимо весь шлях каталогу і пишемо HAR, html та скриншоти
на кожному кроці, щоб розкрити JSON API ARI PartStream.

Шлях: MTD Merged Data Staging -> Troy-Bilt -> 11-Push Walk-Behind Mowers
       -> 2024 Models -> (перша модель) -> Assemblies -> Blade -> parts

Запуск: ./venv/bin/python debug_network.py
"""

import time
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).parent / "debug_out"
OUT.mkdir(exist_ok=True)
MAIN_URL = "https://www.genuinefactoryparts.com/en_US/ari-partstream.html"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def log(*a):
    print("[net]", *a, flush=True)


def catalog_frame(page):
    """Повертає фрейм каталогу (визначаємо за наявністю #aripartstream)."""
    for fr in page.frames:
        try:
            if fr.locator("#aripartstream").count():
                return fr
        except Exception:
            pass
    return None


def step(page, n, label, click_text=None, wait=5):
    """Клікаємо по тексту (якщо задано), чекаємо, зберігаємо html+screenshot."""
    fr = catalog_frame(page)
    if not fr:
        log(f"step {n}: NO catalog frame"); return None
    if click_text:
        try:
            fr.locator(f"text={click_text}").first.click(timeout=8000)
            log(f"step {n}: clicked '{click_text}'")
        except Exception as e:
            log(f"step {n}: click '{click_text}' FAILED: {str(e)[:120]}")
    time.sleep(wait)
    fr = catalog_frame(page)
    if fr:
        (OUT / f"{n:02d}_{label}.html").write_text(fr.content(), encoding="utf-8")
        try:
            fr.frame_element().screenshot(path=str(OUT / f"{n:02d}_{label}.png"))
        except Exception:
            pass
        log(f"step {n}: saved {n:02d}_{label}.*")
    return fr


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 1400}, user_agent=UA,
            record_har_path=str(OUT / "session.har"),
            record_har_content="embed",
        )
        page = ctx.new_page()
        log("goto", MAIN_URL)
        page.goto(MAIN_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(8)

        step(page, 9, "catalog_ready")
        step(page, 10, "brand", "MTD Merged Data Staging")
        step(page, 11, "troybilt", "Troy-Bilt")
        step(page, 12, "push_mowers", "11-Push Walk-Behind Mowers")
        step(page, 13, "models_2024", "2024 Models")

        # перша модель у списку 2024 — клікаємо перший .ari-... елемент
        fr = catalog_frame(page)
        first_model = None
        if fr:
            # друкуємо всі видимі посилання рівня моделей
            try:
                links = fr.locator("#aripartstream a, #aripartstream [onclick], "
                                   "#aripartstream .ari-navigation-list-item")
                log("model-level clickable count:", links.count())
            except Exception:
                pass
        step(page, 14, "first_model_open", None, wait=2)

        log("DONE. Closing context to flush HAR")
        ctx.close()
        browser.close()
        log("HAR -> debug_out/session.har")


if __name__ == "__main__":
    main()
