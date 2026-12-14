import type { Amount, Evidence, ExtractedDocument, ExtractionRecord } from '../../api/extractions'

const TYPE_LABELS: Record<ExtractedDocument['document_type'], string> = {
  purchase_order: 'Purchase order',
  delivery_note: 'Delivery note',
  invoice: 'Invoice',
}

const show = (value: Amount | undefined) =>
  value === null || value === undefined || value === '' ? (
    <span className="text-muted">Not stated</span>
  ) : (
    String(value)
  )

function EvidenceList({ items, onPage }: { items: Evidence[]; onPage: (page: number) => void }) {
  return (
    <ul className="space-y-1.5">
      {items.map((item, index) => (
        <li key={index} className="flex gap-2 text-xs">
          <button
            type="button"
            onClick={() => onPage(item.page_number)}
            aria-label={`Show page ${item.page_number} in the PDF`}
            className="shrink-0 rounded-sm border border-cobalt/40 px-1.5 py-0.5 font-medium text-cobalt hover:bg-cobalt-tint"
          >
            p. {item.page_number}
          </button>
          <q className="text-muted">{item.source_text}</q>
        </li>
      ))}
    </ul>
  )
}

/** The values read from the PDF. Only a verified document is trustworthy; a candidate is not. */
export function ExtractedData({ record, onPage }: { record: ExtractionRecord; onPage: (page: number) => void }) {
  const decision = record.decision
  const document = record.guardrails?.verified_document ?? record.guardrails?.review_candidate ?? null
  if (!decision) return null

  const heading =
    decision === 'accepted' ? 'Verified data' : decision === 'requires_review' ? 'Unverified candidate data' : 'Extracted data'

  let body
  if (!document) {
    body = (
      <p className="text-sm text-muted">
        {decision === 'rejected'
          ? 'Nothing is shown because rejected extractions are discarded.'
          : 'No data is available for this document.'}
      </p>
    )
  } else {
    const fields: [string, Amount | undefined][] = [
      ['Type', TYPE_LABELS[document.document_type]],
      ['Number', document.document_number],
      ['Date', document.date],
      ['Supplier', document.supplier],
      ['Currency', document.currency],
      ['Total', document.total_amount],
      ['Tax', document.tax_amount],
      ['Discount', document.discount_amount],
      ['Purchase order', document.purchase_order_reference],
    ]
    body = (
      <>
        {decision === 'requires_review' && (
          <p className="mb-3 border-l-2 border-mustard bg-mustard-tint px-3 py-2 text-sm text-mustard-deep">
            These values are the model’s reading and are not verified. Check each one against the PDF.
          </p>
        )}
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
          {fields.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-muted">{label}</dt>
              <dd className="font-medium break-words">{show(value)}</dd>
            </div>
          ))}
        </dl>

        <h3 className="mt-5 text-sm font-semibold">Lines ({document.line_items.length})</h3>
        <div className="mt-2 overflow-x-auto border-y border-ink/60">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-rule text-muted">
              <tr>
                {['#', 'SKU', 'Description', 'Qty', 'Unit price', 'Total'].map((h) => (
                  <th key={h} scope="col" className="py-1.5 pr-3 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {document.line_items.map((line, index) => (
                <tr key={index} className="border-b border-rule align-top last:border-0">
                  <td className="py-1.5 pr-3 text-muted">{index + 1}</td>
                  <td className="py-1.5 pr-3">{show(line.sku)}</td>
                  <td className="py-1.5 pr-3">{show(line.description)}</td>
                  <td className="py-1.5 pr-3">{show(line.quantity)}</td>
                  <td className="py-1.5 pr-3">{show(line.unit_price)}</td>
                  <td className="py-1.5 pr-3">{show(line.line_total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {document.evidence.length + document.line_items.reduce((n, l) => n + l.evidence.length, 0) > 0 && (
          <details className="mt-4">
            <summary className="text-sm font-semibold">Evidence quoted from the PDF</summary>
            <div className="mt-2 space-y-3">
              {document.evidence.length > 0 && (
                <div>
                  <p className="mb-1 text-xs font-medium text-muted">Document</p>
                  <EvidenceList items={document.evidence} onPage={onPage} />
                </div>
              )}
              {document.line_items.map(
                (line, index) =>
                  line.evidence.length > 0 && (
                    <div key={index}>
                      <p className="mb-1 text-xs font-medium text-muted">Line {index + 1}</p>
                      <EvidenceList items={line.evidence} onPage={onPage} />
                    </div>
                  ),
              )}
            </div>
          </details>
        )}
      </>
    )
  }

  return (
    <section aria-labelledby="data-heading" className="border-b border-rule py-6">
      <h2 id="data-heading" className="font-serif text-lg">
        {heading}
      </h2>
      <div className="mt-2">{body}</div>
    </section>
  )
}
