# Product Images: the sourcing agent

An AI agent that finds, verifies and publishes the correct product photo for
every item in a wholesale catalogue. A **vision-language model** makes the
judgement calls (is this the right product, which photo is best, should it
decline), a **web image search API** supplies candidates, **deterministic
business rules** re-check every decision, and a **browser agent** publishes
approved images into the distributor's order-management system (OMS), which
has no API.

Built for and used by a US wholesale distributor: ~5,700 SKUs that had no
product imagery, now live on the storefront their customers order from.

![Review dashboard: every product with its chosen photo, flag severity and the checks it could not complete](screenshots/images-dashboard.png)

## Results

| | Products |
|---|---|
| Catalogue rows processed | 5,738 |
| Accepted with a verified image | 5,290 (92%) |
| Passed every check with nothing to flag | 1,691 |
| Declined: no candidate was the right product | 254 |
| Waiting for a human decision | 83 |
| **Published to the live storefront** | **4,801** |

The first pass left 1,445 products with no image or a flagged one. A
redesigned second pass ([below](#second-pass-look-at-more-photos-read-fewer-closely))
gave 431 of them an image and proposed better photos for 338 more, and on a
hand-checked comparison it made **zero wrong picks** where the first design
made four.

## The core problem

Downloading product photos is easy. Knowing a photo is **the right one** is
the hard part.

A search for a 20 oz soda returns 2-liter bottles, 12-packs, old label
designs, the diet version, photos of a fridge shelf and images with a price sticker
on them. The catalogue itself is written in trade shorthand
(`CHIP CAN LG SALT & VIN`, `BATTERY 4CT 2PK AA`,
`<BRAND> NM GOLD BOX`), and the same word can mean different things: "OZ" is
volume on a drink and weight on a candy bar; "NM" is non-menthol.

The business rule that shapes everything: **a wrong image is worse than no
image.** Wholesale buyers order by the case, so the wrong flavour, size or
pack count on a listing turns into wrong orders and returns. The agent is
built to refuse, and to say why, rather than attach the closest-looking
picture.

## First pass: one call judges every candidate

```
 catalogue row  ──▶  normalize  ──▶  search (tool)  ──▶  filter  ──▶  VLM judge  ──▶  rule gate  ──▶  decision
 "AJAX DISH CASE      expand         Serper Google       drop stock     observe, gate,   re-check pack   accepted /
  12.6 OZ             trade          Images API,         photo sites    rank, choose     and size in     review /
  GRAPEFRUIT"         shorthand      10 candidates                      or decline       code            no_match
                                                                                                             │
                     publish (browser agent)  ◀──  human review (app)  ◀──  flags + watermark  ◀────────────┘
```

| Step | What happens | Tooling |
|---|---|---|
| Normalize | Expand trade abbreviations, drop vendor codes and bookkeeping marks from the **search query only**. The model always sees the original description. | Python |
| Search | Google Images search for the normalized description; keep the top 10. | **Serper.dev image search API** |
| Filter | Drop stock-photo agencies (watermarked by definition). Resolution is deliberately not a filter: a small correct photo beats a large wrong one. | Python |
| Judge | All candidates go to the vision-language model in **one call** with the row's name, unit size and pack count. It follows a five-step rubric ([below](#the-acceptance-framework)) and returns a schema-validated verdict. | **Gemini 3.1 Flash-Lite**, `google-genai`, Pydantic response schema, temperature 0 |
| Gate | Re-check the model's choice in plain code against the catalogue's pack count and size. Code can only revoke, never approve. | Python |
| Flag | Name what could *not* be verified, for a reviewer to act on. | Python |
| Review | People browse, filter, approve, reject or replace picks. | Next.js, React, Postgres |
| Publish | A browser agent drives the OMS admin UI, 30 images per request, and counts an upload done only when the server's reply names the file. | **Playwright** |

Every model call is traced to JSON (prompts, per-candidate observations, gate
results, verdict, token usage), so any decision can be audited afterwards.

## Second pass: look at more photos, read fewer closely

After the first pass, 1,445 products still had no image, or one flagged for
a pack/single mismatch or low confidence. Widening the search (more queries,
20 photos instead of 10) helped some, and exposed two limits of judging many
photos in one call:

1. **The model sees every image at the same internal size.** Gemini charges a
   flat ~1,090 tokens per image whatever its resolution. Twenty photos in a
   call means twenty small views, and the label's small print (size, flavour,
   pack count) is exactly what gets lost.
2. **Notes get attached to the wrong photo.** On one 19-photo call the
   model's notes described the front of a Chex Mix bag while its pick pointed
   at the back of the bag.

So the second pass splits the job: cheap, coarse screening over many photos,
then careful reading of a few.

```
 row + previous failure ──▶ query enhancer ──▶ 4 searches ──▶ ≤40 photos ──▶ 2×2 lettered grids ──▶ shortlist ≤6
  (text model rewrites                                                       one small call each:     "strong" first
   shorthand into what a                                                     "could this be it?"
   shopper would type)                                                        (cheap model, lenient)
                                                                                                         │
 upgrade-only outcome ◀── single-photo ◀── rule gate ◀── final pick: each finalist trimmed of background ◀┘
 (no image: applied;       confirmation       (code)      plus enlarged close-ups, stronger model,
  has image: proposed)     (the pick alone)               copies out the label text it read
```

| Screening grid: four candidates per call, a letter above each | A finalist and the close-up sent with it |
|---|---|
| ![A 2x2 screening grid](images/screening-grid.jpg) | ![A trimmed finalist and its enlarged close-up](images/finalist-closeup.jpg) |

- **Screening is deliberately loose.** It only asks "right brand and kind of
  product?", which is answerable at tile size, and keeps anything plausible.
  A screening mistake is cheap: a wrong photo let through is rejected later.
- **The final call sees 4–6 finalists, not 20,** each with its plain border
  trimmed and two enlarged crops, so the size and variant are legible. It
  uses the full rubric unchanged, on a stronger model; the final pick is one
  call per product, which is where quality is worth paying for.
- **The chosen photo is confirmed on its own,** falling back to the next
  finalist, so nothing can be mixed up across photos.
- **Upgrade-only.** A product that had no image takes the result
  automatically. A product that already had one gets a proposal on a
  side-by-side page; nothing is replaced without a person approving it.

### How it was evaluated

Three methods were run on the same 52 products (trial cases, a seeded sample
of every problem group, and already-correct products as controls), with
searches and downloads cached so only the judging differed. Every pick was
checked by eye.

| Method | Correct | Unsure | **Wrong** | No image |
|---|---|---|---|---|
| Wide single call (20 photos) | 23 | 6 | **4** | 19 |
| Grid screening + close-ups, cheap final model | 26 | 5 | **3** | 18 |
| Grid screening + close-ups, stronger final model | **30** | 7 | **0** | 15 |

The stronger final model mattered most on shorthand: it read `NM GOLD` as
Non-Menthol Gold where the cheaper one rejected every non-menthol pack. The
close-ups mattered on labels: the final call read `NET WT 3.75 OZ` off a bag
and rejected it for a 4.25 OZ row. Harness: [`compare_methods.py`](../scripts/images/compare_methods.py).

### The final check: one blended question, or three separate ones

The chosen photo is shown to the model alone before it is saved. That step
used to ask one question, "same product?". It now asks the model to write down
the brand and item in the row and in the photo, compare brand, item and variant
separately, and leave the decision to code (`decide_confirmation`): a
contradiction rejects, missing evidence goes to a person.

Both versions were run on 239 photos a person had already judged before
publishing. All of them had passed every earlier check.

| | Before | After |
|---|---|---|
| Approved photos stopped (of 206) | 26–27 | **11–12** |
| Held-back photos caught (of 33) | 7 | 8 |

Ranges are over repeated runs (three before, two after): the model's answers
shift a little between runs even at temperature 0, so one run is not a result.

At least three of the photos still stopped are real mistakes the person had
missed: a bottle photographed from its nutrition label, and two cables of
another brand. A stronger model, tried once, did no better on this step.

The limits matter as much: the check still lets through 25 of the 33 photos a
person held back. Many were held for presentation (a product tiny in the
frame), which it is not asked about, but some are wrong brands, mostly where
the catalogue row names no brand clearly. The check removes needless review; it
does not replace the person. Harness:
[`evaluate_confirm.py`](../scripts/images/evaluate_confirm.py).

### Running it at scale: the Batch API

The full second pass (1,445 products) ran through the Gemini Batch API at
about half price: 10,460 screening requests, then 1,440 final requests, as
asynchronous jobs. [`batch_retry.py`](../scripts/images/batch_retry.py) saves every stage to
disk, so the same command resumes a stopped run, and request files are
deleted once uploaded because the machine had 12 GB free.

| | Requests | Input tokens |
|---|---|---|
| Screening round | 10,460 | 15.2 M |
| Final round | 1,440 | 33.3 M |

Outcome: 431 products went from no image to an image (no-image products fell
from 690 to 259), 338 better photos were proposed, and 676 were left
unchanged.

### Deciding what publishes

[`upload_ready.py`](../scripts/images/upload_ready.py) selects images by rule: accepted, no
doubt flags, not blank, a fresh watermark, and the product filling at least
half the frame (a threshold calibrated on 381 images judged by eye). A random
spot check of its picks still found about 1 in 6 wrong, mostly a different
brand or item that no rule can see, so the full set was checked by eye before
upload. That residual brand/item error is the main open problem.

## The acceptance framework

This is the core of the project: an explicit, testable definition of what
makes a photo acceptable, split between what needs eyes (the model) and what
can be checked mechanically (code).

### 1. The model observes before it judges

For every candidate the model first records only what is visible, before
deciding anything: the flavour or variant printed on it, the container,
the per-unit size (or "not legible", never a guess), whether it shows a
single unit, a pack or both, the pack count if readable, whether the label is
legible, whether anything was **added on top** of the photo, and whether it is
official product photography or a shop snapshot.

Separating observation from judgement makes the reasoning inspectable: when a
decision is wrong, the trace shows whether the model misread the photo or
misapplied a rule.

### 2. Hard gates: any one failing makes a candidate ineligible

| Gate | Rule |
|---|---|
| **Variant** | The strictest gate. Whatever distinguishes this row from its shelf siblings must match: flavour, scent, colour, strength or nicotine level, formulation (regular / diet / zero / sensitive), model. A different variant is never acceptable however similar the packaging. A more specific name for the same thing is fine ("Mandarin Orange" for an ORANGE row). |
| **Container** | The packaging must be a form this product is actually sold in at this size (gum in a pack, not a bottle). If the catalogue names a container (`BTL`, `CAN`, `CARTON`), the photo must not contradict it. |
| **Size** | Compared as real quantities after unit conversion (1 L = 33.8 FL OZ, 1 LB = 16 OZ), not as text. "OZ" is resolved by product type: fluid ounces on drinks, weight on food and soap; the two are never converted into each other. |
| **Pack count** | A pack showing a different count than the catalogue fails. A single-unit shot asserts no pack count and passes. |
| **Clean** | Nothing added on top of the photo: no watermarks, no marketing badges or price flashes, no hands, people or staged props. Artwork printed on the real packaging is fine; the test is "added to the image?", not "is there text?". |

Gates **fail on contradiction, never on missing evidence.** Product photos
often don't show a legible size; that lowers confidence instead of rejecting
an otherwise correct photo.

### 3. Ranking: correctness first, then photo quality

Eligible candidates are ranked into representation tiers, all of them
acceptable:

| Tier | Shows |
|---|---|
| 1 | the single unit **and** the pack together |
| 2 | a clean single unit |
| 3 | the pack only, with name, variant and size legible |

Within a tier, and ahead of tier order, photo quality decides: official
studio photography on a plain background beats a shop or phone photo, and a
legible label beats an illegible one. A clean tier-3 pack shot beats a blurry
shelf photo that happens to show unit and pack.

### 4. Choose, or decline

If any candidate is eligible the model must pick one; declining is reserved
for "nothing passed the gates". It then re-reads its own observations for the
chosen photo and confirms the gates were applied honestly (self-consistency
check) before answering.

### 5. Deterministic gate in code

The model's choice is re-validated against the catalogue's real fields:

- the chosen candidate must have passed all of its own gates and carry no
  overlay;
- a pack showing the wrong count is revoked;
- a volume size (mL, L, FL OZ) is converted to millilitres and must match
  the catalogue within 6%.

Code can only **revoke** a choice, never approve one the model rejected. LLM
for the judgement that genuinely needs eyes; code for everything that can be
checked exactly.

### 6. Decision thresholds

| Model confidence (after the gate) | Status |
|---|---|
| ≥ 0.80 | `accepted` |
| 0.50 – 0.80 | `review`: a person decides |
| < 0.50, or no eligible candidate | `no_match`: no image rather than a wrong one |

Confidence means "how sure this is the right product, clearly photographed".
The rubric explicitly forbids lowering it just because a photo shows a unit
instead of a pack.

### 7. Flags: making the checks you *couldn't* run visible

Passing the gates means nothing contradicted the catalogue. It does not mean
everything was confirmed. Each accepted product carries named flags for what
was not verified, and a severity of `clean`, `flagged` or `blunder`:

| Flag | Meaning |
|---|---|
| Single unit shown for a multipack row | Right product, but the buyer can't see the pack they receive |
| Pack shown for a single-unit row | The photo shows a case for a product sold singly |
| Pack count not readable | A pack is shown but its count couldn't be read |
| Size not legible on the packaging | The catalogue size was never confirmed against the photo |
| Catalogue has no size to check | The row has no usable size, so neither side could be checked |
| Size/format qualifier not confirmed | The row says KING SIZE, JUMBO or MINI and the photo doesn't show it |
| Label not readable | Name, variant or size can't be read |
| Not official product photography | A shop or phone photo; acceptable, but a better one likely exists |
| Assorted/variety row | Mixed flavours, so no single photo is strictly correct |
| Model expressed doubt | Confidence at or below 0.90 |

Flags mark what a person should confirm, and they decide what publishes
without one. A photo that is merely unconfirmed (size not printed, one unit
shown for a case) publishes; a photo the model doubted, or a shop snapshot,
waits for a person. That let the client publish thousands of correct images
immediately and spend review time only where it mattered.

### Business rules for publishing

- Only `accepted` products publish; `review` items need a human decision first.
- Products are matched in the OMS by **exact item number**. Zero or several
  matches means skip and report, never guess.
- Images go only into the distributor's own image slot. The OMS also has a
  shared master slot that other distributors read; the agent verifies which
  slot is active before every write and refuses otherwise.
- An upload counts as done only when the server's response names that file
  as a success. The UI's success toast is not trusted.
- Only watermarked images are published; a missing or out-of-date watermark
  stops the product rather than falling back to the unbranded original.
- A product that already has an image is never silently replaced by a later
  run. Only products with no image take a new result automatically; anything
  else becomes a side-by-side proposal a person approves.
- Everything is resumable: every outcome is written as it happens, so a crash
  or an expired session picks up where it stopped.

## What broke along the way

The full list, with causes and fixes, is in
[`what-broke.md`](what-broke.md). The ones that changed the design:

| What happened | Why | What changed |
|---|---|---|
| 145 published images had a black square behind the product | Transparent PNGs were flattened with `convert("RGB")`, which keeps whatever colour the invisible pixels store | Composite onto white; re-saved and re-published the affected images |
| A run sat idle for 8+ minutes on one product | A CDN kept trickling bytes, so the per-read timeout never fired | A total download deadline and size cap, a 4-minute limit per product, and a signal that dumps every thread's stack |
| Fewer flags looked like a better photo, but wasn't | One trial "upgrade" replaced a correct pack shot with a photo of its barcode label | Upgrades became proposals; the rubric now requires the front of the product; a single-photo confirmation step |
| A 20-photo call picked the back of a bag | The model's notes and its pick referred to different photos | Grid screening plus 4–6 finalists; confirmation on the pick alone |
| Credits ran out mid-run and 64 products were recorded as errors | Billing errors were treated as product failures | Quota and billing errors now stop the run, and it resumes where it stopped |
| Rules picked images that were confidently wrong | Wrong brand or item looks fine to every rule | Rule selection plus a human check; recorded as the main open problem |

![Transparent PNGs before and after the fix](images/transparency-bug.jpg)

## The interface

**Product detail.** What the catalogue says next to what the model read off
the photo, the model's verdict and confidence, and every check that couldn't
be completed. A reviewer can approve, reject, or paste a link to a better
image, which is then squared, watermarked and queued for upload.

![Product detail: catalogue vs photo, verdict, and the flags explaining what wasn't confirmed](screenshots/images-product.png)

**A correct refusal.** The model rejected every candidate and said why, one
line per photo, so no image was attached. (The screenshots use the demo
catalogue from `make demo-images`: invented products and pictures, the
pipeline's own flags and wording.)

![A declined product with the model's per-candidate reasons](screenshots/images-declined.png)

**Browse and act in bulk.** Filter by status, flag severity, category and
upload state, select products, then re-run sourcing on them, download their
images, or send them to the OMS.

![Browse page with status, severity, category and upload filters](screenshots/images-browse.png)

## Engineering notes

- **Repeatable.** Temperature 0 and strict response schemas, so re-running a
  product gives the same verdict, and batch and normal calls send byte-for-byte
  the same request (shared request builders).
- **Long runs survive.** Retries with backoff, hard per-request deadlines,
  resumable state for every run, and a thread-safe API client (two threads once
  built two clients and one was closed mid-request).
- **LLM where eyes are needed, code everywhere else.** Size and pack count are
  re-checked in code; image size, blank images and watermark freshness are
  measured, not asked.
- **Image generation was tried and rejected.** AI background replacement is
  implemented in `enhance.py` but switched off: across 34 test products it was
  inconsistent and often overpowered the product. Real photos on white won.

## Tech stack

| Area | Tools |
|---|---|
| Vision-language models | Gemini 3.1 Flash-Lite (screening, confirmation), Gemini 3.8 Flash (final pick), `google-genai`, Pydantic schemas, Batch API |
| Search | Serper.dev Google Images API |
| Pipeline | Python 3.11+, Pillow, openpyxl |
| Review app | Next.js 15, React 19, TypeScript, Drizzle ORM, PostgreSQL |
| Browser agent | Playwright |
| Tests | pytest, Vitest, ruff (see the main README) |

## Run it

```bash
make install                         # .venv, web app, Chromium
cp .env.example .env                 # add SERPER_API_KEY and GEMINI_API_KEY
INPUT_CSV=samples/catalogue.csv make source LIMIT=3
.venv/bin/images-review              # static review page for the picks
make test
```

The real catalogue and logo are confidential: `samples/catalogue.csv` is a
ten-row made-up catalogue and `data/logo.png` a placeholder watermark. Each
row costs one search and one model call, so start with a small `LIMIT`.
Screenshots are of a fictional demo catalogue (`make demo-images`), never the
real one.

The review screens in the web app need the catalogue database (Neon Postgres;
`DATABASE_URL` in `web/.env.local`, schema in `web/lib/schema.ts`, created with
`npm run db:push`). Publishing needs an account on the target OMS, so it won't
run as-is; the OMS-specific selectors are isolated in
[`oms_selectors.py`](../src/imagesourcing/phase2/oms_selectors.py).

## Layout

```
src/imagesourcing/
    phase1/normalize.py      catalogue shorthand → search query
    phase1/query_enhance.py  text model: shorthand → shopper queries (second pass)
    phase1/search.py         Serper image search, multi-query merge
    phase1/process.py        filter, download, flatten, trim, close-ups, size checks
    phase1/screen.py         2×2 lettered grids and the screening call
    phase1/verify.py         the vision rubric, final call, confirmation
    phase1/gate.py           deterministic re-check of the model's choice
    phase2/                  browser-agent uploader and OMS selectors
    pipeline.py              first pass, one product end to end
    grid_pipeline.py         second pass, one product end to end
    batch_gemini.py          Batch API request files, submit, poll, results
    flags.py                 what-wasn't-confirmed flags and severity
    config.py                every threshold, model name and path
scripts/images/
    batch_retry.py           second pass for every product via the Batch API
    resource_issues.py       second pass, normal calls; outcomes and --apply
    compare_methods.py       side-by-side evaluation of judging methods
    upload_ready.py          rule-based selection of what publishes
    bulk_upload_oms.py    30-at-a-time bulk uploader
    push_to_web.py           sync results into the review app's database
    worker.py                processes replacements people submit in the app
web/app/images/              the review screens
```
