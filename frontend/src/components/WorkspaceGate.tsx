import type { ReactNode } from 'react'
import type { DocumentSummary } from '../api/documents'
import type { Workspace } from '../api/useWorkspace'
import { buttonClass, EmptyState } from './EmptyState'

/** Renders the loading and error states of a page that needs the document list. */
export function WorkspaceGate({
  workspace,
  reload,
  children,
}: {
  workspace: Workspace
  reload: () => void
  children: (documents: DocumentSummary[]) => ReactNode
}) {
  if (workspace.state === 'loading') {
    return <EmptyState title="Loading…" description="Fetching the documents." />
  }
  if (workspace.state === 'error') {
    return (
      <EmptyState title="Could not load the data" description={workspace.message}>
        <button type="button" onClick={reload} className={`mt-4 ${buttonClass}`}>
          Retry
        </button>
      </EmptyState>
    )
  }
  return <>{children(workspace.documents)}</>
}
