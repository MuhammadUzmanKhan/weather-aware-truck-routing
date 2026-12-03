import type { ExpressionSpecification } from 'maplibre-gl'
import type { LevelKey, RiskLevel } from '../types'

export const RISK_LEVELS: { level: RiskLevel; key: LevelKey; label: string; color: string }[] = [
  { level: 0, key: 'low', label: 'Low', color: '#16a34a' },
  { level: 1, key: 'moderate', label: 'Moderate', color: '#eab308' },
  { level: 2, key: 'high', label: 'High', color: '#f97316' },
  { level: 3, key: 'severe', label: 'Severe', color: '#dc2626' },
  { level: 4, key: 'no_travel', label: 'No Travel', color: '#7e22ce' },
]

export const riskColor = (level: RiskLevel) => RISK_LEVELS[level].color
export const riskLabel = (level: RiskLevel) => RISK_LEVELS[level].label

// MapLibre `match` expression mapping a numeric `level` property to its colour.
export const RISK_COLOR_EXPRESSION = [
  'match',
  ['get', 'level'],
  ...RISK_LEVELS.flatMap((r) => [r.level, r.color]),
  '#94a3b8',
] as unknown as ExpressionSpecification

// Identity colours for routes A/B/C (truck markers, chips).
export const ROUTE_COLORS: Record<string, string> = { A: '#2563eb', B: '#0891b2', C: '#c026d3' }
