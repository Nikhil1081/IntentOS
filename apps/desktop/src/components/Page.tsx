import type { ReactNode } from "react";

export function Page({ title, intro, action, children }: { title: string; intro?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-5xl px-5 py-8 sm:px-8">
      <header className="mb-7 flex flex-wrap items-start justify-between gap-4">
        <div><h1 className="font-display text-3xl">{title}</h1>{intro && <p className="mt-1 max-w-prose text-muted">{intro}</p>}</div>{action}
      </header>
      {children}
    </div>
  );
}
