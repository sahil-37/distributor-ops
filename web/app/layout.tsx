import type { Metadata } from "next";

import TopNav from "./components/TopNav";
import "./globals.css";
// Detail-page, review-control and banner styles for the Product Images screens.
import "../globals.css";
import "./shell.css";

export const metadata: Metadata = {
  title: { default: "Distributor Ops", template: "%s · Distributor Ops" },
  description:
    "Back-office automation for a wholesale distributor: product image sourcing and excise return preparation.",
};

// Applies a saved colour theme before first paint, so a dark-theme user never
// sees a flash of the light page.
const THEME_BOOT = `try{var t=localStorage.getItem("ops.theme");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT }} />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,500;6..72,600&family=Public+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap"
        />
      </head>
      <body>
        <TopNav />
        <main>{children}</main>
      </body>
    </html>
  );
}
