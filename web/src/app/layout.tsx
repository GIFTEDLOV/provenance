import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import { Wordmark } from "@/components/ui";

export const metadata: Metadata = {
  title: "PROVENANCE — originality, adjudicated on-chain",
  description:
    "Submit a public GitHub repository. Validators independently judge whether it replicates a registered project, and the verdict is permanent on GenLayer.",
};

const NAV = [
  { href: "/", label: "Submit" },
  { href: "/registry", label: "Registry" },
  { href: "/about", label: "How it works" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded focus:bg-accent focus:px-3 focus:py-2 focus:text-ink-950">
          Skip to content
        </a>
        <header className="sticky top-0 z-40 border-b border-ink-700/70 bg-ink-950/80 backdrop-blur">
          <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-3.5 sm:gap-4 sm:px-5">
            <Wordmark />
            <nav className="flex items-center gap-1" aria-label="Main">
              {NAV.map((n) => (
                <Link
                  key={n.href}
                  href={n.href}
                  className="rounded-lg px-2 py-1.5 text-sm text-mist-300 transition-colors hover:bg-ink-800 hover:text-mist-100 sm:px-3"
                >
                  {n.label}
                </Link>
              ))}
            </nav>
          </div>
        </header>
        <main id="main" className="mx-auto max-w-6xl px-5 py-10">{children}</main>
        <footer className="mt-16 border-t border-ink-700/70">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 py-6 text-xs text-mist-400">
            <p>GenLayer Testnet Bradbury · chain 4221</p>
            <p className="font-mono">
              Validators agree on the verdict tier — not on the wording of the reasoning.
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
