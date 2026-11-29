import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { getToken } from './lib/api'
import { AdminPage } from './pages/Admin'
import { AuditPage } from './pages/Audit'
import { BankingListPage } from './pages/BankingList'
import { BankingReviewPage } from './pages/BankingReview'
import { ComingSoon } from './pages/ComingSoon'
import { LoginPage } from './pages/Login'
import { NewBankingPage } from './pages/NewBanking'
import { NewRecoPage } from './pages/NewReco'
import { RecoListPage } from './pages/RecoList'
import { ReviewPage } from './pages/Review'

function Protected({ children }: { children: React.ReactNode }) {
  return getToken() ? <>{children}</> : <Navigate to="/login" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Protected><Layout /></Protected>}>
        <Route index element={<Navigate to="/reco" replace />} />
        <Route path="/reco" element={<RecoListPage />} />
        <Route path="/reco/new" element={<NewRecoPage />} />
        <Route path="/reco/:id" element={<ReviewPage />} />
        <Route path="/banking" element={<BankingListPage />} />
        <Route path="/banking/new" element={<NewBankingPage />} />
        <Route path="/banking/:id" element={<BankingReviewPage />} />
        <Route path="/bills" element={<ComingSoon title="Bills" phase="Phase 2" text="Folder upload, OCR and classification into Zoho bill and expense import sheets." />} />
        <Route path="/compliance" element={<ComingSoon title="Compliance" phase="Phase 4" text="TDS, GST RCM, Rule 37, blocked ITC and cash payment scans." />} />
        <Route path="/statements" element={<ComingSoon title="Financial statements" phase="Phase 5" text="Schedule III statements from the Trial Balance, and the Tally connector." />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/admin" element={<AdminPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
