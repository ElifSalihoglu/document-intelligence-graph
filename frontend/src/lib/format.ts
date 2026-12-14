export function formatSize(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export const formatDateTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export const formatSeconds = (seconds: number | null | undefined) =>
  seconds == null ? '—' : seconds < 10 ? `${seconds.toFixed(2)} s` : `${seconds.toFixed(1)} s`

export const formatMs = (ms: number | null | undefined) =>
  ms == null ? '—' : ms < 10 ? `${ms.toFixed(1)} ms` : `${Math.round(ms)} ms`

export const formatCount = (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString())

export const pageCount = (n: number) => `${n} ${n === 1 ? 'page' : 'pages'}`
