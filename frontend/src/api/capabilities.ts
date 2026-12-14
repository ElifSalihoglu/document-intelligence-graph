import { failure, send, unexpectedResponse } from './http'

export type Capabilities = {
  extraction: { available: boolean; reason: string | null }
}

/** What the server can do right now. Never contains settings or secrets. */
export async function getCapabilities(signal?: AbortSignal): Promise<Capabilities> {
  const response = await send('/capabilities', { signal })
  if (!response.ok) throw await failure(response)
  const body = (await response.json().catch(() => null)) as { extraction?: { available?: unknown } } | null
  if (typeof body?.extraction?.available !== 'boolean') throw unexpectedResponse()
  return body as Capabilities
}
