import type { PlanResponse } from '../types'

export default function Recommendation({ plan }: { plan: PlanResponse }) {
  const { recommendation } = plan
  return (
    <section className="recommendation" aria-live="polite">
      <div className="rec-label">Recommended</div>
      <div className="rec-headline">{recommendation.headline}</div>
      {recommendation.advisories.map((a) => (
        <div key={a} className="advisory">{a}</div>
      ))}
      {recommendation.reasons.length > 0 && (
        <ul className="rec-reasons">
          {recommendation.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
      <div className="rec-rule">
        Ranked by fewest No Travel → Severe → High miles, then lowest average risk, then shortest time.
      </div>
    </section>
  )
}
