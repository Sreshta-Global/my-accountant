/** A mobile number as people write it. */
export const phone = (v: string) => (/^91\d{10}$/.test(v) ? `+91 ${v.slice(2, 7)} ${v.slice(7)}` : `+${v}`)

/** Who a file or message came from, by email or WhatsApp. */
export const from = (m: { via: string | null; sender: string | null }) => (m.via === 'whatsapp' ? phone(m.sender ?? '') : (m.sender ?? ''))
