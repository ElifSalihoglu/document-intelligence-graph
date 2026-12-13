import type { ReactNode } from 'react'

export function Page({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h1 className="mb-6 text-2xl font-semibold text-slate-900">{title}</h1>
      {children}
    </section>
  )
}
