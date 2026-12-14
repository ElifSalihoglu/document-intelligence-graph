import { Route, Routes } from 'react-router-dom'
import { AppLayout } from './components/AppLayout'
import { AssistantPage } from './pages/AssistantPage'
import { DocumentDetailPage } from './pages/DocumentDetailPage'
import { DocumentsPage } from './pages/DocumentsPage'
import { EvaluationPage } from './pages/EvaluationPage'
import { ExplorePage } from './pages/ExplorePage'
import { FindingsPage } from './pages/FindingsPage'
import { GuardrailsPage } from './pages/GuardrailsPage'
import { HomePage } from './pages/HomePage'

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<HomePage />} />
        <Route path="documents" element={<DocumentsPage />} />
        <Route path="documents/:id" element={<DocumentDetailPage />} />
        <Route path="findings" element={<FindingsPage />} />
        <Route path="explore" element={<ExplorePage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="developer/guardrails" element={<GuardrailsPage />} />
        <Route path="developer/evaluation" element={<EvaluationPage />} />
        <Route path="*" element={<HomePage />} />
      </Route>
    </Routes>
  )
}
