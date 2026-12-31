export type Org = { id: number; name: string; external_org_id: string | null; provider: string; books: 'zoho' | 'tally' | null }
export type ClientT = { id: number; name: string; pan: string | null; orgs: Org[]; permissions: string[] }
export type Me = {
  user: { id: number; email: string; name: string; role: string; mfa_enabled: boolean }
  firm: { name: string; logo_url: string | null; primary_color: string | null; slug: string | null; tracker_url: string | null; sister: { name: string; logo_url: string | null } | null; sister_name: string | null; sister_logo_url: string | null }
  clients: ClientT[]
}
export type Rec = {
  id: number
  side: 'L' | 'R'
  row_no: number
  date: string | null
  amount: string
  reference: string | null
  counterparty: string | null
  mode: string | null
  description: string | null
  excluded_reason: string | null
  target_reference: string | null
  target_customer: string | null
  target_balance: string | null
  target_note: string | null
  statement_id?: number | null
  invoice_key?: string | null
  invoice_total?: string | null
  sheet?: string | null
  payment_ref: string | null
}
export type MatchT = {
  id: number
  kind: string
  pass: string
  score: number
  confidence: 'high' | 'medium' | 'low'
  reason: string
  difference: string
  status: 'proposed' | 'accepted' | 'rejected'
  note: string | null
  exported: boolean
  posted: boolean
  deposit_to: string | null
  left: Rec[]
  right: Rec[]
}
export type SessionT = {
  id: number
  name: string
  client_id: number
  org_id: number
  org_name: string | null
  status: string
  stats: any
  deposit_to: string | null
  deposit_account_id: number | null
  input_type: 'A' | 'B'
  left_modes: string[] | null
  recordable_modes: string[]
  statements: StatementT[]
  files_lock: FilesLockT
  files: { left: string | null; right: string | null; zoho: string | null }
  labels: { left: string; right: string }
  locked_by: number | null
  created_at: string
  job: { id: number; status: string; progress: number; message: string | null } | null
}
export type Review = {
  session: SessionT
  matches: MatchT[]
  rejected: MatchT[]
  unmatched_left: Rec[]
  unmatched_right: Rec[]
  excluded_left: Rec[]
  recorded: MatchT[]
  to_record: Rec[]
  invoices: InvoiceT[]
}
export type FilesLockT = { locked: boolean; posted: boolean; exports: number; reason: string | null; locked_at: string | null; locked_by: string | null }
export type StatementT = { id: number; upload_id: number; file: string | null; profile_id: number; modes: string[] | null; deposit_account_id: number | null; deposit_to: string | null }
export type InvoiceModeT = { id: number; mode: string | null; amount: string; date: string | null; status: string; match_id: number | null; note: string | null }
export type InvoiceT = { key: string; reference: string | null; target_reference: string | null; customer: string | null; date: string | null; sheet: string | null; total: string | null; legs_total: string; modes: InvoiceModeT[]; done: boolean }
export type DetectT = { upload_id: number; filename: string; role: 'billing' | 'statement' | 'zoho' | null; modes: string[]; deposit_account_id: number | null; fits: { profile_id: number; name: string; kind: string; rows: number; total: string }[] }
export type DepositAccountT = { id: number; org_id: number; name: string; default_profile_id: number | null; is_active: boolean; account_type: string | null; external_account_id: string | null; invoice_ref_regex?: string | null }
export type CoaAccountT = { name: string; account_type: string; code: string | null; external_account_id: string | null; active_in_zoho: boolean; parent: string | null; currency: string | null; suggested: boolean; already_listed: boolean }
export type CoaPreviewT = { upload_id: number; filename: string; accounts: CoaAccountT[] }
export type ProfileT = { id: number; key: string; name: string; kind: string; config: any; builtin: boolean; client_id: number | null }
export type RuleSetT = { id: number; key: string; name: string; config: any; builtin: boolean; client_id: number | null }
export type LedgerT = { id: number; name: string; account_type: string | null; is_active: boolean }
export type BankSessionT = {
  id: number; name: string; client_id: number; org_id: number; org_name: string | null; bank_account: string; bank_account_id: number | null
  status: string; stats: any; files: { statement: string | null; invoices: string | null; bills: string | null }
  locked_by: number | null; created_at: string; source: 'file' | 'zoho'; job: { id: number; status: string; progress: number; message: string | null } | null
}
export type SuggestionT = { category: string; account_id: number | null; contact: string | null; score: number; confidence: 'high' | 'medium' | 'low'; source: string; reason: string; rule_id: number | null
  salary?: boolean; flags?: string[]; usual?: string | null }
export type BankLineT = {
  id: number; row_no: number; date: string | null; amount: string; direction: 'CR' | 'DR'; narration: string | null; reference: string | null
  channel: string | null; party: string | null; party_ref: string | null; category: string | null; account_id: number | null
  contact: string | null; notes: string | null; suggestion: SuggestionT | null; status: 'open' | 'approved' | 'skipped' | 'exported' | 'posted'; exported: boolean
  bank_account_id?: number | null
}
export type BankItemT = { id: number; kind: 'INV' | 'BILL'; date: string | null; number: string | null; party: string | null; amount: string; total: string | null }
export type BankMatchT = {
  id: number; kind: 'INV' | 'BILL'; pass: string; score: number; confidence: 'high' | 'medium' | 'low'; reason: string; difference: string
  status: 'proposed' | 'accepted' | 'posted'; note: string | null; exported: boolean; lines: BankLineT[]; items: BankItemT[]
}
export type CategoryT = { key: string; dir: 'CR' | 'DR' | 'ANY'; label: string; sheet: string }
export type BankHistoryT = { read_at: string | null; from: string | null; partial: boolean | null; note: string | null; months: number }
export type BankReviewT = {
  session: BankSessionT; matches: BankMatchT[]; lines: BankLineT[]; open_items: BankItemT[]; accounts: LedgerT[]; categories: CategoryT[]
  banks?: Record<string, string>; history?: BankHistoryT; salary_account_ids?: number[]
}

// ---- Bills ----
export type VendorT = { id: number; name: string; company_name: string | null; gstin: string | null; is_active: boolean }
export type BillBatchT = {
  id: number; name: string; client_id: number; org_id: number; org_name: string | null; provider?: string | null; status: 'running' | 'ready' | 'failed'; source: 'files' | 'gstr2b'
  stats: Record<string, any>; created_at: string; job: { id: number; status: string; progress: number; message: string | null } | null
}
export type BillLineT = {
  taxable: string; rate: string | null
  description?: string | null; hsn?: string | null; qty?: string | null; unit_rate?: string | null; account_id?: number | null
  discount?: string | null; itc?: 'eligible' | 'ineligible_section17' | 'ineligible_others' | null
}
export type TdsTaxT = { id: number; name: string; rate: string; section: string | null; is_active: boolean }
export type CompanyCheckT = {
  buyer_gstin: string | null; own_gstin: string | null; client_id: number | null; client_name: string | null; by_name?: boolean; own_invoice?: boolean
  move_to: { org_id: number; name: string; client_name: string | null; match: boolean }[]
}
export type BillSuggestT = { id: number; score: number; reason: string } | null
export type BillT = {
  id: number; filename: string | null; read_method: string | null; read_quality: 'good' | 'partial' | 'unread' | null
  warnings: string[]; extracted: Record<string, any>; supplier_name: string | null; vendor_gstin: string | null
  vendor_id: number | null; account_id: number | null; paid_through_id: number | null
  bill_no: string | null; bill_date: string | null; due_date: string | null; inter_state: boolean
  lines: BillLineT[]; cess: string; adjustment: string; total: string | null; computed: { taxable: string; tax: string }
  notes: string | null; duplicate_of: number | null; duplicate_ok: boolean
  suggestion: { vendor?: BillSuggestT; account?: BillSuggestT; lines?: BillSuggestT[]; tds?: (BillSuggestT & { auto?: boolean }) | null }
  tds_tax_id: number | null; tds: { id: number; name: string; rate: string; amount: string; payable: string } | null
  reference_no: string | null; discount: string; discount_percent: string | null; discount_before_tax: boolean; location_id: string | null
  amounts: { sub_total: string; line_discount: string; discount: string; taxable: string; tax: string; total: string }
  company_check: CompanyCheckT | null; gst_cost?: boolean
  status: 'draft' | 'approved' | 'skipped' | 'exported' | 'posted'; source: 'upload' | 'gstr2b'; reverse_charge: boolean; target: 'bill' | 'expense'; problems: string[]; exported: boolean; files_exported: boolean
}
export type BillReviewT = {
  batch: BillBatchT; bills: BillT[]; vendors: VendorT[]; accounts: LedgerT[]; tds_taxes: TdsTaxT[]
  paid_through: { id: number; name: string; account_type: string | null; is_active: boolean }[]; rates: string[]
  locations: { id: string; name: string; gstin: string | null }[]
}

export type ZohoConnT = {
  status: 'not_linked' | 'connected' | 'signin_needed'; zoho_org_id?: string; zoho_org_name?: string | null; last_sync?: any; last_error?: string | null; login_label?: string | null
}
export type ZohoAppOrgT = { org_id: number; org_name: string; client_id: number; client_name: string | null; zoho_org_id?: string | null; zoho_calls?: ZohoCallsT }
export type ZohoCallsT = { limit: number | null; used_today: number; reserve: number; run_budget: number; default_run: number }
export type ZohoOrgT = {
  organization_id: string; name: string; gst_no: string | null; is_default: boolean; missing?: boolean; login_id: number | null
  linked: (ZohoAppOrgT & { last_sync: any }) | null; suggested_org_id?: number | null
}
export type ZohoLoginT = {
  id: number; label: string; data_center: string | null; status: string; connected_at: string; last_error: string | null
  organizations_at: string | null; organizations: number; missing_scopes: string[]
}
export type ZohoOverviewT = {
  login: ZohoLoginT | null; logins: ZohoLoginT[]; data_centers: { code: string; name: string }[]
  organizations: ZohoOrgT[]; app_orgs: ZohoAppOrgT[]
  app_clients_without_org?: { client_id: number; client_name: string }[]
}
export type ZohoAppT = { data_center: string; client_id: string; has_secret: boolean; redirect_uri: string; data_centers: string[]; homepage: string }
export type ZohoBankT = { zoho_account_id: string; name: string; account_type: string; uncategorized: number | null; balance: number | null; bank_account_id: number | null }
export type ZohoItemT = { ref: string; entity_type: string; entity_id: number; last_error: string | null; action: string; label: string; amount: string; problem: string | null; posted: { status: string; zoho_id: string | null; at: string } | null; attach: boolean }
export type ZohoPreviewT = { items: ZohoItemT[]; ready: number; posted: number; error?: string; source?: string }
export type ZohoResultT = ZohoItemT & { result: 'posted' | 'failed' | 'unknown' | 'skipped'; message: string | null; zoho_id?: string | null; attachment?: string }

// ---- Sales ----
export type CustomerT = { id: number; name: string; company_name: string | null; gstin: string | null; gst_treatment: string | null; is_active: boolean }
export type SalesBatchT = {
  id: number; name: string; client_id: number; org_id: number; org_name: string | null; provider?: string | null; status: 'running' | 'ready' | 'failed'; source: 'files' | 'gstr1' | 'eco' | 'proposal'
  locked?: { by: string; at: string } | null
  stats: Record<string, any>; created_at: string; job: { id: number; status: string; progress: number; message: string | null } | null
}
export type SalesInvoiceT = {
  id: number; filename: string | null; read_method: string | null; read_quality: 'good' | 'partial' | 'unread' | null; kind: string | null
  warnings: string[]; extracted: Record<string, any>; customer_name: string | null; customer_gstin: string | null
  customer_id: number | null; account_id: number | null; invoice_no: string | null; invoice_date: string | null; due_date: string | null
  place_of_supply: string | null; inter_state: boolean
  lines: BillLineT[]; cess: string; adjustment: string; total: string | null; computed: { taxable: string; tax: string }
  notes: string | null; suggestion: { customer?: BillSuggestT; account?: BillSuggestT }; duplicate_of: number | null; duplicate_ok: boolean
  status: 'draft' | 'approved' | 'skipped' | 'posted'; source: 'upload' | 'gstr1' | 'eco' | 'proposal'; has_file: boolean; problems: string[]
  doc_type?: 'invoice' | 'credit_note' | 'debit_note'; ref_invoice_no?: string | null; order_id?: string | null; marketplace?: string | null
}
export type SalesReviewT = {
  batch: SalesBatchT; invoices: SalesInvoiceT[]; customers: CustomerT[]; accounts: (LedgerT & { income: boolean })[]
  states: { code: string; name: string }[]; rates: string[]
}
