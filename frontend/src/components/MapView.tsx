import {
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  Popup,
  ScaleControl,
  setWorkerUrl,
  type GeoJSONSource,
  type MapMouseEvent,
} from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  EMPTY_FC,
  HEAT_COLOR,
  checkpointKey,
  checkpointPopupHtml,
  checkpointsData,
  heatData,
  heatRadiusExpression,
  heatWeightExpression,
  riskData,
  routesData,
} from '../lib/mapData'
import { RISK_COLOR_EXPRESSION, ROUTE_COLORS } from '../lib/risk'
import { boundsOf, positionAt } from '../lib/route'
import type { CheckpointRef, HeatmapResponse, PlanResponse } from '../types'

// MapLibre locates its worker relative to its own module, which bundling
// breaks; point it at the worker file Vite emits as an asset.
setWorkerUrl(workerUrl)

const STYLE_URL = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json'

interface Props {
  plan: PlanResponse | null
  selectedId: string | null
  onSelectRoute: (id: string) => void
  heatmap: HeatmapResponse | null
  showHeatmap: boolean
  hour: number
  focus: CheckpointRef | null
  onFocus: (ref: CheckpointRef | null) => void
}

export default function MapView(props: Props) {
  const { plan, selectedId, heatmap, showHeatmap, hour, focus } = props
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const popupRef = useRef<Popup | null>(null)
  const truckMarkers = useRef<Record<string, Marker>>({})
  const endpointMarkers = useRef<Marker[]>([])
  const [ready, setReady] = useState(false)

  // Map event handlers are bound once; read the latest props through a ref.
  const latest = useRef(props)
  useEffect(() => {
    latest.current = props
  })

  // Create the map once ------------------------------------------------------
  useEffect(() => {
    const map = new MapLibreMap({
      container: containerRef.current!,
      style: STYLE_URL,
      center: [-96, 38.5],
      zoom: 3.6,
      attributionControl: { compact: true },
      fadeDuration: 0,
    })
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-right')
    popupRef.current = new Popup({ closeButton: false, closeOnClick: false, maxWidth: '280px', offset: 10 })

    map.on('load', () => {
      const firstLabel = map.getStyle().layers.find((l) => l.type === 'symbol')?.id
      for (const id of ['heat', 'routes', 'risk', 'checkpoints']) {
        map.addSource(id, { type: 'geojson', data: EMPTY_FC })
      }
      map.addLayer(
        {
          id: 'heat',
          type: 'heatmap',
          source: 'heat',
          paint: {
            'heatmap-weight': ['get', 'w0'],
            'heatmap-intensity': 0.9,
            'heatmap-color': HEAT_COLOR,
            'heatmap-opacity': ['interpolate', ['linear'], ['zoom'], 10, 0.85, 13, 0],
          },
        },
        firstLabel, // keep place labels readable above the heatmap
      )
      const round = { 'line-join': 'round', 'line-cap': 'round' } as const
      map.addLayer({ id: 'routes-casing', type: 'line', source: 'routes', filter: ['!', ['get', 'selected']], layout: round, paint: { 'line-color': '#ffffff', 'line-width': 7 } })
      map.addLayer({ id: 'routes-line', type: 'line', source: 'routes', filter: ['!', ['get', 'selected']], layout: round, paint: { 'line-color': '#475569', 'line-width': 4, 'line-opacity': 0.8 } })
      map.addLayer({ id: 'risk-casing', type: 'line', source: 'risk', layout: round, paint: { 'line-color': '#0f172a', 'line-width': 10 } })
      map.addLayer({ id: 'risk-line', type: 'line', source: 'risk', layout: round, paint: { 'line-color': RISK_COLOR_EXPRESSION, 'line-width': 6 } })
      map.addLayer({ id: 'routes-hit', type: 'line', source: 'routes', paint: { 'line-color': '#000', 'line-opacity': 0, 'line-width': 18 } })
      map.addLayer({
        id: 'checkpoints',
        type: 'circle',
        source: 'checkpoints',
        paint: {
          'circle-color': RISK_COLOR_EXPRESSION,
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, ['case', ['get', 'selected'], 4, 2.5], 10, ['case', ['get', 'selected'], 8, 5]],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': ['case', ['get', 'selected'], 1.5, 1],
          'circle-opacity': ['case', ['get', 'selected'], 1, 0.7],
          'circle-stroke-opacity': ['case', ['get', 'selected'], 1, 0.7],
        },
      })
      map.addLayer({
        id: 'checkpoint-focus',
        type: 'circle',
        source: 'checkpoints',
        filter: ['==', ['get', 'key'], ''],
        paint: { 'circle-radius': 13, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#0f172a', 'circle-stroke-width': 2.5 },
      })
      setReady(true)
    })

    const showCheckpoint = (routeId: string, index: number) => {
      const route = latest.current.plan?.routes.find((r) => r.id === routeId)
      const cp = route?.checkpoints[index]
      if (!route || !cp) return false
      popupRef.current!.setLngLat([cp.lon, cp.lat]).setHTML(checkpointPopupHtml(route, cp)).addTo(map)
      return true
    }
    const restoreFocusPopup = () => {
      const f = latest.current.focus
      if (!f || !showCheckpoint(f.routeId, f.index)) popupRef.current!.remove()
    }

    map.on('mousemove', 'checkpoints', (e) => {
      map.getCanvas().style.cursor = 'pointer'
      const p = e.features?.[0]?.properties
      if (p) showCheckpoint(p.route as string, p.index as number)
    })
    map.on('mouseleave', 'checkpoints', () => {
      map.getCanvas().style.cursor = ''
      restoreFocusPopup()
    })
    map.on('mouseenter', 'routes-hit', () => (map.getCanvas().style.cursor = 'pointer'))
    map.on('mouseleave', 'routes-hit', () => (map.getCanvas().style.cursor = ''))
    map.on('click', (e: MapMouseEvent) => {
      if (!map.getLayer('checkpoints')) return // style still loading
      const [hit] = map.queryRenderedFeatures(e.point, { layers: ['checkpoints', 'routes-hit'] })
      if (!hit) return latest.current.onFocus(null)
      const p = hit.properties
      if (hit.layer.id === 'checkpoints') {
        latest.current.onSelectRoute(p.route as string)
        latest.current.onFocus({ routeId: p.route as string, index: p.index as number })
      } else {
        latest.current.onSelectRoute(p.id as string)
      }
    })

    mapRef.current = map
    return () => {
      map.remove()
      mapRef.current = null
      setReady(false)
    }
  }, [])

  const source = (id: string) => mapRef.current?.getSource(id) as GeoJSONSource | undefined
  const selectedRoute = plan?.routes.find((r) => r.id === selectedId)

  // Routes, risk colouring and checkpoints ---------------------------------
  useEffect(() => {
    if (!ready) return
    source('routes')?.setData(routesData(plan, selectedId))
    source('risk')?.setData(riskData(selectedRoute))
    source('checkpoints')?.setData(checkpointsData(plan, selectedId))
  }, [ready, plan, selectedId, selectedRoute])

  // Fit to a new plan and place start/end markers ---------------------------
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    endpointMarkers.current.forEach((m) => m.remove())
    endpointMarkers.current = []
    if (!plan) return
    const [sw, ne] = boundsOf(plan.routes.map((r) => r.geometry))
    map.fitBounds(new LngLatBounds(sw, ne), { padding: { top: 60, bottom: 140, left: 60, right: 60 }, duration: 800 })
    const endpoint = (cls: string, title: string, lngLat: [number, number]) => {
      const el = document.createElement('div')
      el.className = `endpoint ${cls}`
      el.title = title
      return new Marker({ element: el }).setLngLat(lngLat).addTo(map)
    }
    endpointMarkers.current = [
      endpoint('origin', `Origin: ${plan.origin.label}`, [plan.origin.lon, plan.origin.lat]),
      endpoint('destination', `Destination: ${plan.destination.label}`, [plan.destination.lon, plan.destination.lat]),
    ]
  }, [ready, plan])

  // Heatmap data, radius and visibility ------------------------------------
  const heatFC = useMemo(() => heatData(heatmap), [heatmap])
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    source('heat')?.setData(heatFC)
    if (heatmap) map.setPaintProperty('heat', 'heatmap-radius', heatRadiusExpression(heatmap))
  }, [ready, heatFC, heatmap])

  useEffect(() => {
    if (ready) mapRef.current?.setLayoutProperty('heat', 'visibility', showHeatmap ? 'visible' : 'none')
  }, [ready, showHeatmap])

  // Scrubbing only swaps the weight expression: no data is re-sent to the map.
  useEffect(() => {
    if (ready && heatmap) mapRef.current?.setPaintProperty('heat', 'heatmap-weight', heatWeightExpression(hour, heatmap.hours))
  }, [ready, hour, heatmap])

  // Truck positions at the slider time --------------------------------------
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const markers = truckMarkers.current
    const ids = new Set(plan?.routes.map((r) => r.id) ?? [])
    for (const id of Object.keys(markers)) {
      if (!ids.has(id)) {
        markers[id].remove()
        delete markers[id]
      }
    }
    plan?.routes.forEach((route) => {
      if (!markers[route.id]) {
        const el = document.createElement('div')
        el.className = 'truck'
        el.textContent = route.id
        el.style.background = ROUTE_COLORS[route.id] ?? '#334155'
        markers[route.id] = new Marker({ element: el }).setLngLat(route.geometry[0]).addTo(map)
      }
      const el = markers[route.id].getElement()
      const arrived = hour * 3600 >= route.duration_s
      el.classList.toggle('selected', route.id === selectedId)
      el.classList.toggle('arrived', arrived)
      el.title = `${route.name} ${arrived ? 'has arrived' : `at +${hour.toFixed(1)} h`}`
      markers[route.id].setLngLat(positionAt(route, hour * 3600))
    })
  }, [ready, plan, hour, selectedId])

  // Focused checkpoint (from list or map click) -----------------------------
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    map.setFilter('checkpoint-focus', ['==', ['get', 'key'], focus ? checkpointKey(focus.routeId, focus.index) : ''])
    const route = plan?.routes.find((r) => r.id === focus?.routeId)
    const cp = focus && route?.checkpoints[focus.index]
    if (!route || !cp) {
      popupRef.current?.remove()
      return
    }
    popupRef.current!.setLngLat([cp.lon, cp.lat]).setHTML(checkpointPopupHtml(route, cp)).addTo(map)
    if (!map.getBounds().contains([cp.lon, cp.lat])) map.easeTo({ center: [cp.lon, cp.lat], duration: 600 })
  }, [ready, focus, plan])

  return <div ref={containerRef} className="map" />
}
