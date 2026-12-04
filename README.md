# Weather-Aware Truck Routing

A React + Django app that helps a truck driver pick the safest route between two places. It weighs the forecast weather the truck will meet at each checkpoint, the load weight and the travel time.

**Live demo:** https://weather-aware-truck-routing-spnr.vercel.app · 
**Walkthrough (Loom):** https://www.loom.com/share/4b6b433abbde46d28f5a483436c3a635

![screenshot](docs/screenshot.png)

## What it does

1. The driver enters an origin, a destination, a departure time, the load weight and a checkpoint interval (10, 25 or 50 miles).
2. The backend gets **three truck route options** from a routing API.
3. Along each route it places a checkpoint every N miles, computes the **truck's ETA at each checkpoint**, and reads the hourly forecast **for that place at that time**.
4. Each checkpoint is classified with the **risk and load rules** below. Each route then gets miles per risk level, an average risk and a worst level.
5. The app **recommends** a route, says why it beat the others, and draws all routes, checkpoints, risk levels, ETAs and summaries on the map.
6. A **weather-risk heatmap** covers the trip corridor. A **0–48 h slider** (with play) scrubs through the forecast, and a marker shows where each truck would be at that hour.

## Logic

### Routing (`backend/planner/services/routing.py`)
- **Primary:** [Valhalla](https://valhalla.github.io/valhalla/) public server with `truck` costing. Speeds and road restrictions are truck-specific, and gross weight (load + 35,000 lb tare) is passed in, so weight-restricted roads are avoided. It asks for 2 alternates.
- **Topping up to 3:** engines often return fewer alternatives on short trips. The app then blocks a small patch of the fastest route (at 50%, 30% and 70% of its length) and asks again, so the engine picks the next-best real road. Candidates that are more than 85% on an existing option, or more than 1.6× slower than the fastest, are dropped.
- **Fallback:** if Valhalla is down, the app uses OSRM (car profile capped at 65 mph to approximate a truck), adding via-point detours.
- Each route keeps per-vertex cumulative distance and time. Valhalla maneuver times are spread over their shape points by distance, so the ETA at any mile is interpolated from the engine's own speed model.

### Checkpoints and ETAs (`services/planner.py`)
- Checkpoints sit at mile 0, every N miles, and at the destination.
- `ETA = departure + route.time_at(distance)`.
- Each checkpoint represents the road halfway to its neighbours. These spans add up exactly to the route length and are used for the "miles per risk level" figures.

### Weather (`services/weather.py`)
- [Open-Meteo](https://open-meteo.com/) hourly forecast (no key): wind speed and gusts (mph), rain + showers (in/hr), snowfall (in/hr), temperature.
- **Value at the ETA:** wind is linearly interpolated between hours. Precipitation uses the hour that contains the ETA (Open-Meteo stamps accumulations at the end of the hour).
- Points are snapped to a 0.05° grid (~3.5 mi, finer than the forecast models), deduplicated across routes, sent many locations per request on parallel threads, and cached for 30 min.

### Risk rules (`services/risk.py`)

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (sustained) | <25 mph | 25–34 | 35–44 | 45–54 | ≥55 |
| Rain | <0.10 in/hr | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | >1.00 |
| Snow | <0.5 in/hr | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | >3.0 |

Load rules: ≥55 mph is No Travel for any load. 45–54 mph with a load over 30,000 lb is **No Travel**. 35–44 mph with a load over 40,000 lb is **Severe**.

A checkpoint's level is the worst of wind (after the load rules), rain and snow. The popup names the condition that set it, e.g. *"Wind 47 mph (45-54 mph wind with load > 30,000 lb)"*.

**Boundary choices** (the spec's ranges share endpoints):
- A value exactly on a shared boundary goes to the **higher** band (0.25 in/hr rain is High), the conservative choice.
- "No Travel" for rain and snow is strictly greater than (1.00 in/hr rain is Severe), as written.
- Wind bands are half-open (34.9 mph is Moderate).
- Load thresholds are strictly greater than (exactly 30,000 lb does not trigger).

### Recommendation
Routes are compared in this order (the first difference decides):
1. fewest **No Travel** miles (stricter than Severe, so it comes first)
2. fewest **Severe** miles
3. fewest **High** miles
4. lowest **average risk** (distance-weighted level, 0–4, compared to 2 decimals)
5. shortest **travel time**

The UI explains each decision, e.g. *"Route A has more Severe miles (25 vs 0)"* or *"Route C has equal weather risk but is 71 min slower"*. If even the best route has No Travel or Severe miles, a warning suggests changing the departure time with the slider.

### Heatmap (`services/heatmap.py`, `frontend/src/lib/mapData.ts`)
- A regular grid over the routes' bounding box is kept only within the corridor (±40–100 km of any route). Spacing is tuned to stay at or under 220 forecast points.
- Each point gets a continuous 0–4 risk score per hour for hours 0–48 after departure. It uses the same thresholds, linearly interpolated between them, and the load rules act as floors.
- **Performance:** all 49 hourly weights are sent once as feature properties `w0…w48`. Moving the slider only changes the layer's `heatmap-weight` expression (blending the two nearest hours for fractional positions), so no data goes back to the GPU while scrubbing or animating. The kernel radius scales with zoom to track the grid spacing, so density means the same thing at every zoom level.
- The heatmap loads in a separate request, so the routes appear first.

## Architecture

```
backend/                      Django 5.2 + DRF (stateless, no DB)
  config/                     settings, urls, wsgi
  planner/
    views.py                  /api/plan, /api/heatmap, /api/geocode, /api/health, SPA fallback
    serializers.py            request validation
    services/
      routing.py              Valhalla / OSRM providers, alternatives, Route model
      weather.py              Open-Meteo batching, caching, value-at-ETA
      risk.py                 risk + load rules, continuous heat score
      planner.py              checkpoints, stats, ranking, explanations, JSON
      heatmap.py              corridor grid + hourly weights
      geocoding.py            Photon place search
      geo.py                  haversine, polyline decode, RDP simplification
    tests/                    42 unit + API tests (network mocked)
frontend/                     React 19 + TypeScript + Vite + MapLibre GL
  src/App.tsx                 state + data flow
  src/components/             MapView, PlanForm, PlaceInput, RouteCard, CheckpointList, Recommendation, TimeSlider
  src/lib/                    GeoJSON/expression builders, risk colours, formatting
api/index.py, vercel.json    Vercel: Django as a serverless function, SPA on the CDN
Dockerfile                    builds the SPA, serves it + API from one gunicorn process
render.yaml                   one-click Render deploy
```

### API

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/geocode?q=` | text | up to 5 places |
| POST | `/api/plan` | `origin`, `destination` (`{label}` or `{label,lat,lon}`), `departure` (ISO), `load_lbs`, `interval_miles` (10/25/50) | 3 routes with geometry, per-vertex times, risk segments, checkpoints (ETA, weather, risk), stats, recommendation |
| POST | `/api/heatmap` | `routes` ([[lon,lat],…] ×≤3), `departure`, `load_lbs` | grid points, 49 hourly weights each |

## Run locally

Requirements: Python 3.10+ (3.12 recommended), Node 20+.

```bash
# API
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DJANGO_DEBUG=true              # secure defaults otherwise: debug off, secret key required
python manage.py runserver            # http://127.0.0.1:8000

# UI (second terminal)
cd frontend
npm install
npm run dev                           # http://localhost:5173 (proxies /api to :8000)
```

Tests and checks:

```bash
cd backend && DJANGO_DEBUG=true python manage.py test planner
cd frontend && npm run lint && npm run build
```

No API keys are needed. Optional environment variables: `OPEN_METEO_API_KEY` (commercial tier), `VALHALLA_URL`, `OSRM_URL`, `PHOTON_URL`, `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` (if the UI is hosted separately; then build it with `VITE_API_BASE=https://api-host`).

## Deploy

- **Vercel:** import the GitHub repo (Framework preset: Other; `vercel.json` configures everything) and add the environment variable `DJANGO_SECRET_KEY`. Hostnames are picked up from Vercel's system variables; for a custom domain also set `DJANGO_ALLOWED_HOSTS`. Optionally set `REDIS_URL` (e.g. Upstash) to share rate limits and the forecast cache across serverless instances. The React build is served from Vercel's CDN, and the Django API runs as a Python serverless function (`api/index.py`) behind `/api/*`.

Or run one container that serves both the API and the built SPA:

- **Render:** New → Blueprint → select this repo (`render.yaml`). It sets a random `DJANGO_SECRET_KEY` and turns debug off.
- **Any Docker host:**
  ```bash
  docker build -t truck-routing .
  docker run -p 8000:8000 -e DJANGO_SECRET_KEY=change-me -e DJANGO_ALLOWED_HOSTS='*' truck-routing
  ```

## Assumptions and limitations

- **Wind** uses sustained 10 m wind speed for the thresholds. Gusts are shown but not scored, since the spec's bands read as sustained wind.
- **Snow** uses snowfall depth per hour (in/hr), matching the spec's units. Rain is rain plus convective showers.
- **ETAs** use the routing engine's truck drive times with no rest or hours-of-service stops. The trip must finish within the forecast range, so departure is limited to the next 7 days.
- **Free public APIs:** Valhalla, OSRM and Photon are community servers. Open-Meteo's free tier allows about 600 location-lookups per minute, and one plan uses roughly 100–400 of them (fewer when cached). Under heavy use the API returns a clear "retry in a minute" message. For production you would self-host Valhalla and use a paid weather key.
- **Input hardening:** all numeric inputs must be finite and in range, heatmap corridors are capped in size, and the grid search has hard limits on points and memory. Upstream failures are logged server-side by type only (no URLs, keys or search text) and the client only sees a generic message.
- Routes are US/Canada-oriented in the examples but work anywhere the routing data covers.
