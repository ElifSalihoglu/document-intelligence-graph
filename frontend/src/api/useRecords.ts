import { useEffect, useState } from 'react'
import { getExtraction, type ExtractionRecord } from './extractions'

const CONCURRENCY = 4

type Loaded = { key: string; records: Map<string, ExtractionRecord>; done: boolean; failed: number }

/**
 * The full extraction records of exactly the documents given (a few at a time). Pages use it
 * for the documents whose summary says there is something to look at, never for all of them.
 */
export function useRecords(ids: string[]): { records: Map<string, ExtractionRecord>; loading: boolean; failed: number } {
  const key = ids.join(',')
  const [loaded, setLoaded] = useState<Loaded>({ key: '', records: new Map(), done: false, failed: 0 })

  useEffect(() => {
    if (!key) return
    const controller = new AbortController()
    const { signal } = controller
    const wanted = key.split(',')

    async function load() {
      const records = new Map<string, ExtractionRecord>()
      let failed = 0
      for (let i = 0; i < wanted.length; i += CONCURRENCY) {
        const batch = wanted.slice(i, i + CONCURRENCY)
        const results = await Promise.allSettled(batch.map((id) => getExtraction(id, signal)))
        if (signal.aborted) return
        results.forEach((result, index) => {
          const id = batch[index]
          if (result.status === 'rejected') failed += 1
          else if (result.value && id) records.set(id, result.value)
        })
        setLoaded({ key, records: new Map(records), done: i + CONCURRENCY >= wanted.length, failed })
      }
    }
    void load()
    return () => controller.abort()
  }, [key])

  if (!key) return { records: loaded.records, loading: false, failed: 0 }
  const current = loaded.key === key
  return { records: current ? loaded.records : new Map(), loading: !current || !loaded.done, failed: current ? loaded.failed : 0 }
}
