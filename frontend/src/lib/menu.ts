import { BadgePercent, BarChart3, BookOpen, Boxes, Calculator, ClipboardCheck, FileCheck2, FileText, FolderOpen, Landmark, ListChecks, Receipt, Scale, ShieldCheck, ShoppingCart, SlidersHorizontal, Table2, type LucideIcon } from 'lucide-react'

export type Item = { to: string; label: string; icon: LucideIcon; about: string }
/** under: the heading its pages stand below, where a section has more than one kind. */
export type Section = { to: string; label: string; icon: LucideIcon; about: string; groups: { under?: string; items: Item[] }[] }

/** The parts of the main menu that open a menu of their own. */
export const SECTIONS: Section[] = [
  {
    to: '/accounting', label: 'Accounting', icon: Calculator, about: 'Keep the books up to date and prepare the final accounts.', groups: [{ items: [
      { to: '/reco', label: 'Reconciliation', icon: ClipboardCheck, about: 'Match sales with the money received.' },
      { to: '/banking', label: 'Banking', icon: Landmark, about: 'Match bank entries and give each its ledger.' },
      { to: '/bills', label: 'Bills', icon: Receipt, about: 'Read purchase bills and post them to the books.' },
      { to: '/sales', label: 'Sales', icon: ShoppingCart, about: 'Bring in sales invoices and marketplace payouts.' },
      { to: '/statements', label: 'Financial statements', icon: BarChart3, about: 'Balance sheet, profit and loss, and notes.' },
      { to: '/fixed-assets', label: 'Fixed assets', icon: Boxes, about: 'The asset register and depreciation.' },
    ] }],
  },
  {
    to: '/gst', label: 'GST', icon: BadgePercent, about: 'Check GST in the books and prepare the annual returns.', groups: [
      { items: [{ to: '/gst/checks', label: 'GST checks', icon: ShieldCheck, about: 'Rule 37, blocked credit, RCM, LUT and other exceptions in the books.' }] },
      { under: 'Annual returns', items: [
        { to: '/gst/returns', label: 'Returns vs books', icon: Scale, about: 'Upload GSTR-1, 3B and 2B, compare them with the books, and review the ITC.' },
        { to: '/gst/books', label: 'Books files', icon: FolderOpen, about: 'Upload the books, or read them from Tally, when they are not taken from Zoho.' },
        { to: '/gst/gstr9', label: 'GSTR-9', icon: FileText, about: 'The annual return, from the approved comparison.' },
        { to: '/gst/gstr9c', label: 'GSTR-9C', icon: FileCheck2, about: 'The reconciliation statement with the audited accounts.' },
      ] },
    ],
  },
  {
    to: '/income-tax', label: 'Income Tax', icon: BookOpen, about: 'Check that TDS is deducted in the books as the Act asks.', groups: [{ under: 'TDS', items: [
      { to: '/income-tax/tds', label: 'TDS check', icon: ListChecks, about: 'TDS not deducted, short, or under the wrong section.' },
      { to: '/income-tax/setup', label: 'TDS setup', icon: SlidersHorizontal, about: 'Which ledger falls under which section, and party exceptions.' },
      { to: '/income-tax/rates', label: 'Limits and rates', icon: Table2, about: 'The limits and rates of each section.' },
    ] }],
  },
]

const under = (path: string, to: string) => path === to || path.startsWith(to + '/')
export const sectionOf = (path: string) => SECTIONS.find((s) => under(path, s.to) || s.groups.some((g) => g.items.some((i) => under(path, i.to))))
