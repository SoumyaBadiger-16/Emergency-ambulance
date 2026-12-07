import { useState } from 'react'
import useSWR from 'swr'
import { api } from '../api'
import './DecisionConsole.css'

const CATEGORY_FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'AI', label: 'AI' },
  { id: 'simulation', label: 'Simulation' },
  { id: 'networking', label: 'Networking' },
  { id: 'validation', label: 'Validation' },
  { id: 'system', label: 'System' },
]

function formatTime(iso: string) {
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
}

export function DecisionConsole() {
  const [category, setCategory] = useState('all')
  const { data, error, isLoading } = useSWR(
    `system-events:${category}`,
    () => api.systemEvents(category),
    { refreshInterval: 2000, keepPreviousData: true },
  )
  const events = [...(data?.items ?? [])].reverse()

  return (
    <section className="panel decision-console" aria-labelledby="decision-console-title">
      <header className="decision-console-header">
        <div>
          <h2 id="decision-console-title">Decision console</h2>
          <p>Persisted backend events, oldest first. Refreshes every 2 seconds. Nothing is generated client-side.</p>
        </div>
        <span className="decision-count">{events.length} shown</span>
      </header>
      <div className="decision-filters" role="group" aria-label="Filter events by category">
        {CATEGORY_FILTERS.map((filter) => (
          <button
            key={filter.id}
            type="button"
            aria-pressed={category === filter.id}
            className={category === filter.id ? 'active' : undefined}
            onClick={() => setCategory(filter.id)}
          >
            {filter.label}
          </button>
        ))}
      </div>
      <ol className="decision-log" role="log" aria-live="polite" aria-label="Backend events">
        {events.map((event) => (
          <li key={event.id} className={`decision-event category-${event.category.toLowerCase()}`}>
            <div className="decision-meta">
              <time dateTime={event.created_at}>{formatTime(event.created_at)}</time>
              <span className="decision-category">{event.category}</span>
              <span>{event.source_module}</span>
              {event.run_id ? <span>run {event.run_id.slice(0, 8)}</span> : null}
            </div>
            <p>{event.explanation}</p>
            <details>
              <summary>Evidence</summary>
              <pre>{JSON.stringify(event.evidence, null, 2)}</pre>
            </details>
          </li>
        ))}
      </ol>
      {error ? <p className="decision-status error" role="alert">Event feed unavailable: {error instanceof Error ? error.message : 'request failed'}</p> : null}
      {!error && !isLoading && !events.length ? <p className="decision-status">No persisted events for this category yet.</p> : null}
    </section>
  )
}
