"""Browser-assisted invoice download, and an audit of what a month holds.

This does NOT log in for you and never handles your credentials. It opens a
real browser window with a saved profile, you sign in to the vendor portal
yourself, and then every PDF the site hands over is captured into the month
folder — including ones that open in a viewer rather than downloading.

    excise fetch "cigarettes oct 26" --vendor itg

The sign-in stays in the profile directory, so the next run usually opens
already logged in. Nothing is typed into the page by this script.

After downloading, check what you got:

    excise audit "cigarettes oct 26"
"""

import contextlib
import datetime as dt
import os
import sys

PROFILE = os.path.expanduser("~/.excise_browser_profile")

# Where each vendor's invoice list lives. These are the sign-in pages; the
# portals themselves decide where you land after authenticating.
VENDORS = {
    "itg": ("ITG Brands", "https://connect.itgbrands.com/#/login"),
    "pm": ("Philip Morris USA", "https://www.insightsc3m.com/"),
    "rjr": (
        "RJ Reynolds / Santa Fe",
        "https://www.engagevip.com/s/login/?ec=302&startURL=%2Fs%2F",
    ),
}

# Filing and stamp-ordering sites, for reference - not scraped by this script.
FILING = {
    "stamps": ("MA cigarette stamp orders", "https://maexcisestamp.dor.state.ma.us/cttt/"),
    "mtc": ("MassTaxConnect", "https://mtc.dor.state.ma.us/mtc/_/"),
}


def month_dir(folder):
    os.makedirs(os.path.join(folder, "done"), exist_ok=True)
    return os.path.join(folder, "done")


def unique_path(dest_dir, name):
    """Never overwrite: a repeat download lands beside the original."""
    base, ext = os.path.splitext(name)
    out = os.path.join(dest_dir, name)
    n = 2
    while os.path.exists(out):
        out = os.path.join(dest_dir, f"{base}({n}){ext}")
        n += 1
    return out


def run_browser(folder, vendor, timeout_min):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit(
            "Playwright is not installed. Run:\n"
            "    pip3 install playwright && python3 -m playwright install chromium"
        )

    dest = month_dir(folder)
    before = set(os.listdir(dest))
    grabbed = []

    if isinstance(vendor, tuple):
        label, start_url = vendor
    elif vendor:
        label, start_url = VENDORS[vendor]
    else:
        label, start_url = None, "about:blank"

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE,
            headless=False,
            accept_downloads=True,
            args=["--start-maximized"],
            no_viewport=True,
        )

        handled = set()

        def save(download):
            # The same download surfaces on both the context and the page, so
            # saving twice would cancel the transfer. Handle each one once.
            if id(download) in handled:
                return
            handled.add(id(download))
            name = os.path.basename(download.suggested_filename or "invoice.pdf")
            if not name.lower().endswith(".pdf"):
                name += ".pdf"
            out = unique_path(dest, name)
            try:
                download.save_as(out)
            except Exception as exc:
                print(f"  could not save {name}: {exc}")
                return
            grabbed.append(os.path.basename(out))
            print(f"  saved  {os.path.basename(out)}")

        # Downloads fire on the page, not the context, and a portal may open
        # the PDF in a new tab - so attach to the context, to every page that
        # already exists, and to each new one as it appears.
        ctx.on("download", save)

        # Some portals open the PDF in a tab instead of downloading it. Catch
        # those by pulling the bytes straight from the response.
        def on_response(resp):
            try:
                ctype = (resp.headers or {}).get("content-type", "")
                if "application/pdf" not in ctype.lower():
                    return
                url = resp.url
                if url.startswith("blob:"):
                    return
                if url in handled:
                    return
                body = resp.body()
                if not body.startswith(b"%PDF"):
                    return
                handled.add(url)
                name = os.path.basename(url.split("?")[0]) or "invoice.pdf"
                if not name.lower().endswith(".pdf"):
                    name += ".pdf"
                out = unique_path(dest, name)
                with open(out, "wb") as fh:
                    fh.write(body)
                grabbed.append(os.path.basename(out))
                print(f"  caught {os.path.basename(out)}  (opened in viewer)")
            except Exception:
                pass  # a response we could not read is not worth stopping for

        ctx.on("response", on_response)

        def attach(pg):
            pg.on("download", save)
            pg.on("response", on_response)

        for pg in ctx.pages:
            attach(pg)
        ctx.on("page", attach)

        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        attach(page)
        if start_url != "about:blank":
            try:
                page.goto(start_url, timeout=60000)
            except Exception as exc:
                print(f"could not open {start_url}: {exc}")

        print()
        print(f"Saving into: {dest}")
        if label:
            print(f"Opened {label}.")
        print(
            "Sign in yourself and download the month's invoices. Everything the\n"
            "site serves as a PDF is captured, including ones that open in a tab.\n"
            f"Close the browser window when you are finished "
            f"(or it stops after {timeout_min} min)."
        )
        print()

        deadline = dt.datetime.now() + dt.timedelta(minutes=timeout_min)
        try:
            while dt.datetime.now() < deadline:
                if not ctx.pages:
                    break
                try:
                    ctx.pages[0].wait_for_timeout(1000)
                except Exception:
                    break
        except KeyboardInterrupt:
            print("\nstopped")
        finally:
            with contextlib.suppress(Exception):
                ctx.close()

    after = set(os.listdir(dest))
    new = sorted(after - before)
    print()
    print(f"{len(new)} new file(s) in {dest}")
    return new


def audit(folder):
    """Report what is in the folder, and look for gaps worth checking."""
    from . import invoices as ex
    from .cli import find_pdfs

    pdfs = find_pdfs(folder)
    if not pdfs:
        sys.exit(f"no invoice PDFs under {folder}")

    recs = [ex.extract(p) for p in pdfs]
    month = ex.filing_month(folder)

    by_vendor = {}
    for r in recs:
        if r.invoice_date and r.vendor:
            by_vendor.setdefault(r.vendor.strip(), []).append(r)

    print(f"=== {folder} ===")
    print(f"PDFs: {len(pdfs)}")
    if month:
        print(f"filing month: {month}")
    print()

    for vendor in sorted(by_vendor):
        rows = sorted(by_vendor[vendor], key=lambda r: r.invoice_date)
        days = {r.invoice_date.date() for r in rows}
        print(
            f"{vendor:<20} {len(rows):>3} invoices  "
            f"{rows[0].invoice_date:%m/%d} .. {rows[-1].invoice_date:%m/%d}"
        )

        # Vendors invoice at very different rates - ITG almost daily, Philip
        # Morris weekly, Santa Fe irregularly - so a fixed "every weekday"
        # rule produces noise. Flag only a gap that is unusual for THIS
        # vendor: more than twice its own typical spacing in this batch.
        ordered = sorted(days)
        if len(ordered) >= 4:
            spacing = [(ordered[i + 1] - ordered[i]).days for i in range(len(ordered) - 1)]
            typical = sorted(spacing)[len(spacing) // 2]  # median
            limit = max(typical * 2, typical + 2)
            odd = [
                (ordered[i], ordered[i + 1])
                for i in range(len(ordered) - 1)
                if (ordered[i + 1] - ordered[i]).days > limit
            ]
            if odd:
                print(
                    f"     usually every ~{typical}d; longer gap after "
                    + ", ".join(f"{a:%m/%d} (to {b:%m/%d})" for a, b in odd)
                )

    # Duplicate invoice numbers across files
    seen = {}
    for r in recs:
        if r.invoice_no:
            seen.setdefault(str(r.invoice_no), []).append(r.name)
    dups = {k: v for k, v in seen.items() if len(v) > 1}
    if dups:
        print("\nsame invoice saved more than once:")
        for k, v in sorted(dups.items()):
            print(f"  {k}: {', '.join(v)}")

    print(f'\nNext: excise extract "{folder}"   (or open the web app)')
