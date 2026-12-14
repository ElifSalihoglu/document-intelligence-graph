import { Route, Routes } from 'react-router-dom'
import { AppLayout } from './components/AppLayout'
import {
  AssistantPage,
  DiscrepanciesPage,
  KnowledgeGraphPage,
  OverviewPage,
} from './pages/pages'
import { DocumentsPage } from './pages/DocumentsPage'

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<OverviewPage />} />
        <Route path="documents" element={<DocumentsPage />} />
        <Route path="graph" element={<KnowledgeGraphPage />} />
        <Route path="discrepancies" element={<DiscrepanciesPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="*" element={<OverviewPage />} />
      </Route>
    </Routes>
  )
}
