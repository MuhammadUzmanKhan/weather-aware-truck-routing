// Pure builders turning API responses into GeoJSON / style expressions for MapLibre.
import type { FeatureCollection } from 'geojson'
import type { ExpressionSpecification } from 'maplibre-gl'
import type { Checkpoint, HeatmapResponse, PlanResponse, RouteOption } from '../types'
import { formatTime } from './format'
import { riskColor } from './risk'

type FC = FeatureCollection
export const EMPTY_FC: FC = { type: 'FeatureCollection', features: [] }

export const checkpointKey = (routeId: string, index: number) => `${routeId}:${index}`

export function routesData(plan: PlanResponse | null, selectedId: string | null): FC {
  if (!plan) return EMPTY_FC
  return {
    type: 'FeatureCollection',
    features: plan.routes.map((r) => ({
      type: 'Feature',
      properties: { id: r.id, selected: r.id === selectedId },
      geometry: { type: 'LineString', coordinates: r.geometry },
    })),
  }
}

export function riskData(route: RouteOption | undefined): FC {
  if (!route) return EMPTY_FC
  return {
    type: 'FeatureCollection',
    features: route.risk_segments.map((s) => ({
      type: 'Feature',
      properties: { level: s.level },
      geometry: { type: 'LineString', coordinates: s.coordinates },
    })),
  }
}

export function checkpointsData(plan: PlanResponse | null, selectedId: string | null): FC {
  if (!plan) return EMPTY_FC
  // Circles draw in feature order: put the selected route last so it sits on top.
  const ordered = [...plan.routes].sort((a, b) => Number(a.id === selectedId) - Number(b.id === selectedId))
  return {
    type: 'FeatureCollection',
    features: ordered.flatMap((r) =>
      r.checkpoints.map((c) => ({
        type: 'Feature' as const,
        properties: { route: r.id, index: c.index, key: checkpointKey(r.id, c.index), level: c.risk.level, selected: r.id === selectedId },
        geometry: { type: 'Point' as const, coordinates: [c.lon, c.lat] },
      })),
    ),
  }
}

/** Heatmap points carry one weight per forecast hour as flat properties w0..w48. */
export function heatData(heatmap: HeatmapResponse | null): FC {
  if (!heatmap) return EMPTY_FC
  return {
    type: 'FeatureCollection',
    features: heatmap.points.map((coordinates, i) => {
      const properties: Record<string, number> = {}
      heatmap.weights[i].forEach((w, h) => (properties[`w${h}`] = w))
      return { type: 'Feature', properties, geometry: { type: 'Point', coordinates } }
    }),
  }
}

/** Weight for a fractional hour: linear blend of the two neighbouring hours for smooth scrubbing. */
export function heatWeightExpression(hour: number, maxHour: number): ExpressionSpecification {
  const h0 = Math.min(Math.floor(hour), maxHour)
  const h1 = Math.min(h0 + 1, maxHour)
  const f = hour - h0
  if (f < 0.01 || h0 === h1) return ['get', `w${h0}`]
  return ['+', ['*', ['get', `w${h0}`], 1 - f], ['*', ['get', `w${h1}`], f]]
}

/**
 * Kernel radius that tracks the grid spacing at every zoom level. With a
 * Gaussian kernel of radius 2x spacing, a uniform field of weight w sums to a
 * density of about 1.1w, so heatmap density reads directly as risk / 4.
 */
export function heatRadiusExpression(heatmap: HeatmapResponse): ExpressionSpecification {
  const lat = heatmap.points.reduce((s, p) => s + p[1], 0) / Math.max(1, heatmap.points.length)
  const metersPerPixelZ0 = (40075016.686 * Math.cos((lat * Math.PI) / 180)) / 512
  const r0 = (2 * heatmap.spacing_m) / metersPerPixelZ0
  return ['interpolate', ['exponential', 2], ['zoom'], 0, r0, 12, r0 * 4096]
}

export const HEAT_COLOR: ExpressionSpecification = [
  'interpolate',
  ['linear'],
  ['heatmap-density'],
  0, 'rgba(22,163,74,0)',
  0.1, 'rgba(22,163,74,0)',
  0.2, 'rgba(132,204,22,0.35)',
  0.3, 'rgba(234,179,8,0.5)',
  0.5, 'rgba(249,115,22,0.6)',
  0.75, 'rgba(220,38,38,0.68)',
  1, 'rgba(126,34,206,0.75)',
]

const escape = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!)

export function checkpointPopupHtml(route: RouteOption, cp: Checkpoint): string {
  const w = cp.weather
  const gust = w.gust_mph != null ? ` <em class="gust">gust ${w.gust_mph.toFixed(0)}</em>` : ''
  const temp = w.temperature_f != null ? `<div><span>Temp</span>${w.temperature_f.toFixed(0)}°F</div>` : ''
  const drivers = cp.risk.drivers.length
    ? `<div class="pp-drivers">${cp.risk.drivers.map(escape).join('<br>')}</div>`
    : ''
  return `
    <div class="pp">
      <div class="pp-head">
        <strong>${escape(route.name)}</strong> · mile ${cp.mile.toFixed(0)}
        <span class="pill" style="background:${riskColor(cp.risk.level)}">${cp.risk.label}</span>
      </div>
      <div class="pp-eta">ETA ${escape(formatTime(cp.eta))}</div>
      <div class="pp-grid">
        <div><span>Wind</span>${w.wind_mph.toFixed(0)} mph${gust}</div>
        <div><span>Rain</span>${w.rain_in_hr.toFixed(2)} in/hr</div>
        <div><span>Snow</span>${w.snow_in_hr.toFixed(2)} in/hr</div>
        ${temp}
      </div>
      ${drivers}
    </div>`
}
