import { useCallback, useMemo, useRef, useState } from 'react'
import { ApiError, fetchHeatmap, planRoutes } from './api'
import CheckpointList from './components/CheckpointList'
import MapView from './components/MapView'
import PlanForm from './components/PlanForm'
import Recommendation from './components/Recommendation'
import RouteCard from './components/RouteCard'
import TimeSlider from './components/TimeSlider'
import { timeZoneName } from './lib/format'
import type { CheckpointRef, HeatmapResponse, PlanRequest, PlanResponse } from './types'

type HeatStatus = 'idle' | 'loading' | 'ready' | 'error'

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Please try again.')

export default function App() {
  const [plan, setPlan] = useState<PlanResponse | null>(null)
  const [planning, setPlanning] = useState(false)
  const [planError, setPlanError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [focus, setFocus] = useState<CheckpointRef | null>(null)
  const [heatmap, setHeatmap] = useState<HeatmapResponse | null>(null)
  const [heatStatus, setHeatStatus] = useState<HeatStatus>('idle')
  const [heatError, setHeatError] = useState<string | null>(null)
  const [hour, setHour] = useState(0)
  const [showHeatmap, setShowHeatmap] = useState(true)
  const inflight = useRef<AbortController | null>(null)

  const runPlan = useCallback(async (request: PlanRequest) => {
    inflight.current?.abort()
    const controller = new AbortController()
    inflight.current = controller
    setPlanning(true)
    setPlanError(null)
    setFocus(null)

    let result: PlanResponse
    try {
      result = await planRoutes(request, controller.signal)
    } catch (e) {
      if (!controller.signal.aborted) {
        setPlanError(message(e))
        setPlanning(false)
      }
      return
    }
    setPlan(result)
    setSelectedId(result.recommended_id)
    setHour(0)
    setPlanning(false)

    // The heatmap is a separate, slower request so routes appear immediately.
    setHeatmap(null)
    setHeatStatus('loading')
    try {
      const routes = result.routes.map((r) => r.geometry)
      const data = await fetchHeatmap(routes, result.departure, result.load_lbs, controller.signal)
      setHeatmap(data)
      setHeatStatus('ready')
    } catch (e) {
      if (!controller.signal.aborted) {
        setHeatError(message(e))
        setHeatStatus('error')
      }
    }
  }, [])

  const selectRoute = useCallback((id: string) => {
    setSelectedId(id)
    setFocus((f) => (f && f.routeId !== id ? null : f))
  }, [])

  const selectedRoute = plan?.routes.find((r) => r.id === selectedId)

  // The sidebar does not depend on the slider hour; memoising it keeps
  // scrubbing/animation work limited to the map.
  const sidebar = useMemo(
    () => (
      <aside className="sidebar">
        <header className="brand">
          <div className="logo" aria-hidden="true">
            <svg viewBox="0 0 32 32"><path d="M6 20h13V10H6zM19 14h4l3 3v3h-7z" fill="currentColor" /><circle cx="10" cy="22" r="2.4" fill="#f97316" /><circle cx="22" cy="22" r="2.4" fill="#f97316" /></svg>
          </div>
          <div>
            <h1>Weather-Aware Truck Routing</h1>
            <p>Safest route by forecast at each checkpoint ETA, load and drive time.</p>
          </div>
        </header>
        <PlanForm loading={planning} onSubmit={runPlan} />
        {planError && <div className="error" role="alert">{planError}</div>}
        {planning && (
          <div className="loading" role="status">
            <span className="spinner" /> Building truck routes and sampling the forecast at each checkpoint…
          </div>
        )}
        {plan && (
          <div className={`results ${planning ? 'stale' : ''}`}>
            <Recommendation plan={plan} />
            <div className="route-list">
              {plan.routes.map((route) => (
                <RouteCard key={route.id} route={route} selected={route.id === selectedId} onSelect={() => selectRoute(route.id)} />
              ))}
            </div>
            {selectedRoute && <CheckpointList route={selectedRoute} focus={focus} onFocus={setFocus} />}
            <p className="footnote">Times shown in {timeZoneName()}. Routing: Valhalla truck profile (OSM). Weather: Open-Meteo hourly forecast.</p>
          </div>
        )}
      </aside>
    ),
    [plan, planning, planError, selectedId, selectedRoute, focus, runPlan, selectRoute],
  )

  return (
    <div className="app">
      {sidebar}
      <main className="map-wrap">
        <MapView
          plan={plan}
          selectedId={selectedId}
          onSelectRoute={selectRoute}
          heatmap={heatmap}
          showHeatmap={showHeatmap}
          hour={hour}
          focus={focus}
          onFocus={setFocus}
        />
        {plan ? (
          <TimeSlider
            departure={plan.departure}
            heatmap={heatmap}
            hour={hour}
            onHour={setHour}
            status={heatStatus}
            error={heatError}
            showHeatmap={showHeatmap}
            onToggleHeatmap={setShowHeatmap}
          />
        ) : (
          <div className="map-hint">Enter an origin, destination, departure time and load to compare three truck routes.</div>
        )}
      </main>
    </div>
  )
}
