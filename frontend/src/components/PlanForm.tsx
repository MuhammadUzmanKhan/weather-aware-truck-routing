import { useState, type FormEvent } from 'react'
import { nextHour, toLocalInputValue } from '../lib/format'
import type { PlanRequest } from '../types'
import PlaceInput, { type PlaceValue } from './PlaceInput'

const INTERVALS = [10, 25, 50] as const

const EXAMPLES: { label: string; origin: string; destination: string }[] = [
  { label: 'Chicago → Dallas', origin: 'Chicago, Illinois', destination: 'Dallas, Texas' },
  { label: 'Denver → Salt Lake City', origin: 'Denver, Colorado', destination: 'Salt Lake City, Utah' },
  { label: 'Seattle → Boise', origin: 'Seattle, Washington', destination: 'Boise, Idaho' },
]

const toPlace = (v: PlaceValue) => (v.place ? { ...v.place } : { label: v.text.trim() })

interface Props {
  loading: boolean
  onSubmit: (request: PlanRequest) => void
}

export default function PlanForm({ loading, onSubmit }: Props) {
  const [origin, setOrigin] = useState<PlaceValue>({ text: '', place: null })
  const [destination, setDestination] = useState<PlaceValue>({ text: '', place: null })
  const [departure, setDeparture] = useState(() => toLocalInputValue(nextHour()))
  const [load, setLoad] = useState('35000')
  const [interval, setIntervalMiles] = useState<(typeof INTERVALS)[number]>(25)
  // Bounds of the departure picker: now .. +7 days (the forecast range the API accepts).
  const [range] = useState(() => {
    const now = Date.now()
    return { min: toLocalInputValue(new Date(now)), max: toLocalInputValue(new Date(now + 7 * 24 * 3600 * 1000)) }
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    onSubmit({
      origin: toPlace(origin),
      destination: toPlace(destination),
      departure: new Date(departure).toISOString(),
      load_lbs: Number(load),
      interval_miles: interval,
    })
  }


  return (
    <form className="plan-form" onSubmit={submit}>
      <PlaceInput label="Origin" placeholder="City or address" value={origin} onChange={setOrigin} />
      <PlaceInput label="Destination" placeholder="City or address" value={destination} onChange={setDestination} />
      <div className="row">
        <label className="field">
          <span>Departure</span>
          <input
            type="datetime-local"
            value={departure}
            min={range.min}
            max={range.max}
            onChange={(e) => setDeparture(e.target.value)}
            required
          />
        </label>
        <label className="field load-field">
          <span>Load (lb)</span>
          <input type="number" min={0} max={80000} step={500} value={load} onChange={(e) => setLoad(e.target.value)} required />
        </label>
      </div>
      <div className="field">
        <span>Weather checkpoint every</span>
        <div className="segmented" role="radiogroup" aria-label="Checkpoint interval">
          {INTERVALS.map((miles) => (
            <button
              key={miles}
              type="button"
              role="radio"
              aria-checked={interval === miles}
              className={interval === miles ? 'on' : ''}
              onClick={() => setIntervalMiles(miles)}
            >
              {miles} mi
            </button>
          ))}
        </div>
      </div>
      <button className="primary" type="submit" disabled={loading}>
        {loading ? 'Planning…' : 'Plan routes'}
      </button>
      <div className="examples">
        <span>Try:</span>
        {EXAMPLES.map((ex) => (
          <button
            key={ex.label}
            type="button"
            className="link"
            onClick={() => {
              setOrigin({ text: ex.origin, place: null })
              setDestination({ text: ex.destination, place: null })
            }}
          >
            {ex.label}
          </button>
        ))}
      </div>
    </form>
  )
}
