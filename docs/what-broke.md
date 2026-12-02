# What broke, and what changed because of it

Failures from running both tools in production, in roughly the order they
happened. Each entry lists what was seen, the cause, the fix, and what now
guards against it. Product Images first (a ~5,700-SKU catalogue), then Excise
Returns.

# Product Images

## Judging

### A 20-photo call picked the back of the bag
- **Seen:** for `CHEX MIX 8/4.25OZ BOLD`, the wide second pass accepted a
  photo of the back of the bag.
- **Cause:** with 19 candidates in one call, the model's notes described a
  correct front-of-bag photo while its `best_index` pointed at a different
  one. Nothing in the rubric can see that mismatch.
- **Fix:** a single-photo confirmation step: the chosen photo is shown alone
  and must be confirmed as the front of the same product, falling back to the
  next eligible candidate. Later, grid screening cut the final call to 4–6
  photos.
- **Guard:** `tests/test_resource_issues.py::TestSinglePhotoConfirmation`.

### "Fewer flags" was not "better photo"
- **Seen:** in the first trial of the second pass, three of six automatic
  upgrades were worse to the eye. A correct Newport pack shot was replaced by
  a photo of its barcode shelf label.
- **Cause:** the upgrade rule compared flags, and the barcode label carried
  fewer flags than the real photo.
- **Fix:** the bad swaps were restored from backups. A product with an image
  now only gets a *proposal* a person approves; the rubric requires the photo
  to show the front of the product (labels, text cards, nutrition panels and
  backs of packs fail).
- **Guard:** `TestOutcome` in `tests/test_resource_issues.py`.

### The cheap model misread trade shorthand
- **Seen:** `NEWPORT NM GOLD BOX` returned no match; the model rejected every
  Non-Menthol pack as "not GOLD".
- **Cause:** `NM` (non-menthol) was not decoded.
- **Fix:** found by the 52-product comparison; the final pick now runs on a
  stronger model, which decoded it. The query enhancer also decodes
  shorthand before search.

### Marketing badges and the rubric
- **Seen:** the wide method accepted a Powerade photo with a `20oz 24 PACK`
  badge composited on it; the grid method's close-ups exposed the badge and it
  was rejected, as the rubric requires.
- **Lesson:** close-ups make the existing rules enforceable; they did not
  need new rules.

## Images

### Transparent PNGs published on black
- **Seen:** product photos with a black (sometimes streaked) square behind the
  product, both in screening grids and in **145 published images**.
- **Cause:** `Image.convert("RGB")` drops the alpha channel and keeps whatever
  colour the invisible pixels store, usually black. About 3% of candidates are
  such PNGs.
- **Fix:** `process.flatten_to_rgb` composites onto white; both the model
  input and the saved catalogue image use it. The 145 images were re-saved
  from the same source photo (no model calls) and the 120 already published
  were re-uploaded.
- **Guard:** `TestTransparency` in `tests/test_grid.py`.

### Blank and tiny images
- **Seen:** placeholders and products occupying a corner of the frame.
- **Fix:** `blank_reason` drops one-colour or sub-50 px images before
  screening. `product_fill` measures how much of the frame the product spans,
  after trimming the white canvas *and* the photo's own plain border (a first
  version was fooled by light-grey cards). The 0.5 threshold was calibrated on
  381 images judged by eye: it catches 27 of 33 "too small" photos and fails
  13 of 348 good ones.
- **Guard:** `TestBlankGuard`, `TestProductFill`.

## Long runs

### A download that never finished
- **Seen:** a batch run sat at 0% CPU for 8+ minutes on one product.
- **Cause:** a CDN kept the connection alive by trickling bytes, so the
  per-read timeout never fired.
- **Fix:** downloads stream against a 30 s total deadline and a 20 MB cap;
  each product's preparation has a 4-minute limit in a daemon thread;
  `kill -USR1 <pid>` dumps every thread's stack without stopping the run.
- **Guard:** `TestDownloadLimits`, `TestDeadline`.

### "The client has been closed"
- **Seen:** the query enhancer failed intermittently under parallel load.
- **Cause:** two threads created the Gemini client at once; one was
  garbage-collected and closed mid-request.
- **Fix:** client creation behind a lock.

### Credits ran out mid-run
- **Seen:** the finish stage of the batch run recorded 64 products as errors.
- **Cause:** the account's prepaid credits ran out; billing errors were
  handled like product failures and saved as final results.
- **Fix:** quota and billing errors are recognised, leave the product
  unfinished, and stop the run with a message; the same command resumes it.
- **Guard:** `TestQuotaStop`.

### Spending cap during the evaluation
- **Seen:** the last 11 products of the comparison failed for every method,
  including all the control products.
- **Fix:** rerun after the cap was raised. Since then every run is sized and
  costed before it starts (`--dry-run`), and a run stops after five errors in
  a row instead of burning through targets during an outage.

### A dead connection froze a run for hours
- **Seen:** early production run stuck on one product for three hours.
- **Fix:** a hard per-request deadline on every model call, plus retries with
  backoff for transient 503/"deadline expired" errors.

### A full disk
- **Constraint:** 12 GB free for a run whose requests inline ~50 M tokens of
  images.
- **Design:** candidate photos are not stored between batch rounds (finalists
  are downloaded again), images sent to the model are capped at 1,024 px, and
  each request file is deleted once uploaded.

## Review app

### Every product read as "never uploaded"
- **Cause:** with Drizzle, a bound parameter made the SELECT-list and
  GROUP BY expressions differ, so Postgres rejected the grouped query, and an
  unqualified column reference matched the wrong table.
- **Fix:** qualified column and an inlined constant.
- **Guard:** `app/lib/__tests__/uploadStatusExpr.test.ts`.

### Product pages rendered unstyled
- **Cause:** the stylesheet with the detail-page styles was never imported by
  the layout.
- **Fix:** one import.

# Excise Returns

### Quantities written as text
- **Seen:** diffing a generated Schedule A against a return filed by hand:
  every value matched by eye, but the schedule's totals came out wrong.
- **Cause:** cigarette counts and invoice numbers were written as strings, so
  the spreadsheet's sums skipped them.
- **Fix:** written as numbers; the e-cigarette side converts quantity and
  price columns the same way.
- **Guard:** `test_schedule_a_is_written_as_numbers_and_keeps_hand_entered_rows`,
  `test_quantities_and_prices_are_numbers_not_text`.
- **Lesson:** compare output with real filed returns, not with expectations.

### The parser was chosen by file name
- **Seen:** an invoice saved under a different name produced nothing, with no
  error.
- **Cause:** vendor detection looked at the download's file name.
- **Fix:** the vendor is identified from the invoice text; the file name is a
  fallback only when the text is unreadable, and when it carries an invoice
  number it is cross-checked against the printed one.
- **Guard:** `test_vendor_comes_from_the_text_not_the_file_name`.

### A highlight on the wrong copy of a value
- **Seen:** on a Philip Morris credit memo, the "invoice date" box sat on
  `CANCELS INVOICE … DATED 07/16/2026` halfway down the page, not on the date
  under "Date of Document". The value was right; the box was not.
- **Cause:** the box was placed on the first occurrence of the value in the
  text stream, and a credit memo prints the same date twice.
- **Fix:** each box goes on the occurrence nearest its printed label. Rerun
  over all 126 real invoices: every value identical, one box moved.
- **Guard:** `test_highlight_sits_under_its_label_not_on_a_repeat`.
- **Lesson:** the boxes are what a reviewer trusts, so they need tests of
  their own, not just the values.

### Making shareable samples
Two flaws in the redaction tool, both caught by its own checks before
anything was published:
- **Redacting one address line wiped the lines around it.** Text boxes are
  taller than the line spacing on the Philip Morris and RJR layouts, and
  redaction removes every glyph its box touches. Now only the middle band of
  each line is redacted, and the tool refuses to write a sample unless the
  original and the sample hold exactly the same words once the substitutions
  are applied.
- **An account number was matched inside a longer figure on the next line.**
  A search clipped to one word's box reached into the line below. Hits must now
  sit on the matched word's own line.
- **The first sample set hid who the buyer was, but not what it bought.**
  Invoice, order and purchase-order numbers and every price were left as
  printed. None of them names the distributor, but a manufacturer could look
  an invoice number up, and the prices are the distributor's costs. They are
  now all made up: reference numbers of the same length, amounts scaled by a
  random factor per invoice. The parser reads some fields in the order the
  text is stored in the PDF, and a redacted value is rewritten at the end of
  that order, so the first attempt lost the ITG and Philip Morris invoice
  numbers; the extraction check caught it. Same-length values are now edited
  inside the page's own text strings, which keeps their order, font and
  position.
- **Guard:** `tests/excise/test_redact_samples.py`, on a synthetic PDF with
  tightly packed lines.

# Platform

### `make upload` published for real
- **Seen:** the Makefile said "dry run by default", but nothing set the dry-run
  flag, so a bare `make upload` would have written to the live storefront.
- **Fix:** `DRY ?= 1`; going live needs an explicit `make upload DRY=`.

# Still open

- **Wrong brand or item, confidently.** A random spot check of rule-selected
  images found about 1 in 6 wrong: a guitar slide for a "pipe slider", a car
  charger for an iPhone cable, a branded cooler for a generic one. These pass
  every rule, so a person still checks before publishing. The next step is a
  stricter brand/item check in the confirmation call, measured against the
  same hand-labelled set.
