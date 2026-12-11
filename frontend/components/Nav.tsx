"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Experiments" },
  { href: "/plan", label: "Plan a test" },
  { href: "/peeking", label: "Peeking lab" },
];

export function Nav() {
  const pathname = usePathname();
  const active = (href: string) => (href === "/" ? pathname === "/" || pathname.startsWith("/experiments") : pathname.startsWith(href));
  return (
    <header className="nav">
      <Link href="/" className="brand">
        <span className="brand-mark">↗</span> Lift
        <span className="brand-sub">experimentation, done right</span>
      </Link>
      <nav>
        {LINKS.map((l) => (
          <Link key={l.href} href={l.href} className={active(l.href) ? "on" : ""}>
            {l.label}
          </Link>
        ))}
      </nav>
      <Link href="/new" className="btn primary small">
        + Analyse your data
      </Link>
    </header>
  );
}
