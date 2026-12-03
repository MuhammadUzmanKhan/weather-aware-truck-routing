import type { LngLat, RouteOption } from '../types'

/** Truck position `seconds` after departure, interpolated along the route line. */
export function positionAt(route: RouteOption, seconds: number): LngLat {
  const { geometry, times_s: times } = route
  if (seconds <= 0) return geometry[0]
  if (seconds >= times[times.length - 1]) return geometry[geometry.length - 1]
  let lo = 0
  let hi = times.length - 1
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1
    if (times[mid] <= seconds) lo = mid
    else hi = mid
  }
  const span = times[hi] - times[lo]
  const f = span > 0 ? (seconds - times[lo]) / span : 0
  const [x0, y0] = geometry[lo]
  const [x1, y1] = geometry[hi]
  return [x0 + (x1 - x0) * f, y0 + (y1 - y0) * f]
}

export function boundsOf(lines: LngLat[][]): [LngLat, LngLat] {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
  for (const line of lines) {
    for (const [x, y] of line) {
      if (x < minX) minX = x
      if (y < minY) minY = y
      if (x > maxX) maxX = x
      if (y > maxY) maxY = y
    }
  }
  return [[minX, minY], [maxX, maxY]]
}
