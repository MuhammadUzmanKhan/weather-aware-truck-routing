import { formatTime } from '../lib/format'
import { riskColor } from '../lib/risk'
import type { CheckpointRef, RouteOption } from '../types'

interface Props {
  route: RouteOption
  focus: CheckpointRef | null
  onFocus: (ref: CheckpointRef) => void
}

export default function CheckpointList({ route, focus, onFocus }: Props) {
  return (
    <section className="checkpoints">
      <h3>
        {route.name} checkpoints <span className="muted">({route.checkpoints.length})</span>
      </h3>
      <table>
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th title="Sustained wind, mph">Wind</th>
            <th title="Rain, in/hr">Rain</th>
            <th title="Snow, in/hr">Snow</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody>
          {route.checkpoints.map((cp) => {
            const active = focus?.routeId === route.id && focus.index === cp.index
            return (
              <tr
                key={cp.index}
                className={active ? 'active' : ''}
                onClick={() => onFocus({ routeId: route.id, index: cp.index })}
                title={cp.risk.drivers.join(', ') || 'No weather risk drivers'}
              >
                <td>{cp.mile.toFixed(0)}</td>
                <td>{formatTime(cp.eta)}</td>
                <td>{cp.weather.wind_mph.toFixed(0)}</td>
                <td>{cp.weather.rain_in_hr.toFixed(2)}</td>
                <td>{cp.weather.snow_in_hr.toFixed(2)}</td>
                <td>
                  <span className="pill" style={{ background: riskColor(cp.risk.level) }}>{cp.risk.label}</span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </section>
  )
}
