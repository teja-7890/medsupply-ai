/**
 * Shared Recharts styling, so every chart matches the dark theme and keeps readable contrast.
 * Colours meet WCAG AA against the card background (#0f1b38).
 */
export const GRID_STROKE = '#1e2b4d'
export const TOOLTIP_STYLE = { background: '#0f1b38', border: '1px solid #22325c' }
export const COMPACT_MARGIN = { top: 5, right: 5, left: -25, bottom: 0 }
export const WIDE_MARGIN = { top: 10, right: 10, left: -10, bottom: 0 }

/** Axis tick style; small charts use 11px, full-width charts 12px. */
export const axisTick = (fontSize = 11) => ({ fill: '#a9bbdb', fontSize })

/** Series colours by meaning, reused across pages so the same thing always has the same colour. */
export const SERIES_COLORS = {
  demand: '#38bdf8',
  stockout: '#ff5470',
  forecast: '#c4b5fd',
  stock: '#22d3a6',
  predicted: '#a78bfa',
  observed: '#22d3a6',
}
