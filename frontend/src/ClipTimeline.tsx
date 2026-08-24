import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import type { Clip, FaceTracker, Segment } from './types'

const MIN_LEN = 1.2
const SNAP = 0.45
const ZOOM_MIN = 1
const ZOOM_MAX = 48
const MARK_COLORS = ['#c4923a', '#7a9a62', '#6a9cc4', '#c45c3a', '#b07cc4']

function pad(n: number) {
  return n.toString().padStart(2, '0')
}

function formatTime(sec: number) {
  if (!Number.isFinite(sec)) return '0:00'
  const s = Math.max(0, Math.floor(sec))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const r = s % 60
  return h > 0 ? `${h}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`
}

function snapTime(t: number, segments: Segment[], duration: number) {
  const points = [0, duration]
  for (const s of segments) {
    points.push(s.start, s.end)
  }
  let best = t
  let dist = SNAP
  for (const p of points) {
    const d = Math.abs(p - t)
    if (d < dist) {
      dist = d
      best = p
    }
  }
  return Math.max(0, Math.min(duration, best))
}

function tickStep(visible: number) {
  const steps = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800]
  const target = Math.max(1, visible / 8)
  return steps.find((s) => s >= target) ?? 1800
}

type Mode = 'move' | 'start' | 'end'

export function ClipTimeline({
  duration,
  clips,
  segments,
  trackers,
  playhead,
  activeId,
  onActivate,
  onScrub,
  onPlay,
  onChange,
  onCommit,
  onSelectTracker,
}: {
  duration: number
  clips: Clip[]
  segments: Segment[]
  trackers: FaceTracker[]
  playhead: number
  activeId: string | null
  onActivate: (clip: Clip) => void
  onScrub: (time: number) => void
  onPlay: (clip: Clip) => void
  onChange: (clips: Clip[]) => void
  onCommit: (clip: Clip) => void
  onSelectTracker?: (id: string) => void
}) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const trackRef = useRef<HTMLDivElement>(null)
  const clipsRef = useRef(clips)
  clipsRef.current = clips
  const [zoom, setZoom] = useState(1)
  const zoomRef = useRef(1)
  zoomRef.current = zoom

  useEffect(() => {
    setZoom(1)
    const el = scrollRef.current
    if (el) el.scrollLeft = 0
  }, [duration])

  useEffect(() => {
    const box = scrollRef.current
    if (!box) return
    const onNativeWheel = (e: WheelEvent) => {
      // Alt + molette : zoom centré sous le curseur
      if (e.altKey) {
        e.preventDefault()
        const z = zoomRef.current
        const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18
        const next = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, z * factor))
        if (next === z) return
        const rect = box.getBoundingClientRect()
        const x = e.clientX - rect.left
        const abs = box.scrollLeft + x
        const ratio = abs / Math.max(box.scrollWidth, 1)
        setZoom(next)
        requestAnimationFrame(() => {
          box.scrollLeft = ratio * box.scrollWidth - x
        })
        return
      }
      if (zoomRef.current > 1 && Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
        e.preventDefault()
        box.scrollLeft += e.deltaY
      }
    }
    box.addEventListener('wheel', onNativeWheel, { passive: false })
    return () => box.removeEventListener('wheel', onNativeWheel)
  }, [])

  function pctToTime(clientX: number) {
    const el = trackRef.current
    if (!el) return 0
    const rect = el.getBoundingClientRect()
    const p = (clientX - rect.left) / Math.max(rect.width, 1)
    return Math.max(0, Math.min(duration, p * duration))
  }

  function onPointerDown(e: ReactPointerEvent<HTMLElement>, clip: Clip, mode: Mode) {
    e.preventDefault()
    e.stopPropagation()
    onActivate(clip)
    const originX = e.clientX
    const originStart = clip.start
    const originEnd = clip.end
    const id = clip.id
    let moved = false
    onScrub(mode === 'end' ? originEnd : originStart)

    const move = (ev: PointerEvent) => {
      const t = pctToTime(ev.clientX)
      const originT = pctToTime(originX)
      const delta = t - originT
      if (Math.abs(ev.clientX - originX) > 3) moved = true
      let start = originStart
      let end = originEnd
      if (mode === 'move') {
        const len = originEnd - originStart
        start = Math.max(0, Math.min(duration - len, originStart + delta))
        end = start + len
      } else if (mode === 'start') {
        start = snapTime(Math.min(originEnd - MIN_LEN, t), segments, duration)
        start = Math.max(0, Math.min(start, originEnd - MIN_LEN))
      } else {
        end = snapTime(Math.max(originStart + MIN_LEN, t), segments, duration)
        end = Math.min(duration, Math.max(end, originStart + MIN_LEN))
      }
      onChange(clipsRef.current.map((c) => (c.id === id ? { ...c, start, end } : c)))
      onScrub(mode === 'end' ? end : start)
    }

    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      const latest = clipsRef.current.find((c) => c.id === id)
      if (!latest) return
      if (!moved && mode === 'move') onPlay(latest)
      else onCommit(latest)
    }

    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const vis = duration / zoom
  const step = tickStep(vis)
  const ticks: number[] = []
  for (let t = 0; t <= duration + 0.001; t += step) ticks.push(t)

  return (
    <div className="tl-wrap">
      <div className="tl-tools">
        <span>Timeline {zoom > 1.02 ? `· ${zoom.toFixed(1)}×` : ''}</span>
        <button type="button" className="btn tiny secondary" disabled={zoom <= 1} onClick={() => {
          setZoom(1)
          if (scrollRef.current) scrollRef.current.scrollLeft = 0
        }}>
          Vue entière
        </button>
      </div>
      <div
        ref={scrollRef}
        className="tl-scroll"
      >
        <div
          ref={trackRef}
          className="timeline"
          style={{ width: `${zoom * 100}%` }}
          onPointerDown={(e) => {
            if ((e.target as HTMLElement).closest('.tl-clip, .tl-mark')) return
            onScrub(pctToTime(e.clientX))
          }}
        >
          <div className="tl-ruler">
            {ticks.map((t) => (
              <span
                key={t}
                className="tl-tick"
                style={{ left: `${(t / Math.max(duration, 0.01)) * 100}%` }}
              >
                {formatTime(t)}
              </span>
            ))}
          </div>
          {clips.map((c) => (
            <div
              key={c.id}
              className={`tl-clip ${activeId === c.id ? 'on' : ''}`}
              style={{
                left: `${(c.start / Math.max(duration, 0.01)) * 100}%`,
                width: `${((c.end - c.start) / Math.max(duration, 0.01)) * 100}%`,
              }}
              title={`${c.hook} — poignées : aperçu image à l’image, sans lecture`}
              onPointerDown={(e) => onPointerDown(e, c, 'move')}
            >
              <span className="handle left" onPointerDown={(e) => onPointerDown(e, c, 'start')} />
              <span className="handle right" onPointerDown={(e) => onPointerDown(e, c, 'end')} />
            </div>
          ))}
          {trackers.map((pin, i) => (
            <button
              key={pin.id}
              type="button"
              className="tl-mark"
              style={{
                left: `${(pin.t / Math.max(duration, 0.01)) * 100}%`,
                borderColor: MARK_COLORS[i % MARK_COLORS.length],
                color: MARK_COLORS[i % MARK_COLORS.length],
              }}
              title={`Tracking ${i + 1} · ${formatTime(pin.t)}`}
              onClick={(e) => {
                e.stopPropagation()
                onScrub(pin.t)
                onSelectTracker?.(pin.id)
              }}
            >
              <span className="tl-mark-dot">{i + 1}</span>
              <span className="tl-mark-t">{formatTime(pin.t)}</span>
            </button>
          ))}
          <i
            className="tl-playhead"
            style={{ left: `${(playhead / Math.max(duration, 0.01)) * 100}%` }}
          />
        </div>
      </div>
    </div>
  )
}
