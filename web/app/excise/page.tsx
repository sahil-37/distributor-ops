import type { Metadata } from "next";

import ExciseApp from "./ExciseApp";

export const metadata: Metadata = { title: "Excise returns" };

export default async function ExcisePage({
  searchParams,
}: {
  searchParams: Promise<{ sample?: string }>;
}) {
  const sp = await searchParams;
  return (
    <div className="wrap ex">
      <header className="page-head">
        <p className="kicker">Massachusetts Form CT-1 · cigarettes and e-cigarettes</p>
        <h1>Excise Returns</h1>
        <p className="lede">
          Drop in a month of vendor invoices. Each one is read, checked against the filing rules
          and boxed on its own page, then the return&rsquo;s Schedule A is filled for you.
        </p>
      </header>
      <ExciseApp startWithSample={sp.sample === "1"} />
    </div>
  );
}
