import { useEffect, useState, type MouseEvent, type RefObject } from 'react'
import type { FaceTracker } from './types'

const COLORS = ['#c4923a', '#7a9a62', '#6a9cc4', '#c45c3a', '#b07cc4']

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

function contentBox(video: HTMLVideoElement) {
  const vw = video.videoWidth
  const vh = video.videoHeight
  if (!vw || !vh) return null
  const ar = vw / vh
  const elAr = video.clientWidth / Math.max(video.clientHeight, 1)
  let w: number
  let h: number
  let ox: number
  let oy: number
  if (elAr > ar) {
    h = video.clientHeight
    w = h * ar
    ox = (video.clientWidth - w) / 2
    oy = 0
  } else {
    w = video.clientWidth
    h = w / ar
    ox = 0
    oy = (video.clientHeight - h) / 2
  }
  return { left: ox, top: oy, width: w, height: h }
}

export function FaceTrackOverlay({
  videoRef,
  trackers,
  enabled,
  onAdd,
  onRemove,
}: {
  videoRef: RefObject<HTMLVideoElement | HTMLAudioElement | null>
  trackers: FaceTracker[]
  enabled: boolean
  onAdd: (pin: FaceTracker) => void
  onRemove: (id: string) => void
}) {
  const [box, setBox] = useState<{ left: number; top: number; width: number; height: number } | null>(null)

  useEffect(() => {
    const el = videoRef.current
    if (!(el instanceof HTMLVideoElement)) return
    const update = () => {
      const next = contentBox(el)
      if (next) setBox(next)
    }
    update()
    el.addEventListener('loadedmetadata', update)
    el.addEventListener('loadeddata', update)
    const ro = new ResizeObserver(update)
    ro.observe(el)
    window.addEventListener('resize', update)
    return () => {
      el.removeEventListener('loadedmetadata', update)
      el.removeEventListener('loadeddata', update)
      ro.disconnect()
      window.removeEventListener('resize', update)
    }
  }, [videoRef])

  function onClick(e: MouseEvent<HTMLDivElement>) {
    if (!enabled) return
    const el = videoRef.current
    if (!(el instanceof HTMLVideoElement) || !box) return
    const rect = e.currentTarget.getBoundingClientRect()
    const x = e.clientX - rect.left - box.left
    const y = e.clientY - rect.top - box.top
    if (x < 0 || y < 0 || x > box.width || y > box.height) return
    onAdd({
      id: crypto.randomUUID(),
      nx: x / box.width,
      ny: y / box.height,
      t: el.currentTime || 0,
    })
  }

  return (
    <div
      className={`track-layer ${enabled ? 'edit' : ''}`}
      onClick={onClick}
      title={enabled ? 'Cliquez sur un visage à suivre' : undefined}
    >
      {box &&
        trackers.map((pin, i) => (
          <button
            key={pin.id}
            type="button"
            className="track-pin"
            style={{
              left: box.left + pin.nx * box.width,
              top: box.top + pin.ny * box.height,
              borderColor: COLORS[i % COLORS.length],
              color: COLORS[i % COLORS.length],
            }}
            title={`Point ${i + 1} · ${formatTime(pin.t)} — clic pour retirer`}
            onClick={(e) => {
              e.stopPropagation()
              onRemove(pin.id)
            }}
          >
            <b>{i + 1}</b>
            <em>{formatTime(pin.t)}</em>
          </button>
        ))}
    </div>
  )
}
