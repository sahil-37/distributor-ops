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
invoices, with no API keys and no database: twelve vendor invoices from a real
month, with every identifying number and every price made up
([how](samples/README.md)), covering
every rule the tool applies.

![Excise Returns on the sample month](docs/screenshots/excise-results.png)

Open an invoice to see each value boxed on the page it was read from. Anything
not filed is set aside with its reason:

![A set-aside credit memo, with its values boxed](docs/screenshots/excise-set-aside.png)

The Product Images screens need the catalogue database (`DATABASE_URL` in
`web/.env.local`) and, to source new images, Serper and Gemini API keys in
`.env`. Both env files have documented templates (`.env.example`,
`web/.env.example`).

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
scripts/excise/        how the sample files were made: redaction, blank workbooks, synthetic export
web/                   the platform UI (Next.js 15, React 19, Drizzle, Postgres)
tests/images/          123 tests: rubric gate, grids, batch runner, uploader safety (mock OMS)
tests/excise/          50 tests: every filing rule, the sample month, API, redaction tool
samples/               shareable demo data and how it was made safe
docs/                  design write-ups, the failure log, screenshots
```

## Tests and checks

```bash
make test        # all Python (173) and web (29) tests, ~90 s (the browser-agent tests drive Chromium)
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

The distributor's catalogue, pricing, invoices, returns and logo are
confidential and are not in this repository. Everything under `samples/` is
either invented or redacted and verified; [samples/README.md](samples/README.md)
explains how. Screenshots of the Product Images screens show the sourced
photos without the distributor's watermark.

## Tech stack

| Area | Tools |
|---|---|
| Models | Gemini 3.1 Flash-Lite (screening), Gemini 3.8 Flash (final pick), `google-genai`, Pydantic schemas, Batch API |
| Python | 3.11+, Pillow, PyMuPDF, openpyxl, pandas, FastAPI, Playwright |
| Web | Next.js 15, React 19, TypeScript, Drizzle ORM, Postgres (Neon) |
| Quality | pytest, Vitest, ruff, TypeScript strict |
