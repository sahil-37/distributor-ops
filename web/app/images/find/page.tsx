import type { Metadata } from "next";

import FindImage from "./FindImage";

export const metadata: Metadata = { title: "Find an image" };

export default function FindImagePage() {
  return (
    <div className="wrap ex">
      <header className="page-head">
        <p className="kicker">Product images</p>
        <h1>Find an image</h1>
        <p className="lede">
          Type one product, or upload a list. You get back a checked photo for each, with the logo on
          it, ready to upload to the OMS.
        </p>
      </header>
      <FindImage />
    </div>
  );
}
