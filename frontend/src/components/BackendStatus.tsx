import type { BackendHealth } from '../api/useBackendHealth'
import { buttonClass } from './EmptyState'

const styles = {
  loading: 'text-muted',
  ok: 'text-forest-deep',
  error: 'text-clay',
} as const

const dots = { loading: 'bg-muted', ok: 'bg-forest', error: 'bg-clay' } as const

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
        className={`inline-flex items-center gap-2 font-medium ${styles[health.state]}`}
        title={health.state === 'error' ? health.message : undefined}
      >
        <span aria-hidden="true" className={`size-2 rounded-full ${dots[health.state]}`} />
        {label}
      </span>
      {health.state === 'error' && (
        <>
          <span className="hidden max-w-xs truncate text-clay lg:inline">{health.message}</span>
          <button type="button" onClick={onRetry} className={buttonClass}>
            Retry
          </button>
        </>
      )}
    </div>
  )
}
