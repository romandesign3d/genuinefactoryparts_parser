"""
Debug-скрипт №3 (v3): навігація по дереву ARI через aria-вузли.

Структура:
  - бренди: .brandLogoBox
  - під брендом: #ari_assemblies .ari-browse-catalog .item[aria=..]
  - глибше: клік по вузлу aria=A -> діти в ul#ari-hlvl-A > li.ari-hlvlItem[aria=..,rel=..]
  - хлібні крихти: #ari-breadCrumb .ari-breadCrumbItem
  - rel = folder | assembly

Йдемо: brand -> Troy-Bilt -> 11-Push -> 2024 Models -> 1-а модель
        -> мануал(и) -> Assemblies for.. -> 1-а схема -> parts

Запуск: ./venv/bin/python debug_drill.py
"""

import time
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).parent / "debug_out"
MAIN_URL = "https://www.genuinefactoryparts.com/en_US/ari-partstream.html"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def log(*a):
    print("[drill]", *a, flush=True)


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
                            loc.nth(j).click(timeout=1500, force=True)
                            log("cookie:", sel); time.sleep(1)
                except Exception:
                    pass
        time.sleep(0.6)


def dump(fr, n, label):
    (OUT / f"{n:02d}_{label}.html").write_text(fr.content(), encoding="utf-8")
    try:
        fr.frame_element().screenshot(path=str(OUT / f"{n:02d}_{label}.png"))
    except Exception:
        pass
    log(f"saved {n:02d}_{label}.*")


def children(fr, container_sel):
    """Список (title, aria, rel) видимих дітей у контейнері."""
    loc = fr.locator(f"{container_sel} > li.ari-hlvlItem")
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


def click_child(fr, container_sel, contains, wait=5):
    """Клікає li з потрібним текстом, повертає його aria (для наступного рівня)."""
    loc = fr.locator(f"{container_sel} > li.ari-hlvlItem")
    for i in range(loc.count()):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            t = (el.inner_text() or "").strip()
        except Exception:
            continue
        if contains.lower() in t.lower():
            aria = el.get_attribute("aria")
            el.scroll_into_view_if_needed(timeout=3000)
            el.click(force=True, timeout=6000)
            log(f"CLICK '{t}' (aria={aria}, rel={el.get_attribute('rel')})")
            time.sleep(wait)
            return aria, t
    log(f"NOT FOUND child ~ '{contains}' in {container_sel}")
    return None, None


def breadcrumb(fr):
    loc = fr.locator("#ari-breadCrumb .ari-breadCrumbItem")
    return [(loc.nth(i).inner_text() or "").strip() for i in range(loc.count())]


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 1600}, user_agent=UA)
        page = ctx.new_page()
        page.goto(MAIN_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(6)
        accept_cookies(page); time.sleep(2)
        fr = cf(page)

        # brand
        fr.locator(".brandLogoBox").first.click(force=True, timeout=6000)
        time.sleep(6); fr = cf(page)

        # Troy-Bilt (це .item у browse-catalog)
        tb = fr.locator('#ari_assemblies .ari-browse-catalog .item[title="Troy-Bilt"]').first
        tb_aria = tb.get_attribute("aria")
        tb.click(force=True, timeout=6000)
        log(f"clicked Troy-Bilt aria={tb_aria}"); time.sleep(6); fr = cf(page)
        cont = f"#ari-hlvl-{tb_aria}"

        log("groups:", [c[0] for c in children(fr, cont)][:20])
        a_grp, _ = click_child(fr, cont, "11-Push Walk-Behind Mowers", wait=6); fr = cf(page)
        cont = f"#ari-hlvl-{a_grp}"
        dump(fr, 22, "L3_years")

        log("years:", children(fr, cont))
        a_year, _ = click_child(fr, cont, "2024 Models", wait=6); fr = cf(page)
        cont = f"#ari-hlvl-{a_year}"
        dump(fr, 23, "L4_models")

        models = children(fr, cont)
        log(f"MODELS 2024 ({len(models)}):")
        for m in models[:30]:
            log("   ", m)

        if models:
            a_model, model_title = click_child(fr, cont, models[0][0], wait=6); fr = cf(page)
            cont = f"#ari-hlvl-{a_model}"
            dump(fr, 24, "L5_manuals")
            man = children(fr, cont)
            log(f"MANUALS for {model_title}: {man}")

            # Assemblies for ...
            asm = next((m for m in man if "assembl" in m[0].lower()), man[0] if man else None)
            if asm:
                a_asm, asm_title = click_child(fr, cont, asm[0], wait=6); fr = cf(page)
                cont = f"#ari-hlvl-{a_asm}"
                dump(fr, 25, "L6_schemas")
                schemas = children(fr, cont)
                log(f"SCHEMAS ({len(schemas)}): {[s[0] for s in schemas]}")
                log("breadcrumb:", breadcrumb(fr))

                if schemas:
                    a_sch, sch_title = click_child(fr, cont, schemas[0][0], wait=7); fr = cf(page)
                    dump(fr, 26, "L7_parts")
                    log("breadcrumb after schema:", breadcrumb(fr))
                    # шукаємо контейнер з parts
                    for sel in ["#ariPartList tr", "#ariPartList li", ".ari-part",
                                "[id^=ariPart] tr", "#ariReferenceList tr",
                                ".ariPartListItemWrapper", "#ari_parts .item"]:
                        c = fr.locator(sel).count()
                        if c:
                            log(f"  parts selector '{sel}': {c}")

        log("DONE drill v3.")
        browser.close()


if __name__ == "__main__":
    main()
