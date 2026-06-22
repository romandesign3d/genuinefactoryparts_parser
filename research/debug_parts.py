"""
Debug-скрипт №4: доходимо до конкретної схеми (Blade) і розкриваємо структуру
списку деталей (Ref / OEM / опис), щоб зафіксувати селектори парсера.

Запуск: ./venv/bin/python debug_parts.py
"""

import re
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).parent / "debug_out"
MAIN_URL = "https://www.genuinefactoryparts.com/en_US/ari-partstream.html"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def log(*a):
    print("[parts]", *a, flush=True)


def cf(page):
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
                            loc.nth(j).click(timeout=1500, force=True); time.sleep(1)
                except Exception:
                    pass
        time.sleep(0.6)


def click_li(fr, aria_container, contains, wait=6):
    loc = fr.locator(f"#ari-hlvl-{aria_container} > li.ari-hlvlItem")
    for i in range(loc.count()):
        el = loc.nth(i)
        if not el.is_visible():
            continue
        t = (el.inner_text() or "").strip()
        if contains.lower() in t.lower():
            a = el.get_attribute("aria")
            el.click(force=True, timeout=6000); time.sleep(wait)
            return a
    return None


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 1600}, user_agent=UA)
        page = ctx.new_page()
        page.goto(MAIN_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(6); accept_cookies(page); time.sleep(2)
        fr = cf(page)

        fr.locator(".brandLogoBox").first.click(force=True); time.sleep(6); fr = cf(page)
        tb = fr.locator('#ari_assemblies .ari-browse-catalog .item[title="Troy-Bilt"]').first
        a = tb.get_attribute("aria"); tb.click(force=True); time.sleep(6); fr = cf(page)
        a = click_li(fr, a, "11-Push Walk-Behind Mowers"); fr = cf(page)
        a = click_li(fr, a, "2024 Models"); fr = cf(page)
        # перша модель
        loc = fr.locator(f"#ari-hlvl-{a} > li.ari-hlvlItem")
        m0 = loc.nth(0); model_title = (m0.inner_text() or '').strip()
        a_model = m0.get_attribute("aria"); m0.click(force=True); time.sleep(6); fr = cf(page)
        log("model:", model_title)

        # асамблеї в main-панелі
        asm = fr.locator('#ari_assemblies .item[rel="assembly"]')
        log("assembly thumbnails:", asm.count())
        # клікаємо Blade
        clicked = False
        for i in range(asm.count()):
            el = asm.nth(i)
            if (el.get_attribute("title") or "") == "Blade":
                log("clicking Blade, slug=", el.get_attribute("slug"))
                el.click(force=True); clicked = True; break
        if not clicked and asm.count():
            asm.nth(0).click(force=True)
        time.sleep(8); fr = cf(page)
        (OUT / "30_parts_blade.html").write_text(fr.content(), encoding="utf-8")
        try:
            fr.frame_element().screenshot(path=str(OUT / "30_parts_blade.png"))
        except Exception:
            pass
        log("saved 30_parts_blade.*")

        # пробуємо різні селектори списку деталей
        for sel in ["#ariReferenceList tr", "#ariPartList tr", ".ari-part-row",
                    "[id^=ariRef]", "#ariAssemblyInfo tr", ".ariPartListItem",
                    ".ari-partlist-item", "#ariPartsList li", "table tr"]:
            c = fr.locator(sel).count()
            if c:
                log(f"  '{sel}': {c}")

        log("DONE.")
        browser.close()


if __name__ == "__main__":
    main()
