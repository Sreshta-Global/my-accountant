import { useEffect } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { getToken, onSignedOut } from './lib/api'
import { AdminPage } from './pages/Admin'
import { ClientsPage } from '@/pages/Clients'
import { useAuth } from '@/lib/auth'
import { rememberNext } from '@/lib/next'
import { ClientPortalPage } from './pages/ClientPortal'
import { PortalPage, SharedPage, WelcomePage } from './pages/Portal'
import { OpenPage } from './pages/Open'
import { ConnectPage } from './pages/Connect'
import { AuditPage } from './pages/Audit'
import { TdsRunPage } from './pages/TdsCheck'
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
import { MessagesPage } from './pages/Messages'
import { NewSalesPage } from './pages/NewSales'
import { RecoListPage } from './pages/RecoList'
import { ReviewPage } from './pages/Review'
import { SalesListPage } from './pages/SalesList'
import { SalesReviewPage } from './pages/SalesReview'
import { StatementSetPage, StatementsPage } from './pages/Statements'
import { FixedAssetsPage } from './pages/FixedAssets'

function Protected({ children }: { children: React.ReactNode }) {
  useEffect(() => onSignedOut(() => { window.location.href = '/login' }), [])
  if (getToken()) return <>{children}</>
  rememberNext()
  return <Navigate to="/login" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage key="staff" />} />
      <Route path="/client" element={<LoginPage key="client" client />} />
      <Route path="/portal" element={<PortalPage />} />
      <Route path="/welcome" element={<WelcomePage />} />
      <Route path="/shared" element={<SharedPage />} />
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
        <Route path="/audit/tds/:id" element={<TdsRunPage />} />
        <Route path="/audit/returns/:id" element={<GstRecoPage />} />
        <Route path="/statements" element={<StatementsPage />} />
        <Route path="/statements/:id" element={<StatementSetPage />} />
        <Route path="/fixed-assets" element={<FixedAssetsPage />} />
        <Route path="/audit-log" element={<AuditPage />} />
        <Route path="/admin" element={<AdminOnly><AdminPage /></AdminOnly>} />
        <Route path="/connect" element={<AdminOnly><ConnectPage /></AdminOnly>} />
        <Route path="/open" element={<OpenPage />} />
        <Route path="/client-portal" element={<ClientPortalPage />} />
        <Route path="/messages" element={<MessagesPage />} />
        <Route path="/clients" element={<ClientsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

// Connect and Admin are for firm admins only (the API refuses staff too).
function AdminOnly({ children }: { children: React.ReactNode }) {
  const { me } = useAuth()
  if (me && me.user.role === 'member') return <div className="p-8 text-sm text-muted-foreground">Only firm admins can open this page.</div>
  return <>{children}</>
}
