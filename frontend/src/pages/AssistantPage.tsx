import { EmptyState } from '../components/EmptyState'
import { Page } from '../components/PageLayout'

export function AssistantPage() {
  return (
    <Page
      title="AI Assistant"
      eyebrow="Not available yet"
      lead="Questions answered from verified data, with a quote from the source PDF as evidence."
    >
      <EmptyState
        title="The assistant is not connected"
        description="The backend has no question-answering endpoint yet, so there is nothing to ask. Nothing on this page is simulated."
      />
    </Page>
  )
}
