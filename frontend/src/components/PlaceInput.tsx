import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { geocode } from '../api'
import type { Place } from '../types'

export interface PlaceValue {
  text: string
  place: Place | null // set once the user picks a suggestion
}

interface Props {
  label: string
  placeholder: string
  value: PlaceValue
  onChange: (value: PlaceValue) => void
}

/** Text input with debounced geocoding suggestions (keyboard accessible). */
export default function PlaceInput({ label, placeholder, value, onChange }: Props) {
  const [suggestions, setSuggestions] = useState<Place[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const listId = useId()
  const skipNextLookup = useRef(false)

  useEffect(() => {
    if (skipNextLookup.current || value.place || value.text.trim().length < 3) {
      skipNextLookup.current = false
      setSuggestions([])
      return
    }
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      geocode(value.text, controller.signal)
        .then((results) => {
          setSuggestions(results)
          setActive(-1)
        })
        .catch(() => setSuggestions([]))
    }, 250)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [value.text, value.place])

  const choose = (place: Place) => {
    skipNextLookup.current = true
    onChange({ text: place.label, place })
    setOpen(false)
  }

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (!open || !suggestions.length) return
    if (e.key === 'ArrowDown') setActive((i) => Math.min(i + 1, suggestions.length - 1))
    else if (e.key === 'ArrowUp') setActive((i) => Math.max(i - 1, 0))
    else if (e.key === 'Enter' && active >= 0) choose(suggestions[active])
    else if (e.key === 'Escape') setOpen(false)
    else return
    e.preventDefault()
  }

  return (
    <label className="field place-field">
      <span>{label}</span>
      <input
        type="text"
        value={value.text}
        placeholder={placeholder}
        autoComplete="off"
        role="combobox"
        aria-expanded={open && suggestions.length > 0}
        aria-controls={listId}
        onChange={(e) => {
          onChange({ text: e.target.value, place: null })
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        onKeyDown={onKeyDown}
        required
      />
      {open && suggestions.length > 0 && (
        <ul className="suggestions" id={listId} role="listbox">
          {suggestions.map((s, i) => (
            <li
              key={`${s.lat},${s.lon}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? 'active' : ''}
              onMouseDown={(e) => {
                e.preventDefault()
                choose(s)
              }}
            >
              {s.label}
            </li>
          ))}
        </ul>
      )}
    </label>
  )
}
