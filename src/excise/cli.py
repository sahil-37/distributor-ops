"""Command line for the excise tools.

    excise extract "cigarettes oct 26"            # report only
    excise extract "cigarettes oct 26" --write    # fill the Form CT-1 template
    excise ecig "oct dump.csv" "Template E-Cigs.xlsx"
    excise fetch "cigarettes oct 26" --vendor acme # browser-assisted download
    excise audit "cigarettes oct 26"              # what a month folder holds
    excise serve                                  # the API behind the web UI

A month folder holds the invoice PDFs (loose or under done/) and the month's
TemplateFormCT*.xlsx. Read the report before writing anything.
"""

from __future__ import annotations

import argparse
import glob
import os
import shutil
import sys

from . import ecig, fetch
from . import invoices as inv
from .review import STATUS_LABELS, guess_month, included, review


def find_pdfs(folder: str) -> list[str]:
    pdfs = sorted(glob.glob(os.path.join(folder, "done", "*.pdf")))
    pdfs += sorted(glob.glob(os.path.join(folder, "*.pdf")))
    # Stamp purchases (MassTaxConnect receipts) belong to Schedule 1, not A.
    return [p for p in pdfs if "MassTaxConnect" not in os.path.basename(p)]


def cmd_extract(args) -> None:
    folder = args.folder.rstrip("/")
    if not os.path.isdir(folder):
        sys.exit(f"no such folder: {folder}")
    pdfs = find_pdfs(folder)
    if not pdfs:
        sys.exit(f"no invoice PDFs found under {folder}")

    records = [inv.extract(p) for p in pdfs]
    if args.received_date == "invoice":
        for r in records:
            if r.invoice_date:
                r.received_date = r.invoice_date

    month = args.month or inv.filing_month(folder) or guess_month(records)
    reviewed = review(records, month)
    if args.keep_out_of_month:
        for x in reviewed:
            if x.status == "outside":
                x.status = "ok"
    rows = included(reviewed)

    print(f"=== {folder} ===")
    summary = [
        ("PDFs scanned", len(pdfs)),
        ("Filing month", month or "unknown (no month check)"),
        ("Included", len(rows)),
    ]
    for status, label in STATUS_LABELS.items():
        n = sum(1 for x in reviewed if x.status == status)
        if status != "ok" and n:
            summary.append((label, n))
    for label, value in summary:
        print(f"{label + ':':<20}{value}")
    print()

    by_vendor: dict[str, list] = {}
    for r in rows:
        by_vendor.setdefault(r.vendor, []).append(r)
    print(f"{'Vendor':<20}{'Invoices':>9}{'Cigarettes':>14}")
    total = 0
    for v in sorted(by_vendor):
        n = sum(x.cigarettes for x in by_vendor[v])
        total += n
        print(f"{v.strip():<20}{len(by_vendor[v]):>9}{n:>14,}")
    print(f"{'TOTAL':<20}{len(rows):>9}{total:>14,}\n")

    print(f"  {'Received':<11}{'Inv date':<11}{'Invoice no':<13}{'Vendor':<20}{'Cigs':>9}")
    for r in sorted(rows, key=lambda r: (r.vendor or "", r.invoice_date)):
        print(
            f"  {r.received_date:%m/%d/%Y} {r.invoice_date:%m/%d/%Y} "
            f"{str(r.invoice_no):<13}{r.vendor.strip():<20}{r.cigarettes:>9,}"
        )

    aside = [x for x in reviewed if not x.included]
    if aside:
        print("\nSet aside (not written):")
        for x in aside:
            r = x.record
            why = [STATUS_LABELS[x.status]]
            if x.duplicate_of:
                why.append(f"same invoice as {x.duplicate_of}")
            if x.month_note:
                why.append(x.month_note)
            why += r.notes
            print(f"  {r.name}: invoice {r.invoice_no or '?'} - {'; '.join(why)}")

    noted = [x for x in reviewed if x.included and x.month_note]
    if noted:
        print("\nKept, for information:")
        for x in noted:
            print(f"  invoice {x.record.invoice_no}: {x.month_note}")

    if not args.write:
        print("\n(report only - rerun with --write to fill the template)")
        return

    template = args.template or inv.find_template(folder)
    if not template:
        sys.exit("no TemplateFormCT*.xlsx found in the folder (or pass --template)")
    out = args.out or template.replace(".xlsx", "_filled.xlsx")
    if os.path.abspath(out) == os.path.abspath(template):
        shutil.copy2(template, template + ".bak")
        print(f"\nbacked up the original to {template}.bak")
    written, kept = inv.write_schedule_a(template, rows, out)
    print(f"\nwrote {written} rows to Schedule A of {out}")
    if kept:
        print(f"kept {kept} hand-entered row(s) for paper invoices")


def cmd_ecig(args) -> None:
    for path in (args.dump, args.template):
        if not os.path.exists(path):
            sys.exit(f"no such file: {path}")
    try:
        out = args.out or ecig.output_name(ecig.reconcile(ecig.read_export(args.dump)))
        res = ecig.fill(args.dump, args.template, out)
    except ecig.EcigError as exc:
        sys.exit(str(exc))
    print(f"rows in dump:       {res['total']}")
    print(f"Schedule C (MA):    {res['schedule_c']}")
    print(f"Schedule B-2:       {res['schedule_b2']}")
    if res["skipped"]:
        print(f"skipped (no state): {res['skipped']}")
    check = res["check"]
    print(f"\nfiled:              ${check['filed_amount']:,.2f}")
    for row in check["skipped_rows"]:
        print(f"not filed:          ${row['amount']:,.2f}  invoice {row['invoice']} has no state")
    if check["ties"]:
        print(f"report total:       ${check['printed']['amount']:,.2f}  every line accounted for")
    elif check["ties"] is False:
        print(
            f"*** DOES NOT TIE: the lines add up to ${check['amount']:,.2f} "
            f"({check['quantity']:g} units) but the report's own total is "
            f"${check['printed']['amount']:,.2f} ({check['printed']['quantity']:g} units). "
            "Export it again before filing. ***"
        )
    else:
        print("the export prints no grand total, so nothing to check against")
    if check["outside_period"]:
        print(f"*** outside the report's dates: invoices {', '.join(check['outside_period'])} ***")
    print(f"\nwrote {res['out']}")


def cmd_fetch(args) -> None:
    folder = args.folder.rstrip("/")
    os.makedirs(os.path.join(folder, "done"), exist_ok=True)
    if args.vendor and args.vendor not in fetch.portals():
        known = ", ".join(sorted(fetch.portals())) or "none configured"
        sys.exit(f"unknown vendor {args.vendor!r}; vendors with a portal: {known}")
    target = fetch.FILING[args.filing] if args.filing else args.vendor
    fetch.run_browser(folder, target, args.minutes)
    print()
    fetch.audit(folder)


def cmd_audit(args) -> None:
    folder = args.folder.rstrip("/")
    if not os.path.isdir(folder):
        sys.exit(f"no such folder: {folder}")
    fetch.audit(folder)


def cmd_serve(args) -> None:
    from .api import serve

    serve(args.host, args.port)


def main(argv: list[str] | None = None) -> None:
    # EXCISE_VENDORS (the private vendor config) usually lives in .env.
    from dotenv import load_dotenv

    load_dotenv()
    ap = argparse.ArgumentParser(prog="excise", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("extract", help="read a month of invoice PDFs, optionally fill Schedule A")
    p.add_argument("folder", help="month folder, e.g. 'cigarettes oct 26'")
    p.add_argument("--write", action="store_true", help="fill the month's Form CT-1 template")
    p.add_argument(
        "--template", help="workbook to fill (default: TemplateFormCT*.xlsx in the folder)"
    )
    p.add_argument("--out", help="output path (default: <template>_filled.xlsx)")
    p.add_argument(
        "--month",
        type=int,
        choices=range(1, 13),
        metavar="1-12",
        help="filing month (default: from the folder name, else the invoices)",
    )
    p.add_argument(
        "--keep-out-of-month",
        action="store_true",
        help="keep invoices whose filed dates fall in another month",
    )
    p.add_argument(
        "--received-date",
        choices=["delivery", "invoice"],
        default="delivery",
        help="Received Date column: the printed delivery date (default) or the invoice date",
    )
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("ecig", help="fill the e-cigarette schedules from a sales export")
    p.add_argument("dump", help="the CSV export, with no header row")
    p.add_argument("template", help="the e-cigarette return workbook")
    p.add_argument("--out", help="output path (default: <Mon_Year>_ecigs.xlsx)")
    p.set_defaults(func=cmd_ecig)

    p = sub.add_parser("fetch", help="open a browser to download invoices (you sign in)")
    p.add_argument("folder")
    p.add_argument(
        "--vendor",
        help="portal to open: a vendor key from the vendor config (EXCISE_VENDORS)",
    )
    p.add_argument("--filing", choices=sorted(fetch.FILING), help="open a filing site instead")
    p.add_argument("--minutes", type=int, default=45, help="how long to stay open")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("audit", help="report what a month folder holds, and unusual gaps")
    p.add_argument("folder")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("serve", help="run the API the web UI talks to")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
