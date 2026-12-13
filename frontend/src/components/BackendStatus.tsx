import type { BackendHealth } from '../api/useBackendHealth'

const styles = {
  loading: 'bg-slate-100 text-slate-600',
  ok: 'bg-emerald-50 text-emerald-700',
  error: 'bg-red-50 text-red-700',
} as const

export function BackendStatus({ health, onRetry }: { health: BackendHealth; onRetry: () => void }) {
  const label =
    health.state === 'loading'
      ? 'Checking API…'
      : health.state === 'ok'
        ? 'API connected'
        : 'API unavailable'

  return (
    <div className="flex items-center gap-2 text-sm">
      <span
        role="status"
        className={`rounded-full px-3 py-1 font-medium ${styles[health.state]}`}
        title={health.state === 'error' ? health.message : undefined}
      >
        {label}
      </span>
      {health.state === 'error' && (
        <>
          <span className="hidden max-w-xs truncate text-red-700 lg:inline">{health.message}</span>
          <button
            type="button"
            onClick={onRetry}
            className="rounded-md border border-slate-300 px-2 py-1 text-slate-700 hover:bg-slate-100"
          >
            Retry
          </button>
        </>
      )}
    </div>
  )
}
