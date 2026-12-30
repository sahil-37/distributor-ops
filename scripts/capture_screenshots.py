"""Capture the documentation screenshots from a running app.

    make dev                                   # in another terminal
    python scripts/capture_screenshots.py      # writes docs/screenshots/*.png

Screenshots are public, so they are only ever taken of synthetic data: the
excise sample month, and for Product Images the demo catalogue
(`make demo-images`, see scripts/images/demo_data.py). Never point this at a
real catalogue. Without the demo database, pass --excise-only.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def settle(page: Page) -> None:
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(400)


# Sticky bars would be painted over a tall element while it is captured.
UNSTICK = ".topbar, .summary, .controls { position: static !important; }"


def shoot(page: Page, name: str, full_page: bool = False, clip_selector: str | None = None) -> None:
    path = OUT / f"{name}.png"
    if clip_selector:
        style = page.add_style_tag(content=UNSTICK)
        page.locator(clip_selector).first.screenshot(path=path)
        style.evaluate("el => el.remove()")
    else:
        page.screenshot(path=path, full_page=full_page)
    print(f"  {path.relative_to(OUT.parents[1])}")


def open_invoice(page: Page, text: str) -> None:
    card = page.locator(".inv", has_text=text).first
    card.locator(".inv-head").click()
    card.locator(".stage img").wait_for()
    page.wait_for_timeout(300)
    card.scroll_into_view_if_needed()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:3000")
    ap.add_argument("--excise-only", action="store_true")
    ap.add_argument("--product", default="900204", help="product id for the detail-page shot")
    ap.add_argument("--declined", default="900701", help="product id for the declined-product shot")
    ap.add_argument("--only", help="capture just this shot (e.g. overview)")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900}, device_scale_factor=2, accept_downloads=True
        )
        page = ctx.new_page()

        page.goto(f"{args.base}/")
        settle(page)
        shoot(page, "overview", full_page=True)
        if args.only == "overview":
            browser.close()
            return

        page.goto(f"{args.base}/excise")
        settle(page)
        shoot(page, "excise-intake")

        page.goto(f"{args.base}/excise?sample=1")
        page.locator(".summary").wait_for()
        settle(page)
        shoot(page, "excise-results")

        open_invoice(page, "40100231")
        shoot(page, "excise-highlight", clip_selector=".inv.is-open")
        page.locator(".inv.is-open .inv-head").click()

        # Opens on page 2 of 2, where the cigarette total was read.
        open_invoice(page, "3100004521")
        shoot(page, "excise-multipage", clip_selector=".inv.is-open")
        page.locator(".inv.is-open .inv-head").click()

        page.locator(".vgroup.is-aside").scroll_into_view_if_needed()
        open_invoice(page, "70200398")
        shoot(page, "excise-set-aside", clip_selector=".vgroup.is-aside")

        page.goto(f"{args.base}/excise")
        settle(page)
        page.get_by_role("tab", name="E-cigarettes").click()
        with page.expect_download():
            page.get_by_role("button", name="Try it with a sample export").click()
        page.locator(".result").wait_for()
        settle(page)
        shoot(page, "excise-ecig")

        ctx.add_init_script("localStorage.setItem('ops.theme', 'dark')")
        page = ctx.new_page()
        page.goto(f"{args.base}/excise?sample=1")
        page.locator(".summary").wait_for()
        settle(page)
        shoot(page, "excise-dark")
        page.close()
        ctx.add_init_script("localStorage.setItem('ops.theme', 'light')")
        page = ctx.new_page()

        if not args.excise_only:
            page.goto(f"{args.base}/images?severity=clean")
            settle(page)
            shoot(page, "images-dashboard")
            first = page.locator("a.card").first.get_attribute("href")

            page.goto(f"{args.base}/images/browse")
            settle(page)
            shoot(page, "images-browse")

            page.goto(f"{args.base}/images?severity=blunder")
            settle(page)
            declined = page.locator("a.card").first.get_attribute("href")

            product = f"/images/product/{args.product}" if args.product else first
            page.goto(f"{args.base}{product}")
            settle(page)
            shoot(page, "images-product")

            if args.declined:
                declined = f"/images/product/{args.declined}"
            page.goto(f"{args.base}{declined}")
            settle(page)
            shoot(page, "images-declined", full_page=True)

        browser.close()


if __name__ == "__main__":
    main()
