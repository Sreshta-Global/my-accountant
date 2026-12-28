import { Plus, Trash2 } from 'lucide-react'
import { createContext, useContext, useId, type ReactNode } from 'react'
import type { Address, Choices, Details, Person } from '@/lib/registration'
import { cn } from '@/lib/utils'

/** The questions of a GST registration. Staff and the client answer the same ones; the client's page is larger and in its own colours. */
type Look = { client: boolean; off: boolean }
const LookCtx = createContext<Look>({ client: false, off: false })
const box = (l: Look, area = false) => (l.client
  ? cn('w-full rounded-xl border border-[#cfc6e2] bg-white px-4 text-base focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-[#a57efd] disabled:bg-tint', area ? 'py-3' : 'h-12')
  : cn('w-full rounded-md border border-border bg-card px-3 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 disabled:bg-muted', area ? 'py-2' : 'h-9'))

function Field({ label, hint, wide, children }: { label: string; hint?: string; wide?: boolean; children: (id: string) => ReactNode }) {
  const id = useId()
  const l = useContext(LookCtx)
  return (
    <div className={cn('min-w-0', wide && 'sm:col-span-2')}>
      <label htmlFor={id} className={cn('mb-1 block', l.client ? 'mb-1.5 font-semibold' : 'text-xs font-medium text-muted-foreground')}>{label}</label>
      {children(id)}
      {hint && <p className={cn('mt-1', l.client ? 'text-[13.5px] text-dim' : 'text-xs text-muted-foreground')}>{hint}</p>}
    </div>
  )
}
function Text({ label, hint, wide, value, onChange, type = 'text', max = 300, caps, placeholder, mode }: { label: string; hint?: string; wide?: boolean; value: string | null; onChange: (v: string) => void; type?: string; max?: number; caps?: boolean; placeholder?: string; mode?: 'numeric' | 'tel' | 'email' }) {
  const l = useContext(LookCtx)
  return <Field label={label} hint={hint} wide={wide}>{(id) => <input id={id} type={type} inputMode={mode} maxLength={type === 'text' ? max : undefined} disabled={l.off} placeholder={placeholder} value={value ?? ''} onChange={(e) => onChange(caps ? e.target.value.toUpperCase() : e.target.value)} className={cn(box(l), caps && 'uppercase')} />}</Field>
}
function Area({ label, hint, value, onChange }: { label: string; hint?: string; value: string; onChange: (v: string) => void }) {
  const l = useContext(LookCtx)
  return <Field label={label} hint={hint} wide>{(id) => <textarea id={id} rows={2} maxLength={600} disabled={l.off} value={value} onChange={(e) => onChange(e.target.value)} className={box(l, true)} />}</Field>
}
function Pick({ label, hint, wide, value, onChange, options, none = 'Choose' }: { label: string; hint?: string; wide?: boolean; value: string; onChange: (v: string) => void; options: string[]; none?: string }) {
  const l = useContext(LookCtx)
  return <Field label={label} hint={hint} wide={wide}>{(id) => <select id={id} disabled={l.off} value={value} onChange={(e) => onChange(e.target.value)} className={box(l)}><option value="">{none}</option>{options.map((o) => <option key={o}>{o}</option>)}</select>}</Field>
}
function Pills({ label, hint, options, value, onChange }: { label: string; hint?: string; options: [string, string][]; value: string[]; onChange: (v: string) => void }) {
  const l = useContext(LookCtx)
  return (
    <fieldset disabled={l.off} className="min-w-0">
      <legend className={cn('mb-1.5', l.client ? 'font-semibold' : 'text-xs font-medium text-muted-foreground')}>{label}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map(([k, t]) => {
          const on = value.includes(k)
          return <button key={k} type="button" aria-pressed={on} onClick={() => onChange(k)} className={cn('cursor-pointer border disabled:cursor-default',
            l.client ? cn('min-h-11 rounded-xl px-4 font-medium focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-[#a57efd]', on ? 'border-plum bg-plum text-white' : 'border-transparent bg-tint text-plum hover:bg-[#e9e1fa]')
              : cn('rounded-md px-3 py-1.5 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary', on ? 'border-primary bg-primary/10 font-medium text-primary' : 'border-border bg-card hover:bg-muted'))}>{t}</button>
        })}
      </div>
      {hint && <p className={cn('mt-1.5', l.client ? 'text-[13.5px] text-dim' : 'text-xs text-muted-foreground')}>{hint}</p>}
    </fieldset>
  )
}
function Part({ title, about, children }: { title: string; about?: string; children: ReactNode }) {
  const l = useContext(LookCtx)
  return (
    <section className={l.client ? 'grid gap-5 rounded-2xl border border-hair p-4 @2xl:p-6' : 'grid gap-4 rounded-lg border border-border bg-card p-5 shadow-sm'}>
      <div><h2 className={l.client ? 'text-lg font-bold tracking-tight' : 'font-semibold'}>{title}</h2>{about && <p className={l.client ? 'text-dim' : 'mt-0.5 text-sm text-muted-foreground'}>{about}</p>}</div>
      {children}
    </section>
  )
}
const Two = ({ children }: { children: ReactNode }) => <div className="grid gap-4 sm:grid-cols-2">{children}</div>
function Check({ on, onChange, children }: { on: boolean; onChange: (v: boolean) => void; children: ReactNode }) {
  const l = useContext(LookCtx)
  return <label className={cn('flex cursor-pointer items-start gap-2.5', l.client ? 'min-h-11 items-center' : 'text-sm')}><input type="checkbox" disabled={l.off} checked={on} onChange={(e) => onChange(e.target.checked)} className={cn('shrink-0', l.client ? 'h-5 w-5 accent-[#5a31b8]' : 'mt-0.5 h-4 w-4 accent-[var(--brand,#1f4e79)]')} /><span>{children}</span></label>
}
function Small({ onClick, danger, children, label }: { onClick: () => void; danger?: boolean; children: ReactNode; label?: string }) {
  const l = useContext(LookCtx)
  return l.off ? null : <button type="button" aria-label={label} onClick={onClick} className={cn('inline-flex w-fit cursor-pointer items-center gap-1.5 font-medium', l.client ? 'min-h-11 rounded-xl px-4 font-semibold focus-visible:outline-3 focus-visible:outline-[#a57efd]' : 'h-9 rounded-md px-3 text-sm focus-visible:outline-2 focus-visible:outline-primary',
    danger ? 'text-danger hover:bg-danger/10' : l.client ? 'bg-white text-violet shadow-[inset_0_0_0_1.5px_#cdbdf0] hover:bg-tint' : 'border border-border bg-card hover:bg-muted')}>{children}</button>
}

const EMPTY: Omit<Person, 'id'> = { name: '', father: '', dob: null, gender: '', role: '', member: true, signs: false, pan: '', din: '', mobile: '', email: '', address: '' }
const PEOPLE: Record<string, [string, string]> = { proprietor: ['Proprietor', ''], partnership: ['Partners', 'partner'], llp: ['Designated partners', 'partner'], company: ['Directors', 'director'], opc: ['Director', 'director'], huf: ['Karta', ''], trust: ['Trustees or committee members', 'person'], government: ['Drawing and disbursing officer', 'person'] }

export function RegForm({ d, set, choices: c, client = false, off = false }: { d: Details; set: (d: Details) => void; choices: Choices; client?: boolean; off?: boolean }) {
  const put = (x: Partial<Details>) => set({ ...d, ...x })
  const adr = (x: Partial<Address>) => put({ address: { ...d.address, ...x } })
  const one = d.entity === 'proprietor' || d.entity === 'huf' || d.entity === 'opc' || d.entity === 'government' // one owner or head
  const corporate = ['company', 'opc', 'llp'].includes(d.entity)
  const [many, single] = PEOPLE[d.entity] ?? ['Owners', 'person']
  const add = (member: boolean) => {
    const id = `p${Math.max(0, ...d.people.map((p) => Number(p.id.slice(1)))) + 1}`
    const people = member ? d.people : d.people.map((p) => ({ ...p, signs: false }))
    put({ people: [...people, { ...EMPTY, id, member, role: member ? c.members[d.entity] ?? '' : 'Authorised signatory', signs: !member || !d.people.some((p) => p.signs) }] })
  }
  const person = (id: string, x: Partial<Person>) => put({ people: d.people.map((p) => (p.id === id ? { ...p, ...x } : x.signs ? { ...p, signs: false } : p)) })
  const entity = (k: string) => {
    const role = c.members[k] ?? ''
    const people = d.people.length ? d.people.map((p) => (p.member ? { ...p, role } : p)) : [{ ...EMPTY, id: 'p1', role, signs: true }]
    put({ entity: k, people })
  }
  const other = d.people.some((p) => !p.member)
  const consent = d.premises === 'consent'
  const who = d.premises === 'rented' ? 'Landlord' : d.premises === 'cowork' ? 'Co-working provider' : d.premises === 'inherited' ? 'Late owner' : 'Owner'
  return (
    <LookCtx.Provider value={{ client, off }}>
      <Part title="What is being registered" about="The documents depend on these answers.">
        <Pills label="Type of registration" options={[...Object.entries(c.types), ...(client ? [['', 'Not sure, please advise'] as [string, string]] : [])]} value={[d.reg_type]} onChange={(k) => put({ reg_type: k })}
          hint={{ composition: 'A fixed low rate, without input tax credit. Not for every business.', small: 'Quick approval when little tax is charged to registered buyers.', casual: 'For a short period, such as an exhibition. Apply at least 5 days before it starts.' }[d.reg_type]} />
        {d.reg_type === 'small' && <Check on={d.small_ok} onChange={(small_ok) => put({ small_ok })}>GST charged to registered buyers will not be more than ₹2.5 lakh in a month</Check>}
        {d.reg_type === 'composition' && <Two><Pick label="Kind of business for composition" value={d.composition} options={c.composition} onChange={(composition) => put({ composition })} /></Two>}
        {d.reg_type === 'casual' && <Two><Text type="date" label="From" value={d.casual_from} onChange={(v) => put({ casual_from: v || null })} /><Text type="date" label="To" value={d.casual_to} onChange={(v) => put({ casual_to: v || null })} /></Two>}
        <Pills label="Type of entity" options={Object.entries(c.entities)} value={[d.entity]} onChange={entity} />
        <Pills label="Place of business" options={Object.entries(c.premises)} value={[d.premises]} onChange={(k) => put({ premises: k, agreement: k === 'rented' ? d.agreement : '' })}
          hint={consent ? 'For a place that belongs to a relative, partner, director or friend, and no rent is paid.' : d.premises === 'owned' ? 'Only when the papers are in the name of the business itself, or of the proprietor.' : d.premises === 'inherited' ? 'When no paper is in the name of the applicant yet.' : undefined} />
        {d.premises === 'rented' && <Pills label="Is there a rent agreement?" options={Object.entries(c.agreements)} value={[d.agreement]} onChange={(agreement) => put({ agreement })} />}
      </Part>

      <Part title="The business">
        <Two>
          <Text label="Name, exactly as on the PAN card" value={d.legal_name} onChange={(legal_name) => put({ legal_name })} />
          <Text label="Trade name" hint="The name on the shop board or the bills" value={d.trade_name} onChange={(trade_name) => put({ trade_name })} />
          <Text label={d.entity === 'proprietor' ? 'PAN of the proprietor' : 'PAN of the business'} caps max={10} value={d.pan} onChange={(pan) => put({ pan })} />
          {corporate && <Text label={d.entity === 'llp' ? 'LLP number (LLPIN)' : 'Company number (CIN)'} caps max={21} value={d.cin} onChange={(cin) => put({ cin })} />}
          <Text label="Mobile for GST" hint="The GST portal sends an OTP here" type="tel" value={d.mobile} onChange={(mobile) => put({ mobile })} />
          <Text label="Email for GST" hint="The GST portal sends an OTP here" type="email" value={d.email} onChange={(email) => put({ email })} />
          <Text label="Date the business started" type="date" value={d.start_on} onChange={(v) => put({ start_on: v || null })} />
          <Pick label="Reason to register" value={d.reason} options={c.reasons} onChange={(reason) => put({ reason })} />
        </Two>
        <Pills label="Nature of business" hint="Choose all that fit." options={c.activities.map((x) => [x, x])} value={d.activity} onChange={(k) => put({ activity: d.activity.includes(k) ? d.activity.filter((x) => x !== k) : [...d.activity, k] })} />
        <div className="grid gap-2">
          <span className={client ? 'font-semibold' : 'text-xs font-medium text-muted-foreground'}>Goods or services, the main five</span>
          {[...d.goods, ...(d.goods.length < 5 && !off ? [{ code: '', name: '' }] : [])].map((g, i) => {
            const now = (x: Partial<typeof g>) => { const goods = [...d.goods]; goods[i] = { ...g, ...x }; put({ goods: goods.filter((y) => y.code || y.name) }) }
            return <div key={i} className="flex gap-2"><input aria-label={`What you sell, ${i + 1}`} disabled={off} maxLength={200} placeholder={i ? 'Another one' : 'For example, electrical cables'} value={g.name} onChange={(e) => now({ name: e.target.value })} className={box({ client, off })} />
              <input aria-label={`HSN or SAC code, ${i + 1}`} disabled={off} inputMode="numeric" maxLength={8} placeholder={client ? 'Code, if known' : 'HSN or SAC'} value={g.code} onChange={(e) => now({ code: e.target.value.replace(/\D/g, '') })} className={cn(box({ client, off }), 'w-36 shrink-0')} /></div>
          })}
        </div>
      </Part>

      <Part title="Address of the place of business" about="Write it as on the electricity bill or the agreement.">
        <Two>
          <Text label="Door, flat or shop number" value={d.address.unit} onChange={(unit) => adr({ unit })} />
          <Text label="Floor" value={d.address.floor} onChange={(floor) => adr({ floor })} />
          <Text label="Name of the building" value={d.address.building} onChange={(building) => adr({ building })} />
          <Text label="Road or street" value={d.address.road} onChange={(road) => adr({ road })} />
          <Text label="Locality or area" value={d.address.locality} onChange={(locality) => adr({ locality })} />
          <Text label="City, town or village" value={d.address.city} onChange={(city) => adr({ city })} />
          <Text label="District" value={d.address.district} onChange={(district) => adr({ district })} />
          <Text label="PIN code" mode="numeric" max={6} value={d.address.pin} onChange={(pin) => adr({ pin: pin.replace(/\D/g, '') })} />
          <Pick label="State" value={d.state} options={c.states} onChange={(state) => put({ state })} />
        </Two>
        {d.premises && !['owned', 'sez'].includes(d.premises) && (
          <Two>
            <Text label={consent ? 'Owner of the premises' : `Name of the ${who.toLowerCase()}`} hint={consent || d.premises === 'rented' ? 'All the owners, if there is more than one' : undefined} wide={!consent} value={d.owner_name} onChange={(owner_name) => put({ owner_name })} />
            {consent && <>
              <Text label="How the owner is related" placeholder="Such as father of a partner" value={d.owner_relation} onChange={(owner_relation) => put({ owner_relation })} />
              <Text label="Owner's father's or mother's name" value={d.owner_father} onChange={(owner_father) => put({ owner_father })} />
              <Text label="Area used, in square feet" mode="numeric" max={20} value={d.area} onChange={(area) => put({ area })} />
              <Area label="Owner's home address" value={d.owner_address} onChange={(owner_address) => put({ owner_address })} />
              <Text wide label="Which part of the premises is used" placeholder="Such as the entire first floor" value={d.portion} onChange={(portion) => put({ portion })} />
            </>}
            {d.agreement === 'none' && <Text label="Used since (month and year)" placeholder="Such as April 2024" value={d.since} onChange={(since) => put({ since })} />}
          </Two>
        )}
      </Part>

      {d.entity && (
        <Part title={many} about={client ? 'Fill in what you know. We will ask for the rest.' : undefined}>
          {d.people.map((p, i) => (
            <div key={p.id} className={cn('grid gap-4', i > 0 && 'border-t pt-5', client ? 'border-hair' : 'border-border')}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-semibold">{p.name || (p.member ? `${c.members[d.entity] ?? 'Person'}${one ? '' : ` ${i + 1}`}` : 'Person who signs')}</h3>
                <div className="flex items-center gap-3">
                  {(d.people.length > 1 || !p.signs) && <Check on={p.signs} onChange={(v) => person(p.id, { signs: v })}>Signs the application</Check>}
                  {(d.people.length > 1 || !p.member) && <Small danger label={`Remove ${p.name || 'this person'}`} onClick={() => put({ people: d.people.filter((x) => x.id !== p.id) })}><Trash2 className="h-4 w-4" /></Small>}
                </div>
              </div>
              <Two>
                <Text label="Name, as on the PAN card" value={p.name} onChange={(name) => person(p.id, { name })} />
                <Text label="Father's name" value={p.father} onChange={(father) => person(p.id, { father })} />
                <Text label="Date of birth" type="date" value={p.dob} onChange={(v) => person(p.id, { dob: v || null })} />
                <Pick label="Gender" value={p.gender} options={['Male', 'Female', 'Others']} onChange={(gender) => person(p.id, { gender })} />
                <Text label="PAN" caps max={10} value={p.pan} onChange={(pan) => person(p.id, { pan })} />
                {corporate && p.member && <Text label="DIN" mode="numeric" max={8} value={p.din} onChange={(din) => person(p.id, { din: din.replace(/\D/g, '') })} />}
                {!p.member && <Text label="Position" value={p.role} onChange={(role) => person(p.id, { role })} />}
                <Text label="Mobile" type="tel" value={p.mobile} onChange={(mobile) => person(p.id, { mobile })} />
                <Text label="Email" type="email" value={p.email} onChange={(email) => person(p.id, { email })} />
                <Area label="Home address, as on the Aadhaar" value={p.address} onChange={(address) => person(p.id, { address })} />
              </Two>
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            {(!one || !d.people.some((p) => p.member)) && d.people.length < 30 && <Small onClick={() => add(true)}><Plus className="h-4 w-4" /> Add a {single || 'person'}</Small>}
            {!other && <Small onClick={() => add(false)}><Plus className="h-4 w-4" /> Someone else signs</Small>}
          </div>
        </Part>
      )}
    </LookCtx.Provider>
  )
}
