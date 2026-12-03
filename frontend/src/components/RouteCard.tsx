import { formatDuration, formatMiles, formatTime } from '../lib/format'
import { RISK_LEVELS, ROUTE_COLORS, riskColor, riskLabel } from '../lib/risk'
import type { RouteOption } from '../types'

interface Props {
  route: RouteOption
  selected: boolean
  onSelect: () => void
}

/** Stacked bar of miles spent in each risk level, in route order. */
function RiskStrip({ route }: { route: RouteOption }) {
  const total = route.distance_mi || 1
  const n = route.checkpoints.length
  return (
    <div className="risk-strip" aria-hidden="true">
      {route.checkpoints.map((cp, i) => {
        // Each checkpoint represents the road halfway to its neighbours.
        const prev = i > 0 ? route.checkpoints[i - 1].mile : cp.mile
        const next = i < n - 1 ? route.checkpoints[i + 1].mile : cp.mile
        const width = ((next - prev) / 2 / total) * 100
        return <span key={i} style={{ width: `${width}%`, background: riskColor(cp.risk.level) }} />
      })}
    </div>
  )
}

export default function RouteCard({ route, selected, onSelect }: Props) {
  const miles = route.stats.miles_by_level
  const flagged = RISK_LEVELS.filter((r) => r.level > 0 && miles[r.key] > 0)
  return (
    <button type="button" className={`route-card ${selected ? 'selected' : ''}`} onClick={onSelect} aria-pressed={selected}>
      <div className="route-card-head">
        <span className="route-chip" style={{ background: ROUTE_COLORS[route.id] }}>{route.id}</span>
        <span className="route-summary" title={route.summary}>via {route.summary}</span>
        {route.recommended && <span className="badge">Recommended</span>}
      </div>
      <div className="route-metrics">
        <div><strong>{formatDuration(route.duration_s)}</strong><span>drive time</span></div>
        <div><strong>{formatMiles(route.distance_mi)}</strong><span>distance</span></div>
        <div><strong>{formatTime(route.arrival)}</strong><span>arrival</span></div>
      </div>
      <RiskStrip route={route} />
      <div className="route-risk">
        <span className="pill" style={{ background: riskColor(route.stats.max_level) }}>
          Max {riskLabel(route.stats.max_level)}
        </span>
        <span className="muted">avg risk {route.stats.avg_risk.toFixed(2)}</span>
        {flagged.length === 0 ? (
          <span className="muted">no flagged miles</span>
        ) : (
          flagged.map((r) => (
            <span key={r.key} className="risk-miles">
              <i style={{ background: r.color }} />
              {miles[r.key].toFixed(0)} mi {r.label}
            </span>
          ))
        )}
      </div>
    </button>
  )
}
