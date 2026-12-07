import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { OrbitControls, PerspectiveCamera } from '@react-three/drei'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Mesh, Vector3 } from 'three'
import { Snapshot, VehicleFrame } from '../api'
import './CityTwin3D.css'

type View = 'isometric' | 'top' | 'street' | 'follow'
type Vec3 = [number, number, number]
type Vehicle = VehicleFrame['payload']['vehicles'][number]
type OrbitControlsHandle = { enabled: boolean; target: Vector3; update: () => void }

const CAMERA_PRESETS: Record<'isometric' | 'top' | 'street', { position: Vec3; target: Vec3 }> = {
  isometric: { position: [17, 19, 21], target: [0, 0, 0] },
  top: { position: [0, 30, 0.01], target: [0, 0, 0] },
  street: { position: [-16, 1.8, 6], target: [0, 0.6, -0.5] },
}
const FOLLOW_OFFSET: Vec3 = [-7, 4.2, 6]
const CAMERA_EASE_PER_S = 5
const SETTLE_DISTANCE = 0.02

function toWorld(vehicle: Vehicle, corridor: boolean): Vec3 {
  return corridor ? [vehicle[1] / 5 - 20, 0.28, -1.2] : [vehicle[1] / 8, 0.28, -1.2]
}

function TwinVehicle({ vehicle, previous, corridor, selected, onSelect }: {
  vehicle: Vehicle
  previous?: Vehicle
  corridor: boolean
  selected: boolean
  onSelect: () => void
}) {
  const ref = useRef<Mesh>(null)
  const progress = useRef(1)
  const key = `${vehicle[0]}:${vehicle[1]}`
  const from = toWorld(previous ?? vehicle, corridor)
  const to = toWorld(vehicle, corridor)
  useEffect(() => { progress.current = 0 }, [key])
  useFrame((_, delta) => {
    progress.current = Math.min(1, progress.current + delta / 0.2)
    if (ref.current) ref.current.position.set(
      from[0] + (to[0] - from[0]) * progress.current,
      0.28,
      from[2] + (to[2] - from[2]) * progress.current,
    )
  })
  const color = vehicle[5] === 'ambulance' ? '#ff4d72' : vehicle[4] <= 0.2 ? '#f06771' : vehicle[4] < 4.5 ? '#efa94a' : '#52d8e8'
  const size: [number, number, number] = vehicle[5] === 'ambulance' ? [1.25, 0.62, 0.54] : vehicle[5] === 'bus' ? [1.5, 0.55, 0.55] : [0.85, 0.42, 0.42]
  return <mesh ref={ref} position={to} rotation={[0, corridor ? Math.PI / 2 : 0, 0]} castShadow onClick={(event) => { event.stopPropagation(); onSelect() }}>
    <boxGeometry args={size} /><meshStandardMaterial color={selected ? '#f7c65a' : color} emissive={vehicle[5] === 'ambulance' ? '#b51b42' : '#000000'} emissiveIntensity={vehicle[5] === 'ambulance' ? 1.4 : 0} metalness={0.18} roughness={0.5} />
  </mesh>
}

function CameraRig({ view, followTarget }: { view: View; followTarget: Vec3 | null }) {
  const camera = useThree((state) => state.camera)
  const controls = useThree((state) => state.controls) as unknown as OrbitControlsHandle | null
  const goalPosition = useRef(new Vector3(...CAMERA_PRESETS.isometric.position))
  const goalTarget = useRef(new Vector3(...CAMERA_PRESETS.isometric.target))
  const settling = useRef(true)

  useEffect(() => {
    settling.current = true
    if (view !== 'follow') {
      goalPosition.current.set(...CAMERA_PRESETS[view].position)
      goalTarget.current.set(...CAMERA_PRESETS[view].target)
    }
  }, [view])

  useFrame((_, delta) => {
    if (!controls) return
    const following = view === 'follow' && followTarget !== null
    controls.enabled = !following
    if (following) {
      goalTarget.current.set(...followTarget)
      goalPosition.current.set(
        followTarget[0] + FOLLOW_OFFSET[0],
        followTarget[1] + FOLLOW_OFFSET[1],
        followTarget[2] + FOLLOW_OFFSET[2],
      )
    } else if (!settling.current) {
      return
    }
    const ease = 1 - Math.exp(-delta * CAMERA_EASE_PER_S)
    camera.position.lerp(goalPosition.current, ease)
    controls.target.lerp(goalTarget.current, ease)
    controls.update()
    if (!following && camera.position.distanceTo(goalPosition.current) < SETTLE_DISTANCE) settling.current = false
  })

  return null
}

function City({ snapshot, frame, previousFrame, night, selected, onSelect }: { snapshot?: Snapshot; frame?: VehicleFrame; previousFrame?: VehicleFrame; night: boolean; selected: string; onSelect: (id: string) => void }) {
  const phase = snapshot?.phase ?? 'unavailable'
  const frameVehicles = frame?.payload.vehicles ?? []
  const oldVehicles = new Map((previousFrame?.payload.vehicles ?? []).map((v) => [v[0], v]))
  const isCorridor = frame?.payload.coordinate_system === 'synthetic_corridor_meters'
  const buildings = useMemo(() => Array.from({ length: 28 }, (_, i) => {
    const x = ((i % 7) - 3) * 3.4
    const z = (Math.floor(i / 7) - 1.5) * 3.4
    const height = 0.8 + ((i * 17) % 19) / 10
    return { x: x + (x >= 0 ? 2.7 : -2.7), z: z + (z >= 0 ? 2.7 : -2.7), height, color: i % 5 === 0 ? '#173a42' : '#14253a' }
  }), [])
  return <>
    <color attach="background" args={[night ? '#07111e' : '#b7d1d1']} />
    <fog attach="fog" args={[night ? '#07111e' : '#b7d1d1', 32, 74]} />
    <ambientLight intensity={night ? 0.7 : 1.15} />
    <directionalLight position={[8, 18, 8]} intensity={night ? 1.6 : 2.2} castShadow shadow-mapSize={[1024, 1024]} />
    <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.08, 0]} receiveShadow><planeGeometry args={[100, 100]} /><meshStandardMaterial color={night ? '#0b1b25' : '#71917d'} /></mesh>
    {/* Synthetic city blocks are context. Signals and vehicles come from stored simulator frames. */}
    {buildings.map((b, i) => <mesh key={i} position={[b.x, b.height / 2, b.z]} castShadow receiveShadow>
      <boxGeometry args={[2.5, b.height, 2.5]} /><meshStandardMaterial color={b.color} roughness={0.86} />
    </mesh>)}
    <mesh position={[0, 0, 0]}><boxGeometry args={[100, 0.08, 8]} /><meshStandardMaterial color="#202c38" /></mesh>
    {(isCorridor ? [-20, 0, 20] : [0]).map((x) => <mesh key={`cross-road-${x}`} position={[x, 0.005, 0]}><boxGeometry args={[8, 0.09, 100]} /><meshStandardMaterial color="#202c38" /></mesh>)}
    {Array.from({ length: 13 }, (_, i) => <mesh key={`lane-${i}`} position={[-24 + i * 4, 0.055, 0]}><boxGeometry args={[1.5, 0.012, 0.12]} /><meshBasicMaterial color="#c4d4d5" /></mesh>)}
    {Array.from({ length: 13 }, (_, i) => <mesh key={`cross-${i}`} position={[0, 0.06, -24 + i * 4]}><boxGeometry args={[0.12, 0.012, 1.5]} /><meshBasicMaterial color="#c4d4d5" /></mesh>)}
    {/* Entities and positions are read from compact frames stored by the simulator. */}
    {frameVehicles.map((vehicle) => <TwinVehicle key={vehicle[0]} vehicle={vehicle} previous={oldVehicles.get(vehicle[0])} corridor={isCorridor} selected={selected === vehicle[0]} onSelect={() => onSelect(vehicle[0])} />)}
    {(isCorridor ? [-20, 0, 20] : [0]).map((x, i) => {
      const junctionPhase = isCorridor ? snapshot?.phase.match(new RegExp(`J${i + 1}:([^,]+)`))?.[1] ?? 'unavailable' : phase
      const junctionSignal = junctionPhase.includes('green') ? '#34d399' : junctionPhase.includes('yellow') ? '#f5b942' : junctionPhase.includes('red') ? '#fb6172' : '#718096'
      return <group key={`signal-${i}`}>
        <mesh position={[x + 4.6, 1.25, 4.6]} castShadow><boxGeometry args={[0.16, 2.5, 0.16]} /><meshStandardMaterial color="#6e8490" /></mesh>
        <mesh position={[x + 4.6, 2.65, 4.6]}><sphereGeometry args={[0.22, 16, 12]} /><meshBasicMaterial color={junctionSignal} /></mesh>
        <mesh position={[x, 0.08, 0]}><ringGeometry args={[5.5, 5.7, 48]} /><meshBasicMaterial color={junctionSignal} transparent opacity={0.7} /></mesh>
      </group>
    })}
  </>
}

export function CityTwin3D({ snapshot, frame, previousFrame, runId }: { snapshot?: Snapshot; frame?: VehicleFrame; previousFrame?: VehicleFrame; runId?: string }) {
  const [view, setView] = useState<View>('isometric')
  const [night, setNight] = useState(true)
  const [selected, setSelected] = useState('')
  const [fallback] = useState(() => {
    if (typeof document === 'undefined') return true
    try {
      const canvas = document.createElement('canvas')
      return !canvas.getContext('webgl2') && !canvas.getContext('webgl')
    } catch {
      return true
    }
  })
  const frameVehicles = frame?.payload.vehicles ?? []
  const isCorridor = frame?.payload.coordinate_system === 'synthetic_corridor_meters'
  const ambulance = frameVehicles.find((vehicle) => vehicle[5] === 'ambulance')
  const followTarget = ambulance ? toWorld(ambulance, isCorridor) : null
  const cameraView: View = view === 'follow' && !followTarget ? 'isometric' : view
  const inspected = frameVehicles.find((vehicle) => vehicle[0] === selected)
  const fullscreen = () => document.querySelector('.city-twin-wrap')?.requestFullscreen?.()
  return <div className={`city-twin-wrap ${night ? 'night' : 'day'}`}>
    {!fallback ? <Canvas shadows="percentage" dpr={[1, 1.5]}>
      <PerspectiveCamera makeDefault position={CAMERA_PRESETS.isometric.position} fov={42} />
      <City snapshot={snapshot} frame={frame} previousFrame={previousFrame} night={night} selected={selected} onSelect={setSelected} />
      <CameraRig view={cameraView} followTarget={followTarget} />
      <OrbitControls makeDefault enableDamping dampingFactor={0.08} minDistance={6} maxDistance={48} maxPolarAngle={Math.PI * 0.48} />
    </Canvas> : <div className="twin-fallback">WebGL is unavailable. Snapshot: {snapshot ? `${snapshot.queue_count} queued · ${snapshot.phase}` : 'waiting for backend snapshot'}.</div>}
    <div className="twin-toolbar" aria-label="Digital twin controls">
      <label>Camera <select value={cameraView} onChange={(e) => setView(e.target.value as View)}>
        <option value="isometric">Isometric</option>
        <option value="top">Top down</option>
        <option value="street">Street level</option>
        <option value="follow" disabled={!followTarget}>{followTarget ? 'Ambulance follow' : 'Ambulance follow · no ambulance in frame'}</option>
      </select></label>
      <button onClick={() => setNight(!night)}>{night ? '☼ Day' : '☾ Night'}</button><button onClick={fullscreen}>⛶ Fullscreen</button>
    </div>
    <div className="twin-snapshot-label"><span className="live-dot" />{runId ? `RUN ${runId.slice(0, 8)}` : 'AWAITING RUN'} · {snapshot ? `SEQ ${snapshot.seq ?? '—'} · ${snapshot.sim_time_s}s` : 'NO SNAPSHOT'}</div>
    <div className="twin-legend"><span><i style={{ background: snapshot?.phase.includes('green') ? '#34d399' : snapshot?.phase.includes('yellow') ? '#f5b942' : '#fb6172' }} /> SIGNAL · {snapshot?.phase ?? 'unavailable'}</span><span>QUEUE · {snapshot?.queue_count ?? '—'} vehicles</span></div>
    <aside className="twin-inspector" aria-label="Vehicle inspector">
      <b>Vehicle inspector</b>
      {inspected ? <dl>
        <div><dt>ID</dt><dd>{inspected[0]}</dd></div>
        <div><dt>Type</dt><dd>{inspected[5]}</dd></div>
        <div><dt>Position</dt><dd>{inspected[1].toFixed(1)} synthetic m</dd></div>
        <div><dt>Speed</dt><dd>{inspected[4].toFixed(1)} m/s</dd></div>
        <div><dt>Frame</dt><dd>{frame?.sequence ?? '—'}</dd></div>
      </dl> : <p>{selected ? 'The selected vehicle has left this frame.' : 'Click a vehicle in the scene to read its stored frame fields.'}</p>}
    </aside>
    <div className="twin-disclaimer">{isCorridor ? 'Synthetic corridor positions from the virtual ambulance journey' : frame ? `Stored frame · ${frameVehicles.length} queued entities${frame.payload.truncated_count ? ` · ${frame.payload.truncated_count} beyond frame cap` : ''}` : 'Waiting for a stored or streamed vehicle frame'} · not SUMO / no road connection</div>
  </div>
}
