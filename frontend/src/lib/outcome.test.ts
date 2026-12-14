import { describe, expect, it } from 'vitest'
import { accepted, doc, failedRun, needsReview, record, rejected, summaryOf } from '../test/fixtures'
import { checkFindings, hasCheckFindings, runFinding } from './findings'
import { decisionOf, humanizeField, runView } from './outcome'
import { summarize } from './stats'

const withRun = (n: number, r: ReturnType<typeof record>) => doc(n, { extraction: summaryOf(r) })

describe('run status and guardrail decision stay separate', () => {
  it.each([
    ['not started', null, 'none', null],
    ['running', record(1, { status: 'processing' }), 'processing', null],
    ['interrupted', record(1, { status: 'processing', stale: true }), 'interrupted', null],
    ['failed', failedRun(1), 'failed', null],
    ['completed and verified', accepted(1), 'completed', 'accepted'],
    ['completed but rejected', rejected(1), 'completed', 'rejected'],
    ['completed, needs review', needsReview(1), 'completed', 'requires_review'],
  ])('%s', (_name, run, view, decision) => {
    const extraction = run ? summaryOf(run) : null
    expect(runView(extraction)).toBe(view)
    expect(decisionOf(extraction)).toBe(decision)
    if (run) expect(runView(run)).toBe(view) // a full record reads the same as its summary
  })
})

it.each([
  ['line_items[1].quantity', 'Line 2 · quantity'],
  ['line_items[0].line_total', 'Line 1 · line total'],
  ['document_number', 'document number'],
  [null, null],
])('humanizes the field %s', (field, label) => {
  expect(humanizeField(field)).toBe(label)
})

describe('findings', () => {
  it('splits guardrail warnings from financial inconsistencies', () => {
    const findings = checkFindings(doc(1), needsReview(1))
    expect(findings.map((f) => f.kind)).toEqual(['guardrail', 'financial'])
    expect(findings[0]).toMatchObject({ severity: 'warning', field: 'document_number' })
    expect(findings[1]).toMatchObject({ severity: 'warning', field: 'total_amount' })
  })

  it('treats a critical failed check as critical, but a financial finding never as critical', () => {
    expect(checkFindings(doc(1), rejected(1))).toMatchObject([{ kind: 'guardrail', severity: 'critical' }])
  })

  it('reports failed and interrupted runs from the summary alone', () => {
    expect(runFinding(withRun(1, failedRun(1)))).toMatchObject({ kind: 'run', severity: 'critical' })
    expect(runFinding(withRun(1, record(1, { status: 'processing', stale: true })))).toMatchObject({
      kind: 'run',
      severity: 'warning',
    })
    expect(runFinding(withRun(1, accepted(1)))).toBeNull()
    expect(runFinding(doc(1))).toBeNull()
  })

  it('uses the failed pre-checks of a skipped run', () => {
    const skipped = record(2, {
      status: 'skipped',
      decision: 'rejected',
      precheck: [
        { check_id: 'pdf.text_layer', category: 'pdf', status: 'failed', severity: 'critical', field: null, code: 'no_text', message: 'No text layer.', latency_ms: 1 },
      ],
    })
    expect(checkFindings(doc(2), skipped)).toMatchObject([{ kind: 'guardrail', message: 'No text layer.' }])
  })

  it('knows from the summary which documents have details worth fetching', () => {
    expect(hasCheckFindings(withRun(1, needsReview(1)))).toBe(true)
    expect(hasCheckFindings(withRun(1, accepted(1)))).toBe(false)
    expect(hasCheckFindings(withRun(1, failedRun(1)))).toBe(false)
    expect(hasCheckFindings(doc(1))).toBe(false)
  })
})

it('summarizes real counts', () => {
  const summary = summarize([
    withRun(1, accepted(1)),
    withRun(2, needsReview(2)),
    withRun(3, rejected(3)),
    withRun(4, failedRun(4)),
    doc(5),
    withRun(6, record(6, { status: 'processing' })),
  ])
  expect(summary).toEqual({
    documents: 6,
    pages: 6,
    verified: 1,
    needsReview: 1,
    rejected: 1,
    failed: 1,
    notStarted: 1,
    processing: 1,
  })
})
