import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { getToken } from './lib/api'
import { AdminPage } from './pages/Admin'
import { ConnectPage } from './pages/Connect'
import { AuditPage } from './pages/Audit'
import { AuditChecksPage, AuditRunPage } from './pages/AuditChecks'
import { GstRecoPage } from './pages/GstReturns'
import { BankingListPage } from './pages/BankingList'
import { BankingReviewPage } from './pages/BankingReview'
import { BillsListPage } from './pages/BillsList'
import { BillsReviewPage } from './pages/BillsReview'
import { LoginPage } from './pages/Login'
import { NewBankingPage } from './pages/NewBanking'
import { NewBillsPage } from './pages/NewBills'
import { NewRecoPage } from './pages/NewReco'
import { MarketplaceSettingsPage, SettlementReviewPage, SettlementsPage } from './pages/Marketplace'
import { NewSalesPage } from './pages/NewSales'
import { RecoListPage } from './pages/RecoList'
import { ReviewPage } from './pages/Review'
import { SalesListPage } from './pages/SalesList'
import { SalesReviewPage } from './pages/SalesReview'
import { StatementSetPage, StatementsPage } from './pages/Statements'
import { FixedAssetsPage } from './pages/FixedAssets'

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
        <Route path="/bills" element={<BillsListPage />} />
        <Route path="/bills/new" element={<NewBillsPage />} />
        <Route path="/bills/:id" element={<BillsReviewPage />} />
        <Route path="/sales" element={<SalesListPage />} />
        <Route path="/sales/new" element={<NewSalesPage />} />
        <Route path="/sales/settlements" element={<SettlementsPage />} />
        <Route path="/sales/settlements/:id" element={<SettlementReviewPage />} />
        <Route path="/sales/marketplaces" element={<MarketplaceSettingsPage />} />
        <Route path="/sales/:id" element={<SalesReviewPage />} />
        <Route path="/compliance" element={<Navigate to="/audit" replace />} />
        <Route path="/audit" element={<AuditChecksPage />} />
        <Route path="/audit/runs/:id" element={<AuditRunPage />} />
        <Route path="/audit/returns/:id" element={<GstRecoPage />} />
        <Route path="/statements" element={<StatementsPage />} />
        <Route path="/statements/:id" element={<StatementSetPage />} />
        <Route path="/fixed-assets" element={<FixedAssetsPage />} />
        <Route path="/audit-log" element={<AuditPage />} />
        <Route path="/admin" element={<AdminPage />} />
        <Route path="/connect" element={<ConnectPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
