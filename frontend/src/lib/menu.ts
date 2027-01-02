import { BadgePercent, BarChart3, BookOpen, Boxes, BriefcaseBusiness, CalendarCheck, CalendarDays, ClipboardList, FileText, FolderOutput, Handshake, Package, Calculator, ClipboardCheck, Files, Gavel, IdCard, Landmark, ListChecks, Mail, MailWarning, PenLine, Receipt, Scale, ShoppingCart, Stamp, Building2, BookOpenCheck, Users, Wallet, type LucideIcon } from 'lucide-react'

export type Tab = { to: string; label: string }
/** tabs: the parts of a page, shown on top of it. */
export type Item = { to: string; label: string; icon: LucideIcon; about: string; tabs?: Tab[] }
export type Section = { to: string; label: string; icon: LucideIcon; about: string; items: Item[]; /** for firm admins only */ admin?: boolean; /** for those who have this permission of a client */ perm?: string }

const GST_TABS: Tab[] = [
  { to: '/gst/checks', label: 'Checks' }, { to: '/gst/returns', label: 'Returns vs books' }, { to: '/gst/books', label: 'Books files' },
  { to: '/gst/gstr9', label: 'GSTR-9' }, { to: '/gst/gstr9c', label: 'GSTR-9C' },
]

const NOTICE_TABS: Tab[] = [
  { to: '/drafting/notices', label: 'All' }, { to: '/drafting/notices/gst', label: 'GST' }, { to: '/drafting/notices/income-tax', label: 'Income Tax' }, { to: '/drafting/notices/roc', label: 'ROC' },
]

const PAYROLL_TABS: Tab[] = [
  { to: '/payroll/reports', label: 'All reports' }, { to: '/payroll/registers', label: 'Registers and forms' }, { to: '/payroll/files', label: 'Files and entries' }, { to: '/payroll/letters', label: 'Letters' },
]

/** The parts of the main menu that open a menu of their own. */
export const SECTIONS: Section[] = [
  {
    to: '/accounting', label: 'Accounting', icon: Calculator, about: 'Keep the books up to date and prepare the final accounts.', items: [
      { to: '/reco', label: 'Reconciliation', icon: ClipboardCheck, about: 'Match sales with the money received.' },
      { to: '/banking', label: 'Banking', icon: Landmark, about: 'Match bank entries and give each its ledger.' },
      { to: '/bills', label: 'Bills', icon: Receipt, about: 'Read purchase bills and post them to the books.' },
      { to: '/sales', label: 'Sales', icon: ShoppingCart, about: 'Bring in sales invoices and marketplace payouts.', tabs: [{ to: '/sales', label: 'Sales invoices' }, { to: '/sales/settlements', label: 'Marketplace settlements' }, { to: '/sales/marketplaces', label: 'Marketplace settings' }] },
      { to: '/statements', label: 'Financial statements', icon: BarChart3, about: 'Balance sheet, profit and loss, and notes.' },
      { to: '/fixed-assets', label: 'Fixed assets', icon: Boxes, about: 'The asset register and depreciation.' },
    ],
  },
  {
    to: '/gst', label: 'GST', icon: BadgePercent, about: 'Check GST in the books and prepare the annual returns.', items: [
      { to: '/gst/checks', label: 'Annual returns', icon: Scale, about: 'GST checks, returns vs books, ITC review, books files, GSTR-9 and GSTR-9C.', tabs: GST_TABS },
      { to: '/gst/registration', label: 'Registration', icon: IdCard, about: 'GST registrations: documents, letters to sign, OTP and applying.' },
    ],
  },
  {
    to: '/income-tax', label: 'Income Tax', icon: BookOpen, about: 'Check that TDS is deducted in the books as the Act asks.', items: [
      { to: '/income-tax/tds', label: 'TDS', icon: ListChecks, about: 'TDS not deducted, short, or under the wrong section.', tabs: [{ to: '/income-tax/tds', label: 'TDS check' }, { to: '/income-tax/setup', label: 'Setup' }, { to: '/income-tax/rates', label: 'Limits and rates' }] },
    ],
  },
  {
    to: '/payroll', label: 'Payroll', icon: Wallet, perm: 'payroll:view', about: 'Salaries, payslips, PF, ESI and professional tax of all clients.', items: [
      { to: '/payroll/companies', label: 'All companies', icon: CalendarCheck, about: 'Where the salary of each client stands this month.' },
      { to: '/payroll/employees', label: 'Employees', icon: Users, about: 'Their details, salary, and how PF, ESI and tax apply.' },
      { to: '/payroll/leave', label: 'Leave', icon: CalendarDays, about: 'Types of leave, balances, leave taken and loss of pay.' },
      { to: '/payroll/attendance', label: 'Attendance', icon: ClipboardList, about: 'Unpaid days, overtime, bonus, loan recovery and TDS.' },
      { to: '/payroll/month', label: 'Monthly pay', icon: Calculator, about: 'Check the salaries, then approve and lock the month.' },
      { to: '/payroll/reports', label: 'Reports', icon: FolderOutput, about: 'Salary register, payslips, statutory registers and forms, bank, PF and ESI files, and letters.', tabs: PAYROLL_TABS },
      { to: '/payroll/rules', label: 'Rules by state', icon: Scale, about: 'Professional tax, labour welfare fund and minimum wages.' },
    ],
  },
  {
    to: '/roc', label: 'ROC', icon: Stamp, about: 'The record of each company and LLP, its statutory registers, and what is due at the Registrar.', items: [
      { to: '/roc/companies', label: 'All companies', icon: ListChecks, about: 'Every company, OPC and LLP, and what is due next.' },
      { to: '/roc/record', label: 'Company record', icon: Building2, about: 'Directors, shareholders or partners, capital and charges, and every change to them.' },
      { to: '/roc/registers', label: 'Statutory registers', icon: BookOpenCheck, about: 'Registers, share certificates and lists, filled from the company record.' },
      { to: '/roc/resolutions', label: 'Resolutions', icon: Gavel, about: 'Resolutions of the Board, the members, preference shareholders and creditors, from standard words.' },
      { to: '/roc/compliances', label: 'Compliances', icon: CalendarCheck, about: 'Annual filing with its meetings and Board\'s Report, share transfers, and Directors who are appointed or leave.' },
      { to: '/roc/rules', label: 'Forms and rules', icon: Scale, about: 'The last date of each form, and the words of the standard resolutions.' },
    ],
  },
  {
    to: '/drafting', label: 'Drafting', icon: PenLine, about: 'Write replies, resolutions and letters, with your own AI login where you want it.', items: [
      { to: '/drafting/notices', label: 'Notice replies', icon: MailWarning, about: 'Replies to GST, Income Tax and ROC notices from Work Tracker.', tabs: NOTICE_TABS },
      { to: '/drafting/resolutions', label: 'Resolutions', icon: Gavel, about: 'Board, members and other resolutions. They are under ROC.' },
      { to: '/drafting/letters', label: 'Letters', icon: Mail, about: 'Authorisation letters and other letters. Being built next.' },
      { to: '/drafting/other', label: 'Other documents', icon: Files, about: 'Anything else you need written. Being built next.' },
    ],
  },
  {
    to: '/proposals', label: 'Proposals', icon: Handshake, admin: true, about: 'Send proposals, and make the work in Work Tracker when the client accepts.', items: [
      { to: '/proposals/list', label: 'All proposals', icon: FileText, about: 'Prepare, send and follow proposals.' },
      { to: '/proposals/services', label: 'Services and fees', icon: BriefcaseBusiness, about: 'The usual scope, fee and documents of each service.' },
      { to: '/proposals/packages', label: 'Packages', icon: Package, about: 'Basic, Standard and Premium, and what is in each.' },
      { to: '/proposals/firms', label: 'Firm details', icon: Landmark, about: 'Letterhead, bank account, UPI and pictures of each firm.' },
    ],
  },
]

const under = (path: string, to: string) => path === to || path.startsWith(to + '/')
export const sectionOf = (path: string) => SECTIONS.find((s) => under(path, s.to) || s.items.some((i) => under(path, i.to)))
/** The page of a section one is on. */
export const itemOf = (path: string) => {
  const items = sectionOf(path)?.items ?? []
  return items.find((i) => under(path, i.to)) ?? items.find((i) => i.tabs?.some((t) => under(path, t.to)))
}
