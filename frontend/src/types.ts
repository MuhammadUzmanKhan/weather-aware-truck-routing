// Shapes returned by the Django API (see backend/planner/services/planner.py).

export type RiskLevel = 0 | 1 | 2 | 3 | 4
export type LevelKey = 'low' | 'moderate' | 'high' | 'severe' | 'no_travel'
export type LngLat = [number, number]

export interface Place {
  label: string
  lat: number
  lon: number
}

export interface Weather {
  wind_mph: number
  gust_mph: number | null
  rain_in_hr: number
  snow_in_hr: number
  temperature_f: number | null
  weather_code: number | null
}

export interface Checkpoint {
  index: number
  mile: number
  lat: number
  lon: number
  eta: string
  weather: Weather
  risk: {
    level: RiskLevel
    label: string
    wind: RiskLevel
    rain: RiskLevel
    snow: RiskLevel
    drivers: string[]
  }
}

export interface RouteOption {
  id: string
  name: string
  summary: string
  provider: string
  recommended: boolean
  distance_mi: number
  duration_s: number
  departure: string
  arrival: string
  geometry: LngLat[]
  times_s: number[]
  risk_segments: { level: RiskLevel; coordinates: LngLat[] }[]
  stats: {
    miles_by_level: Record<LevelKey, number>
    avg_risk: number
    max_level: RiskLevel
  }
  checkpoints: Checkpoint[]
}

export interface PlanResponse {
  departure: string
  load_lbs: number
  interval_miles: number
  recommended_id: string
  recommendation: {
    route_id: string
    headline: string
    reasons: string[]
    advisories: string[]
  }
  routes: RouteOption[]
  origin: Place
  destination: Place
}

export interface PlanRequest {
  origin: Partial<Place> & { label: string }
  destination: Partial<Place> & { label: string }
  departure: string
  load_lbs: number
  interval_miles: 10 | 25 | 50
}

export interface HeatmapResponse {
  start: string
  hours: number
  spacing_m: number
  points: LngLat[]
  weights: number[][]
}

export interface CheckpointRef {
  routeId: string
  index: number
}
