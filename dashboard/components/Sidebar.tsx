"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Overview", icon: "◧" },
  { href: "/rings", label: "Fraud rings", icon: "◎" },
  { href: "/score", label: "Test a payment", icon: "⌁" },
  { href: "/accounts", label: "Account lookup", icon: "⌕" },
  { href: "/copilot", label: "AI copilot", icon: "✦" },
  { href: "/reports", label: "SQL reports", icon: "▤" },
];

export default function Sidebar() {
  const path = usePathname();
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark">S</div>
        <div>
          <div className="brand-name">UPI Sentinel</div>
          <div className="brand-sub">Fraud operations</div>
        </div>
      </div>
      <nav className="nav">
        {LINKS.map((l) => {
          const active = l.href === "/" ? path === "/" : path.startsWith(l.href);
          return (
            <Link key={l.href} href={l.href} className={active ? "active" : ""}>
              <span aria-hidden>{l.icon}</span>
              {l.label}
            </Link>
          );
        })}
      </nav>
      <div className="sidebar-foot">
        ML · NLP · Graph · GenAI
        <br />
        Synthetic data for demonstration
      </div>
    </aside>
  );
}
