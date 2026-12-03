import { useEffect, useMemo, useRef, useState } from 'react'
import { formatTime } from '../lib/format'
import { RISK_LEVELS, riskColor, riskLabel } from '../lib/risk'
import type { HeatmapResponse, RiskLevel } from '../types'

const HOURS_PER_SECOND = 4

interface Props {
  departure: string
  heatmap: HeatmapResponse | null
  hour: number
  onHour: (hour: number) => void
  status: 'idle' | 'loading' | 'ready' | 'error'
  error: string | null
  showHeatmap: boolean
  onToggleHeatmap: (show: boolean) => void
}

export default function TimeSlider({ departure, heatmap, hour, onHour, status, error, showHeatmap, onToggleHeatmap }: Props) {
  const [playing, setPlaying] = useState(false)
  const hours = heatmap?.hours ?? 48
  // Worst risk anywhere in the corridor at the current hour (weights are risk / 4).
  const peak = useMemo(() => {
    if (!heatmap) return null
    const h = Math.round(hour)
    const max = heatmap.weights.reduce((m, w) => Math.max(m, w[h] ?? 0), 0)
    return Math.min(4, Math.floor(max * 4 + 1e-6)) as RiskLevel
  }, [heatmap, hour])
  const hourRef = useRef(hour)
  useEffect(() => {
    hourRef.current = hour
  }, [hour])

  // Animate with requestAnimationFrame; fractional hours blend smoothly on the map.
  useEffect(() => {
    if (!playing) return
    let frame = 0
    let last = performance.now()
    const tick = (now: number) => {
      const next = hourRef.current + ((now - last) / 1000) * HOURS_PER_SECOND
      last = now
      if (next >= hours) {
        onHour(hours)
        setPlaying(false)
        return
      }
      onHour(next)
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, hours, onHour])

  const at = new Date(new Date(departure).getTime() + hour * 3600 * 1000)
  const disabled = status !== 'ready'

  return (
    <div className="time-panel">
      <div className="time-row">
        <button
          type="button"
          className="play"
          disabled={disabled}
          aria-label={playing ? 'Pause forecast animation' : 'Play forecast animation'}
          onClick={() => {
            if (!playing && hour >= hours) onHour(0)
            setPlaying(!playing)
          }}
        >
          {playing ? '❚❚' : '▶'}
        </button>
        <div className="time-label">
          <strong>+{Math.floor(hour)} h</strong>
          <span>{formatTime(at)}</span>
        </div>
        <input
          type="range"
          min={0}
          max={hours}
          step={0.1}
          value={hour}
          disabled={disabled}
          aria-label="Forecast hour after departure"
          onChange={(e) => {
            setPlaying(false)
            onHour(Number(e.target.value))
          }}
        />
        <label className="toggle">
          <input type="checkbox" checked={showHeatmap} onChange={(e) => onToggleHeatmap(e.target.checked)} />
          Heatmap
        </label>
      </div>
      <div className="time-foot">
        <span className="legend">
          {RISK_LEVELS.map((r) => (
            <span key={r.key}>
              <i style={{ background: r.color }} />
              {r.label}
            </span>
          ))}
        </span>
        <span className="muted">
          {status === 'loading' && 'Loading 48 h corridor forecast…'}
          {status === 'error' && <span className="error-text">Heatmap unavailable: {error}</span>}
          {status === 'ready' && peak !== null && (
            <>
              Corridor peak now{' '}
              <span className="pill" style={{ background: riskColor(peak) }}>{riskLabel(peak)}</span>
              {' · '}trucks show position at this time
            </>
          )}
        </span>
      </div>
    </div>
  )
}
