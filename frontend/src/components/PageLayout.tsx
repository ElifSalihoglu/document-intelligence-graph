import { useId, type ReactNode } from 'react'

/** Page frame: an eyebrow, the h1 (always the navigation label), a lead sentence, then content. */
export function Page({
  title,
  eyebrow,
  lead,
  actions,
  children,
}: {
  title: string
  eyebrow?: string
  lead?: string
  actions?: ReactNode
  children: ReactNode
}) {
  return (
    <section>
      <header className="mb-8 flex flex-wrap items-end justify-between gap-4 border-b border-rule pb-5">
        <div className="max-w-2xl">
          {eyebrow && <p className="mb-1 text-xs font-medium tracking-widest text-clay uppercase">{eyebrow}</p>}
          <h1 className="font-serif text-3xl text-ink sm:text-4xl">{title}</h1>
          {lead && <p className="mt-2 text-base text-muted">{lead}</p>}
        </div>
        {actions}
      </header>
      {children}
    </section>
  )
}

export function Section({
  title,
  note,
  children,
}: {
  title: string
  note?: string
  children: ReactNode
}) {
  const headingId = useId()
  return (
    <section aria-labelledby={headingId} className="mb-10">
      <h2 id={headingId} className="font-serif text-xl text-ink">
        {title}
      </h2>
      {note && <p className="mt-1 max-w-2xl text-sm text-muted">{note}</p>}
      <div className="mt-3">{children}</div>
    </section>
  )
}
