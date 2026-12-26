// Original artwork for the login page: the My Accountant mark (an open ledger with a
// growth line that keeps drawing itself) and a small animated picture for each module.
// Plain SVG + CSS (index.css, ma-* classes); no images or outside files.
import { useId } from 'react'

const W = '#ffffff'
const L = '#d9c8ff' // lavender

export function MarkArt({ className = '', animated = true }: { className?: string; animated?: boolean }) {
  const a = (c: string) => (animated ? c : '')
  const id = useId().replace(/:/g, '')  // unique gradient ids: the mark can appear twice on a page
  return (
    <svg viewBox="0 0 64 64" className={className} role="img" aria-label="My Accountant">
      <defs>
        <linearGradient id={`${id}bg`} x1="4" y1="2" x2="60" y2="62" gradientUnits="userSpaceOnUse">
          <stop stopColor="#b48cff" /><stop offset=".55" stopColor="#6d43d6" /><stop offset="1" stopColor="#3a1d86" />
        </linearGradient>
        <radialGradient id={`${id}gl`} cx="46" cy="20" r="22" gradientUnits="userSpaceOnUse">
          <stop stopColor="#fff" stopOpacity=".45" /><stop offset="1" stopColor="#fff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="64" height="64" rx="17" fill={`url(#${id}bg)`} />
      <circle cx="46" cy="20" r="22" fill={`url(#${id}gl)`} className={a('ma-breathe')} />
      {/* open ledger */}
      <path d="M11 24c7-3.5 14-3.5 21 0v25c-7-3.5-14-3.5-21 0z" fill={W} fillOpacity=".16" stroke={W} strokeOpacity=".85" strokeWidth="2" strokeLinejoin="round" />
      <path d="M32 24c7-3.5 14-3.5 21 0v25c-7-3.5-14-3.5-21 0z" fill={W} fillOpacity=".1" stroke={W} strokeOpacity=".85" strokeWidth="2" strokeLinejoin="round" />
      <path d="M15 31h12M15 36h9M37 31h12M37 36h8" stroke={W} strokeOpacity=".5" strokeWidth="1.6" strokeLinecap="round" />
      {/* growth line rising out of the book */}
      <path d="M14 43 23 37l6 3 9-10 9-11" stroke={W} strokeWidth="3.4" strokeLinecap="round" strokeLinejoin="round" fill="none" className={a('ma-draw')} />
      <circle cx="47" cy="19" r="3.4" fill={W} />
      {animated && <circle cx="47" cy="19" r="3.4" fill="none" stroke={W} strokeWidth="1.5" className="ma-ping" />}
    </svg>
  )
}

function Frame({ children }: { children: React.ReactNode }) {
  return <svg viewBox="0 0 160 90" className="h-full w-full" aria-hidden>{children}</svg>
}

// Two statements matched line by line.
export function RecoArt() {
  const rows = [22, 34, 46, 58]
  return (
    <Frame>
      <g className="ma-float">
        <rect x="14" y="10" width="46" height="64" rx="6" fill={W} fillOpacity=".14" stroke={W} strokeOpacity=".5" />
        {rows.map((y) => <rect key={y} x="21" y={y} width="32" height="5" rx="2.5" fill={W} fillOpacity=".7" />)}
      </g>
      <g className="ma-float" style={{ animationDelay: '-2.2s' }}>
        <rect x="100" y="14" width="46" height="64" rx="6" fill={W} fillOpacity=".14" stroke={W} strokeOpacity=".5" />
        {rows.map((y) => <rect key={y} x="107" y={y + 4} width="32" height="5" rx="2.5" fill={L} fillOpacity=".8" />)}
      </g>
      {rows.map((y, i) => <path key={y} d={`M56 ${y + 2.5} C80 ${y + 2.5} 80 ${y + 6.5} 104 ${y + 6.5}`} stroke={L} strokeWidth="1.6" fill="none" className="ma-flow" style={{ animationDelay: `${i * -0.25}s` }} />)}
      <g className="ma-pop"><circle cx="80" cy="44" r="11" fill={W} /><path d="m74.5 44 4 4 7-8" stroke="#6d43d6" strokeWidth="2.6" fill="none" strokeLinecap="round" strokeLinejoin="round" /></g>
    </Frame>
  )
}

// Money dropping into the bank, a bill waiting beside it.
export function BankArt() {
  return (
    <Frame>
      <path d="M20 40 52 24l32 16z" fill={W} fillOpacity=".85" />
      {[26, 40, 54, 68].map((x) => <rect key={x} x={x} y="44" width="6" height="22" rx="2" fill={W} fillOpacity=".55" />)}
      <rect x="20" y="68" width="64" height="6" rx="2" fill={W} fillOpacity=".85" />
      {[0, 1, 2].map((i) => (
        <g key={i} className="ma-drop" style={{ animationDelay: `${i * -0.85}s` }}>
          <ellipse cx={52} cy={14 + 0} rx="7" ry="3" fill={L} />
        </g>
      ))}
      <g className="ma-float" style={{ animationDelay: '-1.5s' }}>
        <path d="M104 16h38v58l-6-4-6 4-7-4-6 4-7-4-6 4z" fill={W} fillOpacity=".16" stroke={W} strokeOpacity=".6" strokeLinejoin="round" />
        <path d="M111 28h24M111 36h18M111 44h22" stroke={W} strokeOpacity=".75" strokeWidth="3" strokeLinecap="round" />
        <rect x="111" y="52" width="24" height="8" rx="4" fill={L} />
      </g>
    </Frame>
  )
}

// A return being checked: magnifier scanning, shield confirming.
export function GstArt() {
  return (
    <Frame>
      <rect x="18" y="10" width="72" height="70" rx="7" fill={W} fillOpacity=".14" stroke={W} strokeOpacity=".5" />
      <rect x="27" y="19" width="30" height="6" rx="3" fill={W} fillOpacity=".85" />
      {[33, 43, 53, 63].map((y, i) => <g key={y}><rect x="27" y={y} width="36" height="4" rx="2" fill={W} fillOpacity=".55" /><rect x="68" y={y} width="13" height="4" rx="2" fill={i === 2 ? L : W} fillOpacity={i === 2 ? 1 : 0.55} /></g>)}
      <g className="ma-scan">
        <circle cx="38" cy="38" r="12" fill={W} fillOpacity=".12" stroke={W} strokeWidth="3" />
        <path d="m47 47 9 9" stroke={W} strokeWidth="4" strokeLinecap="round" />
      </g>
      <g className="ma-float" style={{ animationDelay: '-1s' }}>
        <path d="M124 14 146 22v18c0 15-10 25-22 30-12-5-22-15-22-30V22z" fill={W} fillOpacity=".9" />
        <path d="m115 41 7 7 12-13" stroke="#6d43d6" strokeWidth="3.4" fill="none" strokeLinecap="round" strokeLinejoin="round" className="ma-draw" />
      </g>
    </Frame>
  )
}

// Statements building up: bars rising, trend line on top.
export function FsArt() {
  const bars = [[22, 34], [44, 26], [66, 44], [88, 38], [110, 54], [132, 62]] as const
  return (
    <Frame>
      <path d="M14 78h134" stroke={W} strokeOpacity=".5" strokeWidth="1.5" />
      {bars.map(([x, h], i) => <rect key={x} x={x} y={78 - h} width="14" height={h} rx="3" fill={i % 2 ? L : W} fillOpacity={i % 2 ? 0.9 : 0.75} className="ma-grow" style={{ animationDelay: `${i * 0.12}s` }} />)}
      <path d="M29 38 51 46l22-18 22 6 22-16 22-8" stroke={W} strokeWidth="2.5" fill="none" strokeLinecap="round" strokeLinejoin="round" className="ma-draw" />
      <circle cx="139" cy="10" r="3.5" fill={W} />
      <circle cx="139" cy="10" r="3.5" fill="none" stroke={W} className="ma-ping" />
    </Frame>
  )
}

// Marketplace orders arriving as parcels into a storefront.
export function MarketArt() {
  return (
    <Frame>
      <path d="M22 30h56l-4 44H26z" fill={W} fillOpacity=".85" />
      <path d="M36 30v-6a14 14 0 0 1 28 0v6" stroke={W} strokeWidth="3.5" fill="none" strokeLinecap="round" />
      <path d="M38 50h24" stroke="#6d43d6" strokeWidth="3" strokeLinecap="round" />
      {[0, 1, 2].map((i) => (
        <g key={i} className="ma-drop" style={{ animationDelay: `${i * -0.85}s` }}>
          <rect x={102 + i * 0} y={44} width="22" height="18" rx="3" fill={i === 1 ? L : W} fillOpacity=".9" transform={`translate(${i * 12 - 12} 0)`} />
        </g>
      ))}
      <path d="M92 70h50" stroke={W} strokeOpacity=".5" strokeWidth="1.5" />
      <path d="M84 40c6-6 12-6 18 0" stroke={L} strokeWidth="1.6" fill="none" className="ma-flow" />
    </Frame>
  )
}

// Two systems kept in step: the app and Zoho/Tally, with data going both ways.
export function ConnectArt() {
  return (
    <Frame>
      <g className="ma-float"><rect x="16" y="22" width="44" height="46" rx="10" fill={W} fillOpacity=".9" /><text x="38" y="51" textAnchor="middle" fontSize="15" fontWeight="700" fill="#6d43d6">MA</text></g>
      <g className="ma-float" style={{ animationDelay: '-2.2s' }}><rect x="100" y="22" width="44" height="46" rx="10" fill={W} fillOpacity=".16" stroke={W} strokeOpacity=".6" /><path d="M110 38h24M110 46h18M110 54h22" stroke={W} strokeOpacity=".8" strokeWidth="3" strokeLinecap="round" /></g>
      <path d="M62 36h36" stroke={L} strokeWidth="2" className="ma-flow" />
      <path d="M98 54H62" stroke={W} strokeWidth="2" className="ma-flow" />
      <path d="m93 32 5 4-5 4M67 50l-5 4 5 4" stroke={W} strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </Frame>
  )
}
