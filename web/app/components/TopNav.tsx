"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

const LINKS = [
  { href: "/", label: "Overview", match: (p: string) => p === "/" },
  { href: "/images", label: "Product images", match: (p: string) => p.startsWith("/images") },
  { href: "/excise", label: "Excise returns", match: (p: string) => p.startsWith("/excise") },
];

type Theme = "system" | "light" | "dark";
const NEXT_THEME: Record<Theme, Theme> = { system: "light", light: "dark", dark: "system" };
const THEME_LABEL: Record<Theme, string> = { system: "Auto", light: "Light", dark: "Dark" };

function applyTheme(theme: Theme) {
  const root = document.documentElement;
  if (theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
}

export default function TopNav() {
  const pathname = usePathname() ?? "/";
  const [theme, setTheme] = useState<Theme>("system");

  useEffect(() => {
    try {
      const saved = localStorage.getItem("ops.theme") as Theme | null;
      if (saved && saved in NEXT_THEME) setTheme(saved);
    } catch {
      // storage can be unavailable (private windows); the default is fine
    }
  }, []);

  function cycle() {
    const next = NEXT_THEME[theme];
    setTheme(next);
    applyTheme(next);
    try {
      localStorage.setItem("ops.theme", next);
    } catch {
      // not persisted; still applied for this page
    }
  }

  return (
    <header className="topbar">
      <div className="topbar-in">
        <Link href="/" className="brand" aria-label="Distributor Ops, overview">
          <span className="brand-mark" aria-hidden="true">
            DO
          </span>
          <span className="brand-name">Distributor Ops</span>
        </Link>
        <nav className="nav" aria-label="Tools">
          {LINKS.map((l) => (
            <Link key={l.href} href={l.href} aria-current={l.match(pathname) ? "page" : undefined}>
              {l.label}
            </Link>
          ))}
        </nav>
        <button
          type="button"
          className="theme-btn"
          onClick={cycle}
          title="Colour theme: automatic, light or dark"
        >
          <span className="theme-dot" aria-hidden="true" />
          {THEME_LABEL[theme]}
        </button>
      </div>
    </header>
  );
}
