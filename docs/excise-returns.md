# Excise Returns: invoice automation

Automates the monthly Massachusetts tobacco excise return for a wholesale
distributor. Vendor invoices arrive as PDFs from four manufacturers, in three
different layouts; the figures have to be transcribed into the state's Form
CT-1 workbook by the 20th of the following month. This tool reads the PDFs,
pulls the four values the return needs, and fills the schedule. A review
screen shows each number boxed on the page it came from.

Validated against four months already filed by hand: **111 of 111 rows match
on cigarette count and vendor.**

![The sample month, read and checked](screenshots/excise-results.png)

## Try it

```bash
make install
make dev            # then open http://localhost:3000/excise?sample=1
```

The sample month is twelve synthetic invoices from four fictional vendors,
drawn in the three layouts the parser reads (see
[`samples/README.md`](../samples/README.md)). It
exercises every rule below: a credit memo and the invoice it reverses, a
duplicate download, a fee-only debit memo, a two-page invoice, and one invoice
from the following month.

Without the web app, the same from the command line:

```bash
.venv/bin/excise extract samples/excise/invoices --month 7
.venv/bin/excise extract samples/excise/invoices --month 7 --write \
    --template samples/excise/form-ct1-template.xlsx --out /tmp/schedule-a.xlsx
```

The report is the point: read it before writing anything.

## Why it is not just "parse the PDF"

Most of the work is in the cases where a naive reading is confidently wrong.

**Credit memos look identical to purchases.** A credit for a cancelled order
prints its quantities as *positive* numbers, so reading it as an invoice adds
a 174,000-cigarette purchase that never happened. Credit memos are caught by
their markers, and when one names the invoice it cancels, that original is
set aside too, so the pair nets to zero.

**Multi-page invoices print the totals box on every page but fill it only on
the last.** Page 1 shows an empty box and the line items continue under
`* BROUGHT FORWARD *`. Reading page 1 finds nothing; summing the line items
double-counts the carried-forward rows. The parser walks the pages backwards
and takes the first filled total.

![Page 2 of a two-page invoice, with the total boxed](screenshots/excise-multipage.png)

**Every vendor prints several dates, and they disagree.** One layout shows four
within a few lines of each other (invoice, billing, order, customer order).
The order date differs from the invoice date in **all 62** invoices of one
vendor and **all 38** of two others, often falling in the previous month. Each
date is anchored to its own printed label.

**The text layer is not in reading order.** These PDFs emit text in an
inconsistent sequence (one vendor's files list every label in one block and
every value in another), so values are located by *position on the page*,
with each column window measured from its own header. Position is what stays
stable across months.

**Units differ by layout.** Two print a cigarette count; the third prints
thousands, so `24.0` means 24,000.

## Verification you can see

Every extracted value is drawn as a box on the page it was read from, using
the coordinates the parser actually used, not a text search after the fact.
A glance confirms the right field was taken.

![Invoice number, invoice date and cigarette total boxed on a sample invoice](screenshots/excise-highlight.png)

*The invoice number and date are boxed; the billing and order dates just
below are left alone. At the foot, Total Cigarettes is boxed and Total
Quantity is not.*

Nothing is dropped silently. Credit memos, the invoices they reverse,
duplicates, fee-only documents and invoices from other months collect under
**Set aside**, each with its reason and its own viewable page.

![Set aside: five documents, each with its reason](screenshots/excise-set-aside.png)

## The rules

The decision is made once, in [`excise/review.py`](../src/excise/review.py),
and used by both the command line and the web app, so they cannot disagree.
An invoice is filed only when none of these applies, checked in order:

| Status | Rule |
|---|---|
| Credit memo | Recognised by its markers (`CREDIT MEMO`, `CANCELS INVOICE …`, net credit transfer); never filed |
| Reversed by credit | The original invoice a credit memo in the batch cancels |
| No cigarettes | A minimum-order fee, or other tobacco products billed by weight |
| Duplicate | Same vendor and invoice number as a file already seen |
| Needs review | A field could not be read; never guessed |
| Other month | A filed date (invoice or received) is outside the filing month |

### Filing-month rule

A purchase belongs to the month it was **received**, so an invoice dated 30
Sep and received 1 Oct belongs to the October return. Every date on the
invoice is read, and two cases are kept apart:

- **Excluded:** a date that gets filed (invoice or received) is outside the
  month, so the invoice belongs to another return.
- **Noted:** only an order or billing date is outside. That is routine
  (ordered 31 Aug, invoiced 1 Sep), so the invoice is kept and the dates are
  listed.

Without that distinction one month would have lost two legitimate invoices
whose order dates fell in the prior month. If the wrong month is selected,
the return comes out empty rather than quietly wrong.

### Writing the workbook

Rows are written into Schedule A of the month's Form CT-1 workbook, grouped by
vendor. Quantities and invoice numbers are written as numbers so the
schedule's totals add up. Rows typed in by hand for paper invoices are
kept and re-appended below. In the web app, **Download Schedule
A** fills a blank copy of the form; **Fill my workbook…** fills your own.

## E-cigarettes

A second return, filed from a sales-system CSV export rather than PDFs.
Massachusetts sales go to Schedule C, everything else to Schedule B-2;
schedules filled by hand pass through untouched. Verified against a filed
month: **1,782 cells identical, 0 different.**

![E-cigarettes: the sample export split into Schedules C and B-2](screenshots/excise-ecig.png)

**Checked against its own total.** The report prints its grand total on every
line. Every line is added up and compared with it, so an export that was cut
short or edited is reported as not tying before anyone files it. Lines with no
state cannot go on either schedule; they are listed with their value, so filed
plus skipped always equals the report. The file is named for the month the
report covers, not the month it is prepared in.

```bash
.venv/bin/excise ecig samples/excise/ecig-sales-export.csv samples/excise/ecig-template.xlsx
```

## Downloading invoices

```bash
.venv/bin/excise fetch "cigarettes oct 26" --vendor acme
.venv/bin/excise audit "cigarettes oct 26"
```

`fetch` opens a browser with a saved profile. **You sign in yourself**: the
tool never handles credentials and types nothing into the page. Every PDF the
portal serves is captured, including ones that open in a viewer tab. Logging
in is deliberately not automated: scripting three vendor portals would mean
storing credentials, and it would break silently when a site changes, which is
the worst failure mode for a tax filing.

`audit` reports what a folder holds per vendor and flags unusual gaps,
measured against each vendor's own rhythm. One vendor invoices near-daily,
another weekly and a third irregularly, so a fixed "every weekday" rule would
be all false alarms.

## How it was validated

Cross-checked against four months of returns already prepared by hand:

| Check | Result |
|---|---|
| Cigarette count | 111 / 111 |
| Vendor | 111 / 111 |
| Invoice date | 110 / 111 |
| Invoice number vs file name (independent sources) | 100 / 100 |
| Date field coverage | every date on all 126 invoices |
| E-cigarette schedule vs filed return | 1,782 cells, 0 differences |

The single invoice-date difference is a typo in the hand-filled sheet (it
reads 5/17; the invoice reads 5/27), confirmed by opening the PDF.

The test suite ([`tests/excise/`](../tests/excise)) runs every rule against
hand-made records and the full sample month against values read off each PDF
by hand.

## Layout

| File | |
|---|---|
| `src/excise/invoices.py` | PDF parsing: layout detection, per-layout rules, value positions; Schedule A writer |
| `src/excise/vendors.py` | Which vendor prints which layout, their names on the return, portals (configurable) |
| `src/excise/review.py` | What is filed and why the rest is set aside; the month check |
| `src/excise/ecig.py` | E-cigarette schedules from the sales export |
| `src/excise/fetch.py` | Browser-assisted download and folder audit |
| `src/excise/api.py` | HTTP API for the web app: sessions, page images, exports |
| `src/excise/cli.py` | `excise extract / ecig / fetch / audit / serve` |
| `web/app/excise/` | The review screens |
| `scripts/excise/` | How the sample files were made: synthetic invoices, blank workbooks, synthetic export |

Python 3.11+, PyMuPDF, openpyxl, pandas and FastAPI. No OCR: every invoice has
a real text layer, so values are read directly, which is faster and more
reliable than recognising digits.

## Real vendors

The code knows layouts, not companies. The vendors' names as they must appear
on the return, the text that tells their invoices apart, their download file
names and portals are kept in a private JSON file, named by `EXCISE_VENDORS`
in `.env` (format in [`src/excise/vendors.py`](../src/excise/vendors.py)).
Without it, the fictional sample vendors are used; the sample month is always
read with those.

Written for one distributor's filing workflow. The layout rules match its
vendors' invoices as they stand; a new vendor or a changed layout is reported
for review rather than guessed at.
