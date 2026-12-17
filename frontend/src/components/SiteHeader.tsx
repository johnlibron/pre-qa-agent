"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { api } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Review" },
  { href: "/rules", label: "Rules" },
  { href: "/runs", label: "Runs" },
  { href: "/switches", label: "Switches" },
  { href: "/how-it-works", label: "How it works" },
] as const;

export function SiteHeader() {
  const pathname = usePathname();
  const info = useQuery({ queryKey: ["info"], queryFn: api.info });
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-[1500px] items-center gap-6 px-4">
        <Link href="/" className="text-lg font-semibold tracking-tight text-slate-900">
          Pre-QA<span className="text-teal-700"> Agent</span>
        </Link>
        <nav className="flex flex-1 items-center gap-4 text-sm">
          {LINKS.map(({ href, label }) => (
            <Link
              key={href}
              href={href}
              aria-current={pathname === href ? "page" : undefined}
              className="text-slate-600 hover:text-slate-900 aria-[current=page]:font-medium aria-[current=page]:text-slate-900"
            >
              {label}
            </Link>
          ))}
        </nav>
        {info.data && (
          <span className="text-xs text-slate-500" data-testid="model-badge">
            Judge: <span className="font-mono text-slate-700">{info.data.model}</span>
            {info.data.offline && " (no API key)"}
            {info.data.model.startsWith("ollama:") && " (local, free)"}
            {info.data.model.startsWith("gemini:") && " (Google)"}
            <span className="mx-2 text-slate-300">·</span>
            Classifier: <span className="font-mono text-slate-700">{info.data.classifier}</span>
            <span className="mx-2 text-slate-300">·</span>
            OCR: <span className="font-mono text-slate-700">{info.data.ocr ?? "not installed"}</span>
          </span>
        )}
      </div>
    </header>
  );
}
