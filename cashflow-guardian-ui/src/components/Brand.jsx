export function Logo({ size = 38, tile = '#1E3A5F' }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
      <rect width="48" height="48" rx="12" fill={tile} />
      <path d="M24 8.5l12.5 4.7v9.6c0 7.8-5.2 13.6-12.5 16.7-7.3-3.1-12.5-8.9-12.5-16.7v-9.6L24 8.5z"
        stroke="#F5B83D" strokeWidth="2" strokeLinejoin="round" />
      <path d="M16.5 27.5l5.2-5.6 4 3.6 6.3-7.4" stroke="#F28C28" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="32" cy="18.1" r="2.1" fill="#F28C28" />
    </svg>
  );
}

export function Brand({ light = false, tile }) {
  return (
    <div className="brand">
      <Logo tile={tile} />
      <div className="brand-text">
        <b style={{ color: light ? '#fff' : '#1E3A5F' }}>CashFlow</b>
        <span style={{ color: light ? '#F5B83D' : '#F28C28' }}>Guardian</span>
      </div>
    </div>
  );
}