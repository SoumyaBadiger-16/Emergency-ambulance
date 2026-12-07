import { useEffect, useRef, useState } from 'react'
import { api, Snapshot, VehicleFrame, wsBaseUrl } from './api'

export type StreamStatus = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'completed' | 'fallback'

export function useRunStream(
  runId: string,
  enabled: boolean,
  options: { replay?: boolean; speed?: number; onComplete?: () => void } = {},
) {
  const { replay = false, speed = 5, onComplete } = options
  const [streamed, setStreamed] = useState<Snapshot[]>([])
  const [frames, setFrames] = useState<VehicleFrame[]>([])
  const [status, setStatus] = useState<StreamStatus>('idle')
  const [lastSeq, setLastSeq] = useState(-1)
  const lastSeqRef = useRef(-1)
  const lastFrameSeqRef = useRef(-1)
  const onCompleteRef = useRef(onComplete)
  onCompleteRef.current = onComplete

  useEffect(() => {
    if (!enabled || !runId) {
      setStatus('idle')
      return
    }
    let cancelled = false
    let ws: WebSocket | null = null
    let retryTimer: number | null = null
    let attempt = 0
    lastSeqRef.current = -1
    lastFrameSeqRef.current = -1
    setLastSeq(-1)
    setStreamed([])
    setFrames([])

    async function resyncGap(fromSeq: number) {
      try {
        const res = await api.snapshotsAfter(runId, fromSeq, 500)
        if (!cancelled && res.items.length) {
          setStreamed((prev) => {
            const seen = new Set(prev.map((s) => s.seq ?? s.sim_time_s))
            const fresh = res.items.filter((s) => !seen.has(s.seq ?? s.sim_time_s))
            return fresh.length ? [...prev, ...fresh] : prev
          })
          const newest = res.items.at(-1)?.seq ?? fromSeq
          lastSeqRef.current = Math.max(lastSeqRef.current, newest)
          setLastSeq(lastSeqRef.current)
        }
      } catch {
        if (!cancelled) setStatus('fallback')
      }
    }

    function connect() {
      if (cancelled) return
      setStatus(attempt === 0 ? 'connecting' : 'reconnecting')
      const url = `${wsBaseUrl()}/ws/runs/${runId}?last_seq=${lastSeqRef.current}&last_frame_seq=${lastFrameSeqRef.current}&replay=${replay}&speed=${speed}`
      ws = new WebSocket(url)

      ws.onopen = () => {
        if (cancelled) return
        attempt = 0
        setStatus('live')
      }

      ws.onmessage = (event) => {
        if (cancelled) return
        const payload = JSON.parse(event.data) as {
          type: string
          items?: Snapshot[]
          status?: string
          sequence?: number
          sim_time_s?: number
          payload?: VehicleFrame['payload']
        }
        if (payload.type === 'snapshots' && payload.items?.length) {
          const firstSeq = payload.items[0].seq
          if (firstSeq !== undefined && firstSeq > lastSeqRef.current + 1) {
            void resyncGap(lastSeqRef.current)
          }
          setStreamed((prev) => {
            const seen = new Set(prev.map((s) => s.seq ?? s.sim_time_s))
            const fresh = payload.items!.filter((s) => !seen.has(s.seq ?? s.sim_time_s))
            return fresh.length ? [...prev, ...fresh] : prev
          })
          const endSeq = payload.items.at(-1)?.seq
          if (endSeq !== undefined) {
            lastSeqRef.current = Math.max(lastSeqRef.current, endSeq)
            setLastSeq(lastSeqRef.current)
          }
        } else if (payload.type === 'status' && (payload.status === 'completed' || payload.status === 'failed')) {
          setStatus('completed')
          ws?.close()
          onCompleteRef.current?.()
        } else if (payload.type === 'frame' && payload.payload && payload.sequence !== undefined && payload.sim_time_s !== undefined && payload.sequence > lastFrameSeqRef.current) {
          const frame: VehicleFrame = { sequence: payload.sequence, sim_time_s: payload.sim_time_s, payload: payload.payload }
          lastFrameSeqRef.current = frame.sequence
          setFrames((prev) => {
            if (prev.some((item) => item.sequence === frame.sequence)) return prev
            return [...prev, frame].sort((a, b) => a.sequence - b.sequence)
          })
        }
      }

      ws.onerror = () => {
        ws?.close()
      }

      ws.onclose = () => {
        if (cancelled) return
        setStatus((prev) => {
          if (prev === 'completed') return prev
          const backoffMs = Math.min(5000, 500 * Math.pow(2, attempt))
          attempt += 1
          retryTimer = window.setTimeout(() => {
            void resyncGap(lastSeqRef.current).then(connect)
          }, backoffMs)
          return 'reconnecting'
        })
      }
    }

    connect()
    return () => {
      cancelled = true
      if (retryTimer !== null) window.clearTimeout(retryTimer)
      ws?.close()
    }
  }, [runId, enabled, replay, speed])

  return { streamed, frames, status, lastSeq }
}
