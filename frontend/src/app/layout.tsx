import type { Metadata } from "next";
import type { ReactNode } from "react";
import { SiteHeader } from "@/components/SiteHeader";
import { Providers } from "./providers";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Pre-QA Agent", template: "%s · Pre-QA Agent" },
  description: "Checks reports against compliance rules before a reviewer sees them: code first, an LLM only where judgement is needed.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col bg-slate-50 text-slate-900">
        <Providers>
          <SiteHeader />
          <main className="mx-auto w-full max-w-[1500px] flex-1 px-4 py-6">{children}</main>
          <footer className="mx-auto w-full max-w-[1500px] px-4 py-6 text-xs text-slate-500">
            Demo only. The sample reports, people and companies are made up. The agent is advisory: it flags what a reviewer
            should look at and never passes or fails a report.
          </footer>
        </Providers>
      </body>
    </html>
  );
}
