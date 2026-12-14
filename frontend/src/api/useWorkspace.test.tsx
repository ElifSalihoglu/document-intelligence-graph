import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { accepted, doc, json, record, summaryOf } from '../test/fixtures'
import { LIST_POLL_INTERVAL_MS, MAX_LIST_POLLS, useWorkspace } from './useWorkspace'

const running = () => doc(1, { extraction: summaryOf(record(1, { status: 'processing' })) })
const finished = () => doc(1, { extraction: summaryOf(accepted(1)) })

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

describe('useWorkspace', () => {
  it('refreshes while a run is in progress and stops once nothing is running', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(json([running()])).mockResolvedValue(json([finished()]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useWorkspace())

    await vi.waitFor(() => expect(result.current.workspace.state).toBe('ready'))
    await tick(LIST_POLL_INTERVAL_MS + 50)
    await vi.waitFor(() => {
      const w = result.current.workspace
      expect(w.state === 'ready' && w.documents[0]?.extraction?.status).toBe('completed')
    })

    const calls = fetchMock.mock.calls.length
    await tick(LIST_POLL_INTERVAL_MS * 4)
    expect(fetchMock.mock.calls.length).toBe(calls)
  })

  it('never polls when no run is in progress', async () => {
    const fetchMock = vi.fn(async () => json([finished(), doc(2)]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useWorkspace())
    await vi.waitFor(() => expect(result.current.workspace.state).toBe('ready'))

    await tick(LIST_POLL_INTERVAL_MS * 5)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('polls a bounded number of times', async () => {
    const fetchMock = vi.fn(async () => json([running()]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useWorkspace())
    await vi.waitFor(() => expect(result.current.workspace.state).toBe('ready'))

    for (let i = 0; i < MAX_LIST_POLLS + 5; i++) await tick(LIST_POLL_INTERVAL_MS + 10)

    expect(fetchMock).toHaveBeenCalledTimes(MAX_LIST_POLLS + 1)
  }, 30_000)

  it('keeps the list when a refresh fails, and shows an error only for a first load', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json([running()]))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValue(json([running()]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useWorkspace())
    await vi.waitFor(() => expect(result.current.workspace.state).toBe('ready'))

    await tick(LIST_POLL_INTERVAL_MS + 50) // the failing refresh
    expect(result.current.workspace.state).toBe('ready')
    await tick(LIST_POLL_INTERVAL_MS + 50) // polling carries on afterwards
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(3)

    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    const first = renderHook(() => useWorkspace())
    await vi.waitFor(() => expect(first.result.current.workspace).toMatchObject({ state: 'error' }))
  })

  it('lets only the newest request update the state', async () => {
    const resolvers: ((r: Response) => void)[] = []
    const fetchMock = vi.fn<typeof fetch>(() => new Promise<Response>((resolve) => resolvers.push(resolve)))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useWorkspace())
    await vi.waitFor(() => expect(resolvers).toHaveLength(1))

    act(() => result.current.reload())
    await vi.waitFor(() => expect(resolvers).toHaveLength(2))
    await act(async () => {
      resolvers[1]?.(json([doc(2)])) // the newer request answers first
      resolvers[0]?.(json([doc(1)])) // the older one arrives late and must be ignored
    })

    const w = result.current.workspace
    expect(w.state === 'ready' && w.documents.map((d) => d.id)).toEqual([doc(2).id])
    expect(fetchMock.mock.calls[0]?.[1]?.signal?.aborted).toBe(true)
  })

  it('cancels the request in flight when unmounted', async () => {
    const fetchMock = vi.fn<typeof fetch>(() => new Promise<Response>(() => {}))
    vi.stubGlobal('fetch', fetchMock)
    const { unmount } = renderHook(() => useWorkspace())
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled())

    unmount()
    expect(fetchMock.mock.calls[0]?.[1]?.signal?.aborted).toBe(true)
  })
})
