import type { DocumentSummary } from '../api/documents'
import { decisionOf, runView } from './outcome'

export type Summary = {
  documents: number
  pages: number
  notStarted: number
  processing: number
  failed: number
  verified: number
  needsReview: number
  rejected: number
}

export function summarize(documents: DocumentSummary[]): Summary {
  const summary: Summary = {
    documents: documents.length,
    pages: documents.reduce((n, d) => n + d.page_count, 0),
    notStarted: 0,
    processing: 0,
    failed: 0,
    verified: 0,
    needsReview: 0,
    rejected: 0,
  }
  for (const { extraction } of documents) {
    const run = runView(extraction)
    const decision = decisionOf(extraction)
    if (run === 'none') summary.notStarted += 1
    else if (run === 'processing') summary.processing += 1
    else if (run === 'failed' || run === 'interrupted') summary.failed += 1
    else if (decision === 'accepted') summary.verified += 1
    else if (decision === 'requires_review') summary.needsReview += 1
    else if (decision === 'rejected') summary.rejected += 1
  }
  return summary
}
