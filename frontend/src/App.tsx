import { useEffect } from 'react'
import { Navigate, Route, Routes, useParams, useSearchParams } from 'react-router-dom'
import { Layout } from './components/Layout'
import { getToken, onSignedOut } from './lib/api'
import { AdminPage } from './pages/Admin'
import { ClientsPage } from '@/pages/Clients'
import { useAuth } from '@/lib/auth'
import { rememberNext } from '@/lib/next'
import { ClientPortalPage } from './pages/ClientPortal'
import { PortalPage, SharedPage, WelcomePage } from './pages/Portal'
import { OpenPage } from './pages/Open'
import { TrackerSignInPage } from './pages/TrackerSignIn'
import { ConnectPage } from './pages/Connect'
import { AuditPage } from './pages/Audit'
import { IncomeTaxPage, TdsRunPage } from './pages/TdsCheck'
import { AuditRunPage, BooksFilesPage, GstChecksPage, GstReturnsPage, Gstr9cPage, Gstr9Page } from './pages/AuditChecks'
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
import { ProposalClientPage } from './pages/ProposalClient'
import { ProposalEditPage } from './pages/ProposalEdit'
import { FirmDetailsPage, PackagesPage, ServicesPage } from './pages/ProposalSetup'
import { PayAttendancePage } from './pages/payroll/Attendance'
import { PayCompaniesPage } from './pages/payroll/Companies'
import { PayEmployeePage } from './pages/payroll/Employee'
import { PayEmployeesPage } from './pages/payroll/Employees'
import { PayFilesPage } from './pages/payroll/Files'
import { PayLeavePage } from './pages/payroll/Leave'
import { PayRegistersPage } from './pages/payroll/Registers'
import { PayReportsPage } from './pages/payroll/Reports'
import { PayLetterPage } from './pages/payroll/Letter'
import { PayLettersPage } from './pages/payroll/Letters'
import { PayWordingPage } from './pages/payroll/LetterWording'
import { PayMonthPage } from './pages/payroll/Monthly'
import { PayRulesPage } from './pages/payroll/Rules'
import { RocChangePage } from './pages/roc/Change'
import { RocCompaniesPage } from './pages/roc/Companies'
import { RocCompliancesPage } from './pages/roc/Compliances'
import { RocLeavePage } from './pages/roc/Leave'
import { RocCallPage } from './pages/roc/Call'
import { RocPlacementPage } from './pages/roc/Placement'
import { RocMeetingPage } from './pages/roc/Meeting'
import { RocMcaPage } from './pages/roc/FromMca'
import { RocRecordPage } from './pages/roc/Record'
import { RocRegistersPage } from './pages/roc/Registers'
import { RocResolutionPage } from './pages/roc/Resolution'
import { RocResolutionSetPage } from './pages/roc/ResolutionSet'
import { RocNewResolutionPage, RocResolutionsPage } from './pages/roc/Resolutions'
import { RocRulesPage } from './pages/roc/Rules'
import { RocSeatPage } from './pages/roc/Seat'
import { RocTransferPage } from './pages/roc/Transfer'
import { RocYearPage } from './pages/roc/Year'
import { ProposalsPage } from './pages/Proposals'
import { RecoListPage } from './pages/RecoList'
import { ReviewPage } from './pages/Review'
import { SalesListPage } from './pages/SalesList'
import { SalesReviewPage } from './pages/SalesReview'
import { StatementSetPage, StatementsPage } from './pages/Statements'
import { FixedAssetsPage } from './pages/FixedAssets'
import { ComingSoon } from './pages/ComingSoon'
import { DraftPage } from './pages/DraftPage'
import { NoticesPage } from './pages/Drafting'
import { RegistrationCasePage } from './pages/Registration'
import { RegistrationRulesPage } from './pages/RegistrationRules'
import { RegistrationsPage } from './pages/Registrations'
import { SectionHome } from './pages/SectionHome'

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
      <Route path="/work-tracker" element={<TrackerSignInPage />} />
      <Route path="/portal" element={<PortalPage />} />
      <Route path="/welcome" element={<WelcomePage />} />
      <Route path="/shared" element={<SharedPage />} />
      <Route path="/proposal" element={<ProposalClientPage />} />
      <Route element={<Protected><Layout /></Protected>}>
        <Route index element={<Navigate to="/clients" replace />} />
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
        {['/accounting', '/gst', '/income-tax', '/drafting'].map((to) => <Route key={to} path={to} element={<SectionHome to={to} />} />)}
        <Route path="/gst/checks" element={<GstChecksPage />} />
        <Route path="/gst/checks/:id" element={<AuditRunPage />} />
        <Route path="/gst/returns" element={<GstReturnsPage />} />
        <Route path="/gst/returns/:id" element={<GstRecoPage />} />
        <Route path="/gst/registration" element={<RegistrationsPage />} />
        <Route path="/gst/registration/rules" element={<AdminOnly><RegistrationRulesPage /></AdminOnly>} />
        <Route path="/gst/registration/:id" element={<RegistrationCasePage />} />
        <Route path="/gst/books" element={<BooksFilesPage />} />
        <Route path="/gst/gstr9" element={<Gstr9Page />} />
        <Route path="/gst/gstr9c" element={<Gstr9cPage />} />
        <Route path="/income-tax/tds" element={<IncomeTaxPage key="tds" show="tds" />} />
        <Route path="/income-tax/tds/:id" element={<TdsRunPage />} />
        <Route path="/income-tax/setup" element={<IncomeTaxPage key="setup" show="setup" />} />
        <Route path="/income-tax/rates" element={<IncomeTaxPage key="rates" show="rates" />} />
        {/* saved links from when these were under Audit */}
        <Route path="/drafting/notices" element={<NoticesPage />} />
        <Route path="/drafting/notices/:area" element={<NoticesPage />} />
        <Route path="/drafting/notices/draft/:id" element={<DraftPage />} />
        <Route path="/drafting/resolutions" element={<Navigate to="/roc/resolutions" replace />} />
        <Route path="/drafting/letters" element={<ComingSoon title="Letters" phase="Next" text="Authorisation letters and other routine letters, filled from the client's details in your saved format." />} />
        <Route path="/drafting/other" element={<ComingSoon title="Other documents" phase="Next" text="Any other document, written the same way as a notice reply." />} />
        <Route path="/compliance" element={<OldAudit />} />
        <Route path="/audit" element={<OldAudit />} />
        <Route path="/audit/:kind/:id" element={<OldAudit />} />
        <Route path="/statements" element={<StatementsPage />} />
        <Route path="/statements/:id" element={<StatementSetPage />} />
        <Route path="/fixed-assets" element={<FixedAssetsPage />} />
        <Route path="/audit-log" element={<AuditPage />} />
        <Route path="/admin" element={<AdminOnly><AdminPage /></AdminOnly>} />
        <Route path="/connect" element={<AdminOnly><ConnectPage /></AdminOnly>} />
        <Route path="/payroll" element={<Navigate to="/payroll/companies" replace />} />
        <Route path="/payroll/companies" element={<PayCompaniesPage />} />
        <Route path="/payroll/employees" element={<PayEmployeesPage />} />
        <Route path="/payroll/employees/:id" element={<PayEmployeePage />} />
        <Route path="/payroll/leave" element={<PayLeavePage />} />
        <Route path="/payroll/reports" element={<PayReportsPage />} />
        <Route path="/payroll/registers" element={<PayRegistersPage />} />
        <Route path="/payroll/attendance" element={<PayAttendancePage />} />
        <Route path="/payroll/month" element={<PayMonthPage />} />
        <Route path="/payroll/files" element={<PayFilesPage />} />
        <Route path="/payroll/letters" element={<PayLettersPage />} />
        <Route path="/payroll/letters/wording" element={<PayWordingPage />} />
        <Route path="/payroll/letters/:id" element={<PayLetterPage />} />
        <Route path="/payroll/rules" element={<PayRulesPage />} />
        <Route path="/roc" element={<Navigate to="/roc/companies" replace />} />
        <Route path="/roc/companies" element={<RocCompaniesPage />} />
        <Route path="/roc/record" element={<RocRecordPage />} />
        <Route path="/roc/record/mca" element={<RocMcaPage />} />
        <Route path="/roc/record/change" element={<RocChangePage />} />
        <Route path="/roc/registers" element={<RocRegistersPage />} />
        <Route path="/roc/compliances" element={<RocCompliancesPage />} />
        <Route path="/roc/compliances/year" element={<RocYearPage />} />
        <Route path="/roc/compliances/meeting/:id" element={<RocMeetingPage />} />
        <Route path="/roc/compliances/transfer/:id" element={<RocTransferPage />} />
        <Route path="/roc/compliances/appointment/:id" element={<RocSeatPage />} />
        <Route path="/roc/compliances/leaving/:id" element={<RocLeavePage />} />
        <Route path="/roc/compliances/placement/:id" element={<RocPlacementPage />} />
        <Route path="/roc/compliances/forfeiture/:id" element={<RocCallPage />} />
        <Route path="/roc/resolutions" element={<RocResolutionsPage />} />
        <Route path="/roc/resolutions/new" element={<RocNewResolutionPage />} />
        <Route path="/roc/resolutions/meeting/:id" element={<RocResolutionSetPage />} />
        <Route path="/roc/resolutions/:id" element={<RocResolutionPage />} />
        <Route path="/roc/rules" element={<RocRulesPage />} />
        <Route path="/proposals" element={<Navigate to="/proposals/list" replace />} />
        <Route path="/proposals/list" element={<AdminOnly><ProposalsPage /></AdminOnly>} />
        <Route path="/proposals/list/:id" element={<AdminOnly><ProposalEditPage /></AdminOnly>} />
        <Route path="/proposals/services" element={<AdminOnly><ServicesPage /></AdminOnly>} />
        <Route path="/proposals/packages" element={<AdminOnly><PackagesPage /></AdminOnly>} />
        <Route path="/proposals/firms" element={<AdminOnly><FirmDetailsPage /></AdminOnly>} />
        <Route path="/open" element={<OpenPage />} />
        <Route path="/client-portal" element={<ClientPortalPage />} />
        <Route path="/messages" element={<MessagesPage />} />
        <Route path="/clients" element={<ClientsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

function OldAudit() {
  const { kind, id } = useParams()
  const [q] = useSearchParams()
  const page = kind === 'tds' || q.get('area') === 'income_tax' ? '/income-tax/tds' : kind === 'returns' ? '/gst/returns' : '/gst/checks'
  return <Navigate to={id ? `${page}/${id}` : page} replace />
}

// Connect and Admin are for firm admins only (the API refuses staff too).
function AdminOnly({ children }: { children: React.ReactNode }) {
  const { me } = useAuth()
  if (me && me.user.role === 'member') return <div className="p-8 text-sm text-muted-foreground">Only firm admins can open this page.</div>
  return <>{children}</>
}
