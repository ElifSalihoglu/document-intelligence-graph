import { useEffect, useState } from 'react'
import { getCapabilities, type Capabilities } from './capabilities'

export type CapabilitiesState =
  | { state: 'loading' }
  | { state: 'ready'; capabilities: Capabilities }
  | { state: 'unknown' } // the lookup failed: do not block anything because of it

export function useCapabilities(): CapabilitiesState {
  const [state, setState] = useState<CapabilitiesState>({ state: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    getCapabilities(controller.signal)
      .then((capabilities) => {
        if (!controller.signal.aborted) setState({ state: 'ready', capabilities })
      })
      .catch(() => {
        if (!controller.signal.aborted) setState({ state: 'unknown' })
      })
    return () => controller.abort()
  }, [])

  return state
}
