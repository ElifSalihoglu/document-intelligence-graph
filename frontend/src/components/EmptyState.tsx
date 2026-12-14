import type { ReactNode } from 'react'

export function EmptyState({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children?: ReactNode
}) {
  return (
    <div className="border-y border-dashed border-rule px-2 py-12">
      <h2 className="font-serif text-lg text-ink">{title}</h2>
      <p className="mt-1 max-w-xl text-sm text-muted">{description}</p>
      {children}
    </div>
  )
}

export const buttonClass =
  'inline-flex items-center justify-center rounded-md border border-ink/30 bg-transparent px-3 py-1.5 text-sm font-medium text-ink hover:bg-paper-deep disabled:cursor-not-allowed disabled:opacity-50'

export const primaryButtonClass =
  'inline-flex items-center justify-center rounded-md border border-forest bg-forest px-3.5 py-1.5 text-sm font-medium text-paper hover:bg-forest-deep disabled:cursor-not-allowed disabled:opacity-50'

export const inputClass =
  'rounded-md border border-ink/30 bg-paper px-3 py-1.5 text-sm text-ink placeholder:text-muted'
