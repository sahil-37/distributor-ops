import Link from "next/link";
import { sql } from "drizzle-orm";

import { db, hasDatabase } from "@/lib/db";

export const dynamic = "force-dynamic";

type ImageFigures = { products: number; accepted: number; published: number; waiting: number };

async function imageFigures(): Promise<ImageFigures | null> {
  if (!hasDatabase()) return null;
  try {
    const res = await db.execute<ImageFigures>(sql`select
      (select count(*) from products)::int as products,
      (select count(*) from products where status = 'accepted')::int as accepted,
      (select count(distinct product_id) from upload_jobs where state = 'done')::int as published,
      (select count(*) from products p where p.status = 'review'
         and not exists (select 1 from reviews r where r.product_id = p.id))::int as waiting`);
    return res.rows[0] ?? null;
  } catch {
    return null;
  }
}

const n = (v: number) => v.toLocaleString("en-US");

export default async function Overview() {
  const figures = await imageFigures();

  return (
    <div className="wrap">
      <header className="page-head">
        <p className="kicker">Back-office automation for a wholesale distributor</p>
        <h1>Distributor Ops</h1>
        <p className="lede">
          Two jobs the distributor&rsquo;s staff used to do by hand. Each tool does the reading
          and checking, shows where every answer came from, and leaves the final call to a
          person.
        </p>
      </header>

      <section className="tools" aria-label="Tools">
        <article className="tool">
          <div>
            <p className="tool-kicker">Catalogue · storefront</p>
            <h2>Product Images</h2>
            <p className="tool-desc">
              Finds, verifies and publishes the right photo for every product in a 5,700-item
              catalogue. A vision model judges the candidates, rules re-check its choice, and
              people review anything it could not confirm.
            </p>
          </div>

          {figures ? (
            <div className="figures">
              <div>
                <div className="figure-n">{n(figures.products)}</div>
                <div className="figure-l">products in the catalogue</div>
              </div>
              <div>
                <div className="figure-n">{n(figures.published)}</div>
                <div className="figure-l">images live on the storefront</div>
              </div>
              <div>
                <div className="figure-n">{n(figures.waiting)}</div>
                <div className="figure-l">waiting for a person to decide</div>
              </div>
            </div>
          ) : (
            <div className="figures">
              <div>
                <div className="figure-n">5,738</div>
                <div className="figure-l">products processed</div>
              </div>
              <div>
                <div className="figure-n">4,801</div>
                <div className="figure-l">images published</div>
              </div>
              <div>
                <div className="figure-n">0</div>
                <div className="figure-l">wrong picks in the final evaluation</div>
              </div>
            </div>
          )}

          <ol className="steps">
            <li>
              <span className="step-n">1</span>
              <span>
                <b>Search and screen.</b> Up to 40 web photos per product, screened four at a
                time.
              </span>
            </li>
            <li>
              <span className="step-n">2</span>
              <span>
                <b>Judge and check.</b> Finalists are read up close; code re-checks pack and size
                and can only veto.
              </span>
            </li>
            <li>
              <span className="step-n">3</span>
              <span>
                <b>Review and publish.</b> People approve here; a browser agent uploads to the
                order system.
              </span>
            </li>
          </ol>

          <div className="tool-actions">
            <Link className="ui-btn ui-btn-primary" href="/images/find">
              Find an image →
            </Link>
            {figures ? (
              <Link className="ui-btn ui-btn-quiet" href="/images">
                Review the catalogue
              </Link>
            ) : (
              <p className="tool-note">
                The review screens need the catalogue database. See <code>README.md</code> to
                connect one.
              </p>
            )}
          </div>
        </article>

        <article className="tool">
          <div>
            <p className="tool-kicker">Monthly tax filing</p>
            <h2>Excise Returns</h2>
            <p className="tool-desc">
              Reads a month of vendor invoice PDFs from four manufacturers in three different
              layouts, and fills Schedule A of the Massachusetts cigarette excise return. Every
              number is boxed on the page it was read from.
            </p>
          </div>

          <div className="figures">
            <div>
              <div className="figure-n">111/111</div>
              <div className="figure-l">rows matched four hand-filed returns</div>
            </div>
            <div>
              <div className="figure-n">3</div>
              <div className="figure-l">invoice layouts, four vendors</div>
            </div>
            <div>
              <div className="figure-n">1,782</div>
              <div className="figure-l">e-cigarette cells, 0 different</div>
            </div>
          </div>

          <ol className="steps">
            <li>
              <span className="step-n">1</span>
              <span>
                <b>Read.</b> Vendor, invoice number, dates and cigarette count, by position on the
                page.
              </span>
            </li>
            <li>
              <span className="step-n">2</span>
              <span>
                <b>Check.</b> Credit memos, duplicates, fee-only documents and other months are
                set aside, with the reason.
              </span>
            </li>
            <li>
              <span className="step-n">3</span>
              <span>
                <b>Fill.</b> Writes Schedule A, keeping any rows typed in by hand.
              </span>
            </li>
          </ol>

          <div className="tool-actions">
            <Link className="ui-btn ui-btn-primary" href="/excise">
              Open excise returns →
            </Link>
            <Link className="ui-btn ui-btn-quiet" href="/excise?sample=1">
              Try the sample month
            </Link>
          </div>
        </article>
      </section>

      <section className="principles" aria-label="How both tools are built">
        <div>
          <h3>A wrong answer is worse than none</h3>
          <p>
            A wrong photo becomes wrong orders; a wrong count becomes a wrong tax return. Both
            tools decline, or set a document aside, rather than guess.
          </p>
        </div>
        <div>
          <h3>Every value shows its source</h3>
          <p>
            Each image decision has a trace of what the model saw; each invoice value is boxed on
            the page it came from. Checking takes a glance, not a re-read.
          </p>
        </div>
        <div>
          <h3>People make the final call</h3>
          <p>
            Nothing replaces a published image or files a return without a person. The software
            does the reading and the checking.
          </p>
        </div>
      </section>
    </div>
  );
}
