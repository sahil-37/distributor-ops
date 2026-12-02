"""Write a synthetic e-cigarette sales export for the demo.

    python scripts/excise/make_sample_export.py samples/excise/ecig-sales-export.csv

Same shape as the sales system's "Velocity Report - Customer" export: 53
columns, no header row, report header fields repeated on every line. Stores,
addresses, phone numbers and products are invented; nothing comes from a real
export. Deterministic, so the file only changes when this script does.
"""

from __future__ import annotations

import csv
import sys

# name, street, city, state, zip
STORES = [
    ("CORNER MARKET", "12 ELM ST", "SPRINGFIELD", "MA", "01103"),
    ("HARBOR SMOKE SHOP", "48 WATER ST", "NEW BEDFORD", "MA", "02740"),
    ("MAIN STREET CONVENIENCE", "301 MAIN ST", "WORCESTER", "MA", "01608"),
    ("PINE HILL MART", "7 PINE HILL RD", "LOWELL", "MA", "01852"),
    ("RIVERSIDE FUEL & FOOD", "90 RIVER RD", "HAVERHILL", "MA", "01830"),
    ("COMMONS VARIETY", "5 COMMON ST", "SALEM", "MA", "01970"),
    ("LAKESIDE GROCERY", "210 LAKE AVE", "PITTSFIELD", "MA", "01201"),
    ("GRANITE STATE TOBACCO", "66 CENTRAL AVE", "DOVER", "NH", "03820"),
    ("OCEAN STATE QUICK STOP", "14 BROAD ST", "PAWTUCKET", "RI", "02860"),
    ("NUTMEG CONVENIENCE", "402 FARMINGTON AVE", "HARTFORD", "CT", "06105"),
]
PRODUCTS = [
    ("200101", "DISPOSABLE VAPE 5% MINT", "10", "10PK", "64.50"),
    ("200102", "DISPOSABLE VAPE 5% BERRY", "10", "10PK", "64.50"),
    ("200210", "POD 3% TOBACCO 4PK", "8", "4PK", "22.00"),
    ("200211", "POD 3% MENTHOL 4PK", "8", "4PK", "22.00"),
    ("200300", "POD DEVICE KIT", "8", "1", "118.00"),
    ("200410", "RECHARGEABLE VAPE 15K CLEAR", "5", "15K", "78.99"),
]


def rows():
    n = 0
    for s, (name, street, city, state, zip_) in enumerate(STORES):
        # a deterministic spread: 1-4 lines per store
        for k in range(1 + (s * 7) % 4):
            item, desc, pack, size, price = PRODUCTS[(s + k * 3) % len(PRODUCTS)]
            qty = 1 + (s + k) % 3
            day = 1 + (s * 5 + k * 9) % 30
            inv = 610100 + s * 10 + k
            row = [""] * 53
            row[0:6] = [
                "08/01/2026",
                "Velocity Report - Customer (Sample)",
                "Page -1 of 1",
                "Sample Distribution Co",
                "Date Range: 7/1/2026 thru 7/31/2026",
                "Customer",
            ]
            row[6] = str(1000 + s)
            row[7], row[8] = "Phone:", f"555010{s:04d}"
            row[9:14] = [name, street, city, state, zip_]
            row[14] = "Total w/Tax"
            row[16:25] = [
                "Item",
                "Description",
                "Pack",
                "UOM / Size",
                "Invoice Date",
                "Invoice Number",
                "Shipped",
                "Price",
                "Ext Price",
            ]
            row[25:31] = [item, desc, pack, size, f"07/{day:02d}/2026", str(inv)]
            row[31] = f"{qty:.2f}"
            ext = f"{qty * float(price):.2f}"
            row[33], row[34] = price, ext
            row[43], row[44], row[45] = "Customer Totals:", f"{qty:.2f}", ext
            row[48] = "GRAND TOTAL:"
            yield row
            n += 1
    # One line the export left without a state: it must be skipped, not filed.
    row = list(row)
    row[9:14] = ["WALK-IN CUSTOMER", "", "", "", ""]
    yield row


def main(path: str) -> None:
    lines = list(rows())
    grand_qty = sum(float(r[31]) for r in lines)
    grand_ext = sum(float(r[34]) for r in lines)
    for r in lines:
        r[49], r[50] = f"{grand_qty:.2f}", f"{grand_ext:,.2f}"
    with open(path, "w", newline="") as fh:
        csv.writer(fh).writerows(lines)
    print(f"wrote {len(lines)} rows to {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples/excise/ecig-sales-export.csv")
