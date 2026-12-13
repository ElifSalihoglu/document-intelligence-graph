import { EmptyState } from '../components/EmptyState'
import { Page } from '../components/PageLayout'

export function OverviewPage() {
  return (
    <Page title="Overview">
      <EmptyState
        title="No data yet"
        description="Upload purchase orders, delivery notes and invoices to see a summary here."
      />
    </Page>
  )
}

export function DocumentsPage() {
  return (
    <Page title="Documents">
      <EmptyState
        title="No documents"
        description="Uploaded purchase orders, delivery notes and invoices will be listed here."
      />
    </Page>
  )
}

export function KnowledgeGraphPage() {
  return (
    <Page title="Knowledge Graph">
      <EmptyState
        title="Graph is empty"
        description="Entities and relations extracted from documents will appear here."
      />
    </Page>
  )
}

export function DiscrepanciesPage() {
  return (
    <Page title="Discrepancies">
      <EmptyState
        title="No discrepancies found"
        description="Mismatches between related documents will be reported here."
      />
    </Page>
  )
}

export function AssistantPage() {
  return (
    <Page title="AI Assistant">
      <EmptyState
        title="Nothing to ask yet"
        description="Once documents are processed, you can ask questions answered with source evidence."
      />
    </Page>
  )
}
