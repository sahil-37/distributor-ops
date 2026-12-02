# data/

Inputs for the product-image pipeline. The real catalogue exports go here and
are never committed (see `.gitignore`).

| File | What it is |
|---|---|
| `logo.png` | A placeholder watermark. The distributor's own logo is confidential; replace this with yours. |

A made-up catalogue to try the pipeline with is in
[`samples/catalogue.csv`](../samples/catalogue.csv):

```bash
INPUT_CSV=samples/catalogue.csv make source LIMIT=3
```

Any `.csv` or `.xlsx` export with the same column names works the same way.
