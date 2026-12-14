import { afterEach, describe, expect, it, vi } from 'vitest'
import { accepted, doc, docId, json, summaryOf } from '../test/fixtures'
import { getCapabilities } from './capabilities'
import { getDocument, listDocuments } from './documents'
import { getExtraction, startExtraction } from './extractions'
import { ApiError } from './http'

afterEach(() => vi.unstubAllGlobals())

describe('getExtraction', () => {
  it('returns the record, or null when no run exists', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(json(accepted(1))).mockResolvedValueOnce(json({ detail: 'none' }, 404))
    vi.stubGlobal('fetch', fetchMock)

    expect((await getExtraction(docId(1)))?.decision).toBe('accepted')
    expect(await getExtraction(docId(1))).toBeNull()
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`/api/documents/${docId(1)}/extraction`)
  })

  it.each([
    ['a body of the wrong shape', () => json([{ status: 'completed' }]), 'unexpected response'],
    ['an unknown run status', () => json({ ...accepted(1), status: 'weird' }), 'unexpected response'],
    ['a backend error', () => json({ detail: 'The database is unavailable.' }, 503), 'database is unavailable'],
  ])('rejects %s', async (_name, response, message) => {
    vi.stubGlobal('fetch', vi.fn(async () => response()))
    await expect(getExtraction(docId(1))).rejects.toThrow(message)
  })
})

describe('startExtraction', () => {
  it('posts without force by default and with force=true on request', async () => {
    const fetchMock = vi.fn(async () => json(accepted(1), 202))
    vi.stubGlobal('fetch', fetchMock)

    await startExtraction(docId(1))
    await startExtraction(docId(1), true)

    expect(fetchMock).toHaveBeenNthCalledWith(1, `/api/documents/${docId(1)}/extract`, { method: 'POST' })
    expect(fetchMock).toHaveBeenNthCalledWith(2, `/api/documents/${docId(1)}/extract?force=true`, { method: 'POST' })
  })

  it.each([409, 429, 503])('exposes the HTTP status %i on the error', async (status) => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ detail: 'nope' }, status)))
    const error = await startExtraction(docId(1)).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status, message: 'nope' })
  })
})

describe('document and capabilities endpoints', () => {
  it('lists documents with their extraction summary and validates its shape', async () => {
    const good = doc(1, { extraction: summaryOf(accepted(1)) })
    vi.stubGlobal('fetch', vi.fn(async () => json([good, doc(2)])))
    expect(await listDocuments()).toHaveLength(2)

    for (const bad of [{ ...doc(1), extraction: undefined }, { ...doc(1), extraction: { status: 'weird' } }]) {
      vi.stubGlobal('fetch', vi.fn(async () => json([bad])))
      await expect(listDocuments()).rejects.toThrow('unexpected response')
    }
  })

  it('gets one document, or null when it does not exist', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(json(doc(1))).mockResolvedValueOnce(json({ detail: 'x' }, 404))
    vi.stubGlobal('fetch', fetchMock)

    expect((await getDocument(docId(1)))?.id).toBe(docId(1))
    expect(await getDocument(docId(1))).toBeNull()
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`/api/documents/${docId(1)}`)
  })

  it('reads the capabilities and rejects a malformed answer', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ extraction: { available: false, reason: 'model_not_configured' } })))
    expect((await getCapabilities()).extraction).toEqual({ available: false, reason: 'model_not_configured' })

    vi.stubGlobal('fetch', vi.fn(async () => json({ extraction: {} })))
    await expect(getCapabilities()).rejects.toThrow('unexpected response')
  })
})
