# Distributor Ops

Back-office automation for a US wholesale distributor: two jobs its staff used
to do by hand, now in one platform. Each tool does the reading and checking,
shows where every answer came from, and leaves the final call to a person.

![The platform overview](docs/screenshots/overview.png)

| | **Product Images** | **Excise Returns** |
|---|---|---|
| The job | Find, verify and publish the right photo for every product in a ~5,700-item catalogue | Turn a month of vendor invoice PDFs into the state tobacco excise return |
| How | A vision-language model judges web photos against a written rubric; code re-checks its pick; a browser agent publishes | Position-based parsing of four vendor layouts, then filing rules for credits, duplicates and months |
| People | Review anything not confirmed; approve every replacement | Read the report and boxed pages before filing |
| Result | **4,801 images live** on the storefront; **0 wrong picks** in the final evaluation | **111 / 111 rows** matched four returns filed by hand |
| Read more | [docs/image-sourcing.md](docs/image-sourcing.md) | [docs/excise-returns.md](docs/excise-returns.md) |

## Try it in two minutes

```bash
make install     # Python venv, web app dependencies, Chromium (for the browser agent)
make dev         # excise API on :8000 + web app on :3000
```

Open **http://localhost:3000/excise?sample=1**. It runs on bundled sample
invoices, with no API keys and no database: twelve synthetic invoices from
four fictional vendors, drawn in the three layouts the parser reads
([how](samples/README.md)), covering every rule the tool applies.

![Excise Returns on the sample month](docs/screenshots/excise-results.png)

Open an invoice to see each value boxed on the page it was read from. Anything
not filed is set aside with its reason:

![A set-aside credit memo, with its values boxed](docs/screenshots/excise-set-aside.png)

The Product Images screens need a catalogue database. To try them, `make
demo-images` fills a local Postgres with a small fictional catalogue (invented
products and pictures, the pipeline's real flags) and starts the app on it. In
production they run on Neon (`DATABASE_URL` in `web/.env.local`), and sourcing
new images needs Serper and Gemini API keys in `.env`; both env files have
documented templates.

**Find an image** (`/images/find`): type one product, or upload a list of any
length (`.xlsx` or `.csv`; `samples/catalogue.csv` works) and pick which products
to run. Each product moves through the queues: in progress, then good to go, check
first or no photo. Doubtful photos wait for someone to use or reject them, and
misses can be tried again with a better description. **Upload to OMS** asks once,
then queues the good ones for the uploader (`scripts/images/worker.py`), and each
product shows uploading, uploaded, or why it failed. Finding photos needs only the
API keys; uploading also needs the database and a signed-in uploader.

![Product Images: catalogue vs photo, the verdict, and what wasn't confirmed](docs/screenshots/images-product.png)

## How it fits together

```
                       ┌──────────────────────── web app (Next.js) ───────────────────────┐
  people ──browser──▶  │  Overview     Product Images: review, approve,     Excise Returns │
                       │               replace, publish                      review, fill  │
                       └───────┬──────────────────────────────────────────────────┬────────┘
                               │ Postgres (Neon)                                   │ /api/excise/* (proxy)
                               ▼                                                   ▼
  catalogue ──▶ sourcing pipeline ──▶ products, reviews, jobs        excise API (FastAPI)
               search → screen → judge   ▲                                  │
               (Serper, Gemini)          │                           invoice PDFs → parse →
                                         │                           review rules → Form CT-1
               worker + browser agent ───┘ ──▶ order system (Playwright, no API)
```

- **One web app, two tools.** A shared shell and design system; the Excise
  screens call the Python service through the app's own origin, so there is
  one sign-in and no CORS.
- **Python does the work, the app shows it.** Both tools run from the command
  line as well (`excise …`, `images-source`, the scripts in `scripts/`); the
  web app is for review and decisions.
- **Nothing irreversible without a person.** Images replace existing ones only
  after approval; a return is a file someone reads and submits.

## Repository layout

```
src/imagesourcing/     product image pipeline: search, screening, vision rubric, gate, uploader
src/excise/            invoice parsing, filing rules, e-cigarette schedules, API, CLI
scripts/images/        operational runs: batch second pass, evaluation, bulk upload, sync
scripts/excise/        how the sample files were made: synthetic invoices, blank workbooks, synthetic export
web/                   the platform UI (Next.js 15, React 19, Drizzle, Postgres)
tests/images/          148 tests: rubric gate, confirmation, grids, batch runner, uploader safety (mock OMS)
tests/excise/          59 tests: every filing rule, control totals, the sample month, API, vendor config
samples/               shareable demo data and how it was made safe
docs/                  design write-ups, the failure log, screenshots
```

## Tests and checks

```bash
make test        # all Python (207) and web (44) tests, ~90 s (the browser-agent tests drive Chromium)
make test-fast   # excise, grid screening, batch runner: a few seconds
make lint        # ruff
make test-web    # Vitest and the TypeScript check
```

The excise tests assert the full sample month against values read off each
PDF by hand, so a parser change that shifts a single number fails the suite.

## Engineering choices

- **A wrong answer is worse than none.** A wrong photo becomes wrong orders; a
  wrong count becomes a wrong tax return. Both tools decline, or set a
  document aside with its reason, rather than guess.
- **Models where eyes are needed, code for everything checkable.** The vision
  model judges photos; pack counts and sizes are re-checked in code, which can
  only veto. Invoices have a real text layer, so no model or OCR is involved at
  all.
- **Every value shows its source.** Image decisions are traced to JSON; invoice
  values are boxed on the page they were read from.
- **Measured, not assumed.** The image pipeline's design was chosen by running
  three methods on the same 52 products and checking every pick by eye; the
  excise parser was diffed against four months of filed returns.

What went wrong along the way, and what changed because of it:
[docs/what-broke.md](docs/what-broke.md).

## Data and privacy

The distributor's identity, catalogue, pricing, invoices, returns, vendors
and logo are confidential, and none of them is in this repository. Everything
public is generated rather than cleaned up: the sample invoices are drawn from
scratch for fictional vendors, the catalogue rows are invented, and every
screenshot is taken of that synthetic data ([samples/README.md](samples/README.md)).
Real vendor details live in a private config file (`EXCISE_VENDORS`), real
catalogue data only in the production database.

## Tech stack

| Area | Tools |
|---|---|
| Models | Gemini 3.1 Flash-Lite (screening), Gemini 3.8 Flash (final pick), `google-genai`, Pydantic schemas, Batch API |
| Python | 3.11+, Pillow, PyMuPDF, openpyxl, pandas, FastAPI, Playwright |
| Web | Next.js 15, React 19, TypeScript, Drizzle ORM, Postgres (Neon) |
| Quality | pytest, Vitest, ruff, TypeScript strict |
