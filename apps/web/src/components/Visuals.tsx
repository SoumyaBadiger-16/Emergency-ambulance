import { Snapshot } from '../api'

export function fmt(value: number | null | undefined, digits = 1): string {
  return value == null ? '—' : value.toLocaleString(undefined, { maximumFractionDigits: digits })
}

export function QueueChart({
  rows,
  splitAtRatio,
  height = 205,
}: {
  rows: Snapshot[]
  splitAtRatio?: number
  height?: number
}) {
  const data = rows.filter((_, i) => i % Math.max(1, Math.floor(rows.length / 90)) === 0)
  if (!data.length) {
    return <div className="chart-empty">Run or select a simulation to render measured queue samples.</div>
  }
  const max = Math.max(1, ...data.map((row) => row.queue_count))
  const coords = data.map((row, i) => ({
    x: (i / Math.max(1, data.length - 1)) * 100,
    y: 92 - (row.queue_count / max) * 78,
  }))
  const linePoints = coords.map((c) => `${c.x.toFixed(2)},${c.y.toFixed(2)}`).join(' ')
  const areaPoints = `0,92 ${linePoints} 100,92`
  const splitX = splitAtRatio != null ? splitAtRatio * 100 : null

  return (
    <div className="chart-wrap" style={{ height }}>
      <div className="chart-y">
        <span>{max}</span>
        <span>{Math.round(max / 2)}</span>
        <span>0</span>
      </div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="Measured queue length over virtual time">
        <defs>
          <linearGradient id="queueAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#5bd3e8" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#5bd3e8" stopOpacity="0.01" />
          </linearGradient>
        </defs>
        <line x1="0" y1="92" x2="100" y2="92" className="axis" />
        <line x1="0" y1="53" x2="100" y2="53" className="grid" />
        <line x1="0" y1="14" x2="100" y2="14" className="grid" />
        <polygon points={areaPoints} fill="url(#queueAreaGrad)" />
        <polyline points={linePoints} className="line" vectorEffect="non-scaling-stroke" />
        {splitX !== null && (
          <line x1={splitX} y1="6" x2={splitX} y2="92" stroke="#efa94a" strokeWidth="0.7" strokeDasharray="2 2" />
        )}
      </svg>
      <div className="chart-x">
        <span>0 s</span>
        {splitX !== null && <span className="split-label">70% train / 30% chronological test</span>}
        <span>{data.at(-1)?.sim_time_s.toLocaleString()} s virtual time</span>
      </div>
    </div>
  )
}

export function BarCompareChart({
  items,
  unit,
}: {
  items: { label: string; value: number; color: string; sub?: string }[]
  unit: string
}) {
  const max = Math.max(0.001, ...items.map((item) => item.value))
  return (
    <div className="bar-compare">
      {items.map((item) => {
        const pct = Math.max(4, Math.min(100, (item.value / max) * 100))
        return (
          <div className="bar-row" key={item.label}>
            <div className="bar-head">
              <span>{item.label}</span>
              <b>
                {fmt(item.value, 2)} {unit}
                {item.sub ? <small> · {item.sub}</small> : null}
              </b>
            </div>
            <div className="bar-track">
              <div className="bar-fill" style={{ width: `${pct}%`, background: item.color }} />
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function RadialRing({
  label,
  value,
  max,
  centerText,
  color = '#38c996',
  sub,
}: {
  label: string
  value: number
  max: number
  centerText: string
  color?: string
  sub?: string
}) {
  const ratio = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0
  const r = 30
  const circ = 2 * Math.PI * r
  const offset = circ * (1 - ratio)
  return (
    <div className="radial-card panel">
      <svg viewBox="0 0 80 80" className="radial-svg" aria-label={label}>
        <circle cx="40" cy="40" r={r} className="radial-track" />
        <circle
          cx="40"
          cy="40"
          r={r}
          className="radial-arc"
          style={{ stroke: color, strokeDasharray: circ, strokeDashoffset: offset }}
        />
        <text x="40" y="43" textAnchor="middle" className="radial-text">
          {centerText}
        </text>
      </svg>
      <div className="radial-meta">
        <b>{label}</b>
        {sub && <small>{sub}</small>}
      </div>
    </div>
  )
}

export function TacticalNetworkMap({
  phase,
  queueCount,
  corridorActive,
  seed,
}: {
  phase: string
  queueCount: number
  corridorActive: boolean
  seed?: number
}) {
  const isGreen = phase.includes('green')
  const pinColor = isGreen ? '#38c996' : phase.includes('yellow') ? '#efa94a' : '#f06771'
  return (
    <div className="tactical-map">
      <svg viewBox="0 0 640 310" className="tactical-svg" role="img" aria-label="Synthetic Bengaluru corridor schematic map">
        <defs>
          <radialGradient id="mapGlow" cx="50%" cy="50%" r="65%">
            <stop offset="0%" stopColor="#142942" />
            <stop offset="100%" stopColor="#08121f" />
          </radialGradient>
        </defs>
        <rect width="640" height="310" fill="url(#mapGlow)" />
        {/* Stylized dark city blocks (synthetic network geometry, not GIS) */}
        <g fill="#0e1c2e" stroke="#182b41" strokeWidth="1">
          <rect x="34" y="28" width="96" height="64" rx="4" />
          <rect x="165" y="24" width="110" height="72" rx="4" />
          <rect x="320" y="30" width="120" height="64" rx="4" />
          <rect x="480" y="24" width="122" height="70" rx="4" />
          <rect x="40" y="182" width="102" height="86" rx="4" />
          <rect x="176" y="186" width="98" height="82" rx="4" />
          <rect x="326" y="182" width="115" height="86" rx="4" />
          <rect x="478" y="186" width="120" height="82" rx="4" />
        </g>
        {/* Arterial corridor & cross streets */}
        <path d="M 0 142 L 640 142" stroke="#1f354d" strokeWidth="26" />
        <path d="M 0 142 L 640 142" stroke={corridorActive ? '#d98a36' : '#35506d'} strokeWidth="4" strokeDasharray={corridorActive ? '0' : '8 6'} />
        <path d="M 150 0 L 150 310" stroke="#192c41" strokeWidth="16" />
        <path d="M 304 0 L 304 310" stroke="#192c41" strokeWidth="16" />
        <path d="M 462 0 L 462 310" stroke="#192c41" strokeWidth="16" />

        {/* Junction nodes J1, J2, J3 */}
        {[
          { id: 'J1', x: 150, y: 142, sub: 'Entry' },
          { id: 'J2', x: 304, y: 142, sub: 'Mid' },
          { id: 'J3', x: 462, y: 142, sub: 'Exit' },
        ].map((node, idx) => {
          const activeColor = idx === 0 ? pinColor : corridorActive ? '#38c996' : '#5bd3e8'
          return (
            <g key={node.id} transform={`translate(${node.x}, ${node.y})`}>
              <circle r="22" fill={activeColor} fillOpacity="0.12" />
              <circle r="13" fill="#0b1826" stroke={activeColor} strokeWidth="2" />
              <circle r="4.5" fill={activeColor} />
              <text y="-20" textAnchor="middle" fill="#dce6f1" fontSize="11" fontWeight="600">
                {node.id}
              </text>
              <text y="28" textAnchor="middle" fill="#778ca3" fontSize="9">
                {node.sub}
              </text>
            </g>
          )
        })}

        {/* Road labels */}
        <rect x="206" y="131" width="52" height="18" rx="3" fill="#0d1c2b" stroke="#2c435a" />
        <text x="232" y="143" textAnchor="middle" fill="#a7bfd4" fontSize="9" fontWeight="600">
          SYN-CORR
        </text>
      </svg>
      <div className="map-float-card">
        <div className="map-float-title">SYNTHETIC CORRIDOR · SEED {seed ?? '—'}</div>
        <div className="map-float-grid">
          <div>
            <b>{queueCount}</b>
            <small>Current queue</small>
          </div>
          <div>
            <b style={{ color: pinColor }}>{phase}</b>
            <small>Active phase</small>
          </div>
          <div>
            <b>{corridorActive ? '3 / 3' : '1 / 3'}</b>
            <small>Junctions active</small>
          </div>
        </div>
      </div>
      <div className="map-caption">SYNTHETIC TOPOLOGY · NOT REAL-WORLD GIS OR LIVE CONTROLLERS</div>
    </div>
  )
}

export function IsometricIntersection({ snapshot }: { snapshot?: Snapshot }) {
  const phase = snapshot?.phase ?? 'green'
  const queue = snapshot?.queue_count ?? 0
  const isGreen = phase.includes('green')
  const isYellow = phase.includes('yellow')
  const coneColor = isGreen ? '#38c996' : isYellow ? '#efa94a' : '#f06771'
  const crossColor = isGreen ? '#f06771' : '#38c996'
  const visibleMarkers = Math.min(12, Math.max(0, Math.ceil(queue / 8)))

  return (
    <div className="iso-canvas">
      <svg viewBox="0 0 640 310" className="iso-svg" role="img" aria-label="Isometric virtual junction view">
        <defs>
          <radialGradient id="isoBg" cx="50%" cy="48%" r="65%">
            <stop offset="0%" stopColor="#122742" />
            <stop offset="100%" stopColor="#07111e" />
          </radialGradient>
          <linearGradient id="coneMain" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={coneColor} stopOpacity="0.45" />
            <stop offset="100%" stopColor={coneColor} stopOpacity="0.02" />
          </linearGradient>
          <linearGradient id="coneCross" x1="0" y1="1" x2="1" y2="0">
            <stop offset="0%" stopColor={crossColor} stopOpacity="0.35" />
            <stop offset="100%" stopColor={crossColor} stopOpacity="0.02" />
          </linearGradient>
        </defs>
        <rect width="640" height="310" fill="url(#isoBg)" />

        {/* Isometric road planes */}
        <polygon points="40,220 520,40 600,85 120,265" fill="#17273a" stroke="#28405a" strokeWidth="1.2" />
        <polygon points="110,45 560,235 485,275 35,85" fill="#17273a" stroke="#28405a" strokeWidth="1.2" />
        {/* Center intersection diamond */}
        <polygon points="245,142 332,109 406,141 319,174" fill="#1f344d" stroke="#37577a" strokeWidth="1.4" />

        {/* Center dashed lane dividers */}
        <line x1="78" y1="242" x2="275" y2="168" stroke="#4f6c8c" strokeWidth="1.5" strokeDasharray="6 6" />
        <line x1="365" y1="134" x2="562" y2="60" stroke="#4f6c8c" strokeWidth="1.5" strokeDasharray="6 6" />
        <line x1="75" y1="66" x2="278" y2="152" stroke="#4f6c8c" strokeWidth="1.5" strokeDasharray="6 6" />
        <line x1="365" y1="189" x2="525" y2="256" stroke="#4f6c8c" strokeWidth="1.5" strokeDasharray="6 6" />

        {/* Crosswalk stripes */}
        {[0, 1, 2, 3, 4].map((i) => (
          <line
            key={`cw-a-${i}`}
            x1={232 + i * 16}
            y1={147 - i * 6}
            x2={244 + i * 16}
            y2={152 - i * 6}
            stroke="#84a4c4"
            strokeWidth="2.5"
            opacity="0.65"
          />
        ))}
        {[0, 1, 2, 3, 4].map((i) => (
          <line
            key={`cw-b-${i}`}
            x1={322 + i * 16}
            y1={179 - i * 6}
            x2={334 + i * 16}
            y2={184 - i * 6}
            stroke="#84a4c4"
            strokeWidth="2.5"
            opacity="0.65"
          />
        ))}

        {/* Signal gantries & directional light cones */}
        <line x1="230" y1="145" x2="230" y2="96" stroke="#5a7b9d" strokeWidth="2.5" />
        <polygon points="230,104 165,172 238,195" fill="url(#coneMain)" />
        <circle cx="230" cy="100" r="5" fill={coneColor} />

        <line x1="406" y1="142" x2="406" y2="94" stroke="#5a7b9d" strokeWidth="2.5" />
        <polygon points="406,102 475,172 396,192" fill="url(#coneCross)" />
        <circle cx="406" cy="98" r="5" fill={crossColor} />

        {/* Virtual vehicle queue blocks proportional to snapshot.queue_count */}
        {Array.from({ length: visibleMarkers }).map((_, idx) => {
          const cx = 222 - idx * 14
          const cy = 178 + idx * 5.2
          return (
            <polygon
              key={idx}
              points={`${cx},${cy} ${cx + 11},${cy - 4} ${cx + 18},${cy - 1} ${cx + 7},${cy + 3}`}
              fill="#5bd3e8"
              opacity={0.9 - idx * 0.04}
            />
          )
        })}
      </svg>
      <div className="iso-hud">
        <span>PHASE <b style={{ color: coneColor }}>{phase.toUpperCase()}</b></span>
        <span>QUEUE <b>{queue} veh</b></span>
        <span>WAIT <b>{fmt(snapshot?.mean_wait_s, 1)} s</b></span>
        <span>TIME <b>{snapshot ? `${snapshot.sim_time_s}s` : '—'}</b></span>
      </div>
      <div className="map-caption">ISOMETRIC DIGITAL TWIN · VISUALS DRIVEN BY STORED SNAPSHOTS</div>
    </div>
  )
}
