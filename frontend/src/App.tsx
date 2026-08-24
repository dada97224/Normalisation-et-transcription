import { useEffect, useMemo, useRef, useState } from 'react'
import {
  exportClip,
  getAsset,
  getProfiles,
  getSubtitleStyles,
  importRssEpisode,
  importLocalPath,
  importSrt,
  importUrl,
  inspectUrl,
  pollJob,
  rescoreClips,
  startLevel,
  startTranscribe,
  updateClipBounds,
  updateSegment,
  uploadFile,
  saveTrackers,
  ensureProxy,
} from './api'
import { ClipTimeline } from './ClipTimeline'
import { FaceTrackOverlay } from './FaceTrackOverlay'
import { collectMatches, highlightRanges } from './searchHits'
import type { Asset, Clip, FaceTracker, Job, Profile, RssInspect, Segment } from './types'

const CLIP_COUNTS = [4, 6, 8, 10, 15, 20, 30]

function formatTime(sec: number) {
  if (!Number.isFinite(sec)) return '0:00'
  const s = Math.max(0, Math.floor(sec))
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${m}:${r.toString().padStart(2, '0')}`
}

function deltaLufs(current: number | null, target: number) {
  if (current == null) return '—'
  const d = current - target
  const sign = d > 0 ? '+' : ''
  return `${sign}${d.toFixed(1)} LU`
}

async function triggerDownload(url: string) {
  const res = await fetch(url)
  if (!res.ok) throw new Error('Téléchargement impossible')
  const blob = await res.blob()
  const cd = res.headers.get('content-disposition') || ''
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  const plain = /filename="?([^"]+)"?/i.exec(cd)
  const name = decodeURIComponent((star?.[1] || plain?.[1] || 'export').replace(/['"]/g, ''))
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(href)
}

function downloadExports(list: Asset['exports']) {
  const urls = list.flatMap((ex) => [ex.download_url, ...(ex.extra_urls ?? [])])
  void (async () => {
    for (const url of urls) {
      try {
        await triggerDownload(url)
      } catch {
        // Lien manuel toujours disponible en bas de page
      }
      await new Promise((r) => setTimeout(r, 250))
    }
  })()
}

function JobProgress({ job, types }: { job: Job | null; types: string[] }) {
  if (!job || !types.includes(job.type)) return null
  if (job.status !== 'queued' && job.status !== 'running') return null
  return (
    <div className="progress">
      <div className="bar">
        <i style={{ width: `${Math.round((job.progress || 0) * 100)}%` }} />
      </div>
      <p>{job.message || 'Traitement…'}</p>
    </div>
  )
}

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [asset, setAsset] = useState<Asset | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [url, setUrl] = useState('')
  const [rss, setRss] = useState<RssInspect | null>(null)
  const [drag, setDrag] = useState(false)
  const [engine, setEngine] = useState<'local' | 'openai'>('local')
  const [query, setQuery] = useState('')
  const [hitIndex, setHitIndex] = useState(0)
  const [activeClip, setActiveClip] = useState<Clip | null>(null)
  const [profileId, setProfileId] = useState('social')
  const [subtitleStyle, setSubtitleStyle] = useState('none')
  const [reframeFaces, setReframeFaces] = useState(true)
  const [subtitleStyles, setSubtitleStyles] = useState<Array<{ id: string; label: string }>>([])
  const [clipCount, setClipCount] = useState(4)
  const [trackMode, setTrackMode] = useState(false)
  const [trackers, setTrackers] = useState<FaceTracker[]>([])
  const [gains, setGains] = useState<number[]>([])
  const [clips, setClips] = useState<Clip[]>([])
  const [menu, setMenu] = useState<{ x: number; y: number; seg: Segment } | null>(null)
  const [editing, setEditing] = useState<Segment | null>(null)
  const [draft, setDraft] = useState('')
  const mediaRef = useRef<HTMLVideoElement | HTMLAudioElement | null>(null)
  const stopAt = useRef<number | null>(null)
  const seenExports = useRef(new Set<string>())
  const lastScrub = useRef(0)
  const proxyTried = useRef<string | null>(null)
  const segRefs = useRef<Record<number, HTMLElement | null>>({})
  const txRef = useRef<HTMLDivElement>(null)
  const liveSegRef = useRef<number | null>(null)
  const [playhead, setPlayhead] = useState(0)

  useEffect(() => {
    void getProfiles().then(setProfiles).catch((e) => setError(String(e)))
    void getSubtitleStyles().then(setSubtitleStyles).catch(() => setSubtitleStyles([
      { id: 'none', label: 'Sans sous-titres' },
      { id: 'clean', label: 'Classique (blanc, contour)' },
      { id: 'box', label: 'Bandeau' },
      { id: 'cinematic', label: 'Cinéma' },
      { id: 'viral', label: 'Tendance + emojis' },
    ]))
    const saved = new URLSearchParams(window.location.search).get('asset')
      || sessionStorage.getItem('repere-asset')
    if (saved) {
      void getAsset(saved).then(setAsset).catch(() => sessionStorage.removeItem('repere-asset'))
    }
  }, [])

  useEffect(() => {
    if (!asset) {
      setClips([])
      seenExports.current.clear()
      return
    }
    setClips(asset.clips)
    setTrackers(asset.trackers ?? [])
    sessionStorage.setItem('repere-asset', asset.id)
  }, [asset])

  useEffect(() => {
    setPlayhead(0)
    liveSegRef.current = null
  }, [asset?.id])

  useEffect(() => {
    const close = (e: PointerEvent) => {
      if ((e.target as HTMLElement | null)?.closest?.('.ctx')) return
      setMenu(null)
    }
    window.addEventListener('pointerdown', close)
    return () => window.removeEventListener('pointerdown', close)
  }, [])

  useEffect(() => {
    const el = mediaRef.current
    if (!el) return
    let raf = 0
    const tick = () => {
      setPlayhead(el.currentTime)
      if (stopAt.current != null && el.currentTime >= stopAt.current) {
        el.pause()
        stopAt.current = null
      }
      if (!el.paused && !el.ended) raf = requestAnimationFrame(tick)
    }
    const kick = () => {
      cancelAnimationFrame(raf)
      setPlayhead(el.currentTime)
      if (!el.paused) raf = requestAnimationFrame(tick)
    }
    el.addEventListener('play', kick)
    el.addEventListener('pause', kick)
    el.addEventListener('seeked', kick)
    el.addEventListener('timeupdate', kick)
    kick()
    return () => {
      cancelAnimationFrame(raf)
      el.removeEventListener('play', kick)
      el.removeEventListener('pause', kick)
      el.removeEventListener('seeked', kick)
      el.removeEventListener('timeupdate', kick)
    }
  }, [asset?.id, asset?.kind])

  const busy = job && (job.status === 'queued' || job.status === 'running')

  function rememberExports(list: Asset['exports']) {
    list.forEach((e) => seenExports.current.add(e.id))
  }

  function takeNewExports(next: Asset, autoDownload: boolean) {
    const fresh = next.exports.filter((e) => !seenExports.current.has(e.id))
    rememberExports(next.exports)
    if (autoDownload && fresh.length) downloadExports(fresh)
  }

  async function follow(jobId: string, assetId: string, autoDownload = false) {
    setError(null)
    const done = await pollJob(jobId, setJob)
    const next = await getAsset(assetId)
    takeNewExports(next, autoDownload || done.type === 'level' || done.type === 'export_clip')
    setAsset(next)
    const g = done.result?.gains_db
    if (Array.isArray(g)) setGains(g as number[])
    setJob(done)
    return next
  }

  async function startProxy() {
    if (!asset || asset.has_proxy) return
    if (proxyTried.current === asset.id) return
    proxyTried.current = asset.id
    try {
      const r = await ensureProxy(asset.id)
      if (r.ready) {
        setAsset(await getAsset(asset.id))
        return
      }
      if (r.job_id) await follow(r.job_id, asset.id)
    } catch (e) {
      proxyTried.current = null
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onFiles(files: FileList | File[]) {
    const file = files[0]
    if (!file) return
    try {
      const { asset_id, job_id } = await uploadFile(file)
      await follow(job_id, asset_id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onInspect() {
    if (!url.trim()) return
    setError(null)
    setRss(null)
    const raw = url.trim().replace(/^"+|"+$/g, '')
    const isWinPath = /^[a-zA-Z]:[\\/]/.test(raw) || raw.startsWith('\\\\')
    try {
      if (isWinPath) {
        const { asset_id, job_id } = await importLocalPath(raw)
        await follow(job_id, asset_id)
        return
      }
      const info = await inspectUrl(raw)
      if (info.type === 'rss') {
        setRss(info)
        return
      }
      const { asset_id, job_id } = await importUrl(url.trim())
      await follow(job_id, asset_id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onEpisode(episodeUrl: string) {
    try {
      const { asset_id, job_id } = await importRssEpisode(episodeUrl)
      setRss(null)
      await follow(job_id, asset_id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  function previewAt(time: number) {
    const el = mediaRef.current
    if (!el) return
    el.pause()
    stopAt.current = null
    setPlayhead(time)
    const now = performance.now()
    if (now - lastScrub.current < 30 && Math.abs(el.currentTime - time) < 0.04) return
    lastScrub.current = now
    el.currentTime = time
  }

  function playClip(clip: Clip) {
    setActiveClip(clip)
    const el = mediaRef.current
    if (!el) return
    el.currentTime = clip.start
    stopAt.current = clip.end
    void el.play()
  }

  async function onTranscribe() {
    if (!asset) return
    try {
      const { job_id } = await startTranscribe(asset.id, engine, clipCount)
      const next = await follow(job_id, asset.id)
      if (next.clips[0]) setActiveClip(next.clips[0])
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onLevel(id: string) {
    if (!asset) return
    try {
      const { job_id } = await startLevel(asset.id, id)
      await follow(job_id, asset.id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onImportSrt(file: File) {
    if (!asset) return
    try {
      const { job_id } = await importSrt(asset.id, file, clipCount)
      const next = await follow(job_id, asset.id)
      if (next.clips[0]) setActiveClip(next.clips[0])
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onSearch() {
    if (!asset) return
    try {
      const next = await rescoreClips(asset.id, query, clipCount)
      setAsset(next)
      setHitIndex(0)
      const found = collectMatches(next.segments, query)
      if (found[0]) {
        segRefs.current[found[0].segId]?.scrollIntoView({ block: 'center', behavior: 'smooth' })
        previewAt(found[0].time)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onGenerateClips() {
    if (!asset) return
    try {
      const next = await rescoreClips(asset.id, query, clipCount)
      setAsset(next)
      if (next.clips[0]) setActiveClip(next.clips[0])
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function onExportClip() {
    if (!asset || !activeClip) return
    const vertical = profiles.find((p) => p.id === profileId)?.aspect === '9:16'
    try {
      const { job_id } = await exportClip(
        asset.id,
        profileId,
        activeClip.start,
        activeClip.end,
        subtitleStyle,
        reframeFaces && !!vertical,
        trackers,
      )
      await follow(job_id, asset.id, true)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function saveSegment() {
    if (!asset || !editing) return
    try {
      const next = await updateSegment(asset.id, editing.id, draft)
      setAsset(next)
      setEditing(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function persistTrackers(next: FaceTracker[]) {
    setTrackers(next)
    if (!asset) return
    try {
      const saved = await saveTrackers(asset.id, next)
      setAsset(saved)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const matches = useMemo(
    () => (asset ? collectMatches(asset.segments, query) : []),
    [asset, query],
  )

  useEffect(() => {
    if (hitIndex >= matches.length) setHitIndex(0)
  }, [matches.length, hitIndex])

  // Segment lu en ce moment, pour la barre rouge et le surlignage
  const liveSegId = useMemo(() => {
    const segs = asset?.segments ?? []
    if (!segs.length) return null
    const hit = segs.find((s) => playhead >= s.start && playhead < s.end)
    if (hit) return hit.id
    for (let i = segs.length - 1; i >= 0; i--) {
      if (playhead >= segs[i].start) return segs[i].id
    }
    return segs[0].id
  }, [asset?.segments, playhead])

  const [txBarTop, setTxBarTop] = useState(0)
  useEffect(() => {
    const segs = asset?.segments ?? []
    if (!segs.length || liveSegId == null) {
      setTxBarTop(0)
      return
    }
    const s = segs.find((x) => x.id === liveSegId)
    const el = s ? segRefs.current[s.id] : null
    if (!s || !el) return
    const span = Math.max(s.end - s.start, 0.05)
    const p = Math.max(0, Math.min(1, (playhead - s.start) / span))
    setTxBarTop(el.offsetTop + p * el.offsetHeight)
    if (liveSegRef.current !== s.id) {
      liveSegRef.current = s.id
      if (mediaRef.current && !mediaRef.current.paused) {
        el.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
      }
    }
  }, [playhead, liveSegId, asset?.segments])

  function jumpHit(dir: number) {
    if (!matches.length) return
    const next = (hitIndex + dir + matches.length) % matches.length
    setHitIndex(next)
    const m = matches[next]
    const node = segRefs.current[m.segId]
    node?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    previewAt(m.time)
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <h1>Repère</h1>
          <span>Nivellement par zones · extraits sociaux</span>
        </div>
        {asset && (
          <button className="ghost" type="button" onClick={() => {
            sessionStorage.removeItem('repere-asset')
            setAsset(null); setJob(null); setActiveClip(null); setRss(null)
          }}>
            Nouvel import
          </button>
        )}
      </header>

      {error && <p className="err">{error}</p>}

      {!asset && (
        <section className="dock">
          <div
            className={`drop ${drag ? 'active' : ''}`}
            onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDrag(false)
              if (e.dataTransfer.files.length) void onFiles(e.dataTransfer.files)
            }}
          >
            <h2>Déposez un rush, un podcast, un mix</h2>
            <p>
              Vidéo ou audio local, lien YouTube / Vimeo, fichier direct, ou flux RSS.
              Uniquement du contenu dont vous détenez les droits.
            </p>
            <div className="row">
              <label className="btn">
                Choisir un fichier
                <input
                  type="file"
                  hidden
                  accept="video/*,audio/*"
                  onChange={(e) => e.target.files && void onFiles(e.target.files)}
                />
              </label>
            </div>
            <p className="legal">
              MP4, MOV, MXF, MKV, MP3, WAV… — rushs lourds : collez le chemin du fichier (pas le glisser-déposer).
              Pas d’import DRM (Spotify / Apple Music).
            </p>
          </div>
          <div className="url-row">
            <input
              type="text"
              placeholder="Lien YouTube, URL média, flux RSS… ou chemin Windows d’un rush (D:\rushes\plan.mov)"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && void onInspect()}
            />
            <button className="btn secondary" type="button" disabled={!!busy} onClick={() => void onInspect()}>
            Analyser / importer
            </button>
          </div>
          {rss && (
            <div className="episodes">
              <p>
                Flux <b>{rss.title}</b> — choisissez un épisode
              </p>
              {rss.episodes.map((ep) => (
                <div className="episode" key={ep.url}>
                  <div>
                    <b>{ep.title}</b>
                    <small>{ep.published || ''} {ep.duration ? `· ${formatTime(ep.duration)}` : ''}</small>
                  </div>
                  <button className="btn tiny" type="button" onClick={() => void onEpisode(ep.url)}>
                    Importer
                  </button>
                </div>
              ))}
            </div>
          )}
          {busy && (
            <div className="progress">
              <div className="bar">
                <i style={{ width: `${Math.round((job?.progress || 0) * 100)}%` }} />
              </div>
              <p>{job?.message || 'Traitement…'}</p>
            </div>
          )}
        </section>
      )}

      {asset && (
        <div className="studio">
          <div>
            <div className="card">
              <div className="stats">
                <span>{asset.title}</span>
                <span>{formatTime(asset.duration)}</span>
                <span>
                  {asset.integrated_lufs != null
                    ? `${asset.integrated_lufs.toFixed(1)} LUFS`
                    : 'LUFS…'}
                </span>
                {asset.loudness?.short_term_min != null && (
                  <span>
                    zones {asset.loudness.short_term_min.toFixed(0)} →{' '}
                    {asset.loudness.short_term_max?.toFixed(0)} LUFS
                  </span>
                )}
              </div>
              <div className="player-wrap">
                {asset.kind === 'video' ? (
                  <>
                    <div className="player-stage">
                      <video
                        ref={(el) => { mediaRef.current = el }}
                        src={`${asset.media_url}${asset.has_proxy ? '?p=1' : ''}`}
                        poster={asset.poster_url ?? undefined}
                        controls
                        playsInline
                        preload="auto"
                        onError={() => void startProxy()}
                      />
                      <FaceTrackOverlay
                        videoRef={mediaRef}
                        trackers={trackers}
                        enabled={trackMode}
                        onAdd={(pin) => void persistTrackers([...trackers, pin])}
                        onRemove={(id) => void persistTrackers(trackers.filter((p) => p.id !== id))}
                      />
                    </div>
                    <div className="track-bar">
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={trackMode}
                          onChange={(e) => setTrackMode(e.target.checked)}
                        />
                        Points de tracking
                      </label>
                      {trackers.length > 0 && (
                        <button
                          className="btn tiny secondary"
                          type="button"
                          onClick={() => void persistTrackers([])}
                        >
                          Effacer ({trackers.length})
                        </button>
                      )}
                      {!asset.has_proxy && (
                        <button
                          className="btn tiny"
                          type="button"
                          disabled={!!busy}
                          onClick={() => {
                            proxyTried.current = null
                            void startProxy()
                          }}
                        >
                          Préparer le lecteur
                        </button>
                      )}
                      <span className="hint" style={{ margin: 0 }}>
                        {trackMode
                          ? 'Cliquez le visage à suivre dans ce plan (entre deux cuts). Clic sur un point pour le retirer.'
                          : 'Un point par plan : le recadrage suit ce visage jusqu’au cut suivant.'}
                      </span>
                    </div>
                    <JobProgress job={job} types={['proxy']} />
                  </>
                ) : (
                  <div className="wave-stage">
                    <Waveform peaks={asset.waveform} clip={activeClip} duration={asset.duration} />
                    <audio
                      ref={(el) => { mediaRef.current = el }}
                      src={asset.media_url}
                      controls
                    />
                  </div>
                )}
                <ClipTimeline
                  duration={asset.duration}
                  clips={clips}
                  segments={asset.segments}
                  trackers={trackers}
                  playhead={playhead}
                  activeId={activeClip?.id ?? null}
                  onActivate={(clip) => setActiveClip(clip)}
                  onScrub={previewAt}
                  onPlay={playClip}
                  onChange={(next) => {
                    setClips(next)
                    const current = activeClip ? next.find((c) => c.id === activeClip.id) : null
                    if (current) setActiveClip(current)
                  }}
                  onCommit={(clip) => {
                    void updateClipBounds(clip.id, clip.start, clip.end)
                      .then((next) => setAsset(next))
                      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                  }}
                />
                <p className="hint">
                  Alt + molette pour zoomer · molette pour défiler. Poignées : aperçu image à l’image.
                  Les pastilles numérotées sont les points de tracking.
                </p>
              </div>
              <div className="clip-toolbar">
                <label>
                  Nombre d’extraits
                  <select value={clipCount} onChange={(e) => setClipCount(Number(e.target.value))}>
                    {CLIP_COUNTS.map((n) => (
                      <option key={n} value={n}>{n}</option>
                    ))}
                  </select>
                </label>
                <button
                  className="btn secondary tiny"
                  type="button"
                  disabled={!!busy || asset.segments.length === 0}
                  onClick={() => void onGenerateClips()}
                >
                  Générer
                </button>
              </div>
              <div className="clips">
                {(clips.length ? clips : []).map((c, i) => (
                  <button
                    key={c.id}
                    type="button"
                    className={`clip ${activeClip?.id === c.id ? 'on' : ''}`}
                    onClick={() => playClip(c)}
                  >
                    {c.thumb_url ? (
                      <img src={c.thumb_url} alt="" />
                    ) : (
                      <span className="ph">Extrait {i + 1}</span>
                    )}
                    <div className="body">
                      <div className="meta">
                        {formatTime(c.start)} – {formatTime(c.end)} · {formatTime(c.end - c.start)}
                      </div>
                      <h3>{c.hook || `Proposition ${i + 1}`}</h3>
                      <p>{c.excerpt}</p>
                    </div>
                  </button>
                ))}
              </div>
              {clips.length === 0 && (
                <p style={{ color: 'var(--muted)' }}>
                  Lancez la transcription ou importez un .srt pour obtenir des extraits. Un clic
                  sur une carte lance la plage.
                </p>
              )}
              {activeClip && (
                <div className="section">
                  <div className="row" style={{ justifyContent: 'flex-start', marginTop: 12 }}>
                    <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
                      {profiles.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                    <select value={subtitleStyle} onChange={(e) => setSubtitleStyle(e.target.value)}>
                      {(subtitleStyles.length ? subtitleStyles : [{ id: 'none', label: 'Sans sous-titres' }]).map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.label}
                        </option>
                      ))}
                    </select>
                    <label className={`check ${profiles.find((p) => p.id === profileId)?.aspect === '9:16' ? '' : 'off'}`}>
                      <input
                        type="checkbox"
                        checked={reframeFaces}
                        disabled={profiles.find((p) => p.id === profileId)?.aspect !== '9:16'}
                        onChange={(e) => setReframeFaces(e.target.checked)}
                      />
                      Recadrage visages
                    </label>
                    <button className="btn" type="button" disabled={!!busy} onClick={() => void onExportClip()}>
                      Exporter cet extrait
                    </button>
                  </div>
                  {profiles.find((p) => p.id === profileId)?.aspect === '9:16' && (
                    <p className="hint">
                      Recadrage : détection des cuts, un visage = suivi fluide dans le plan,
                      plusieurs visages = coupe sur celui qui parle. Un point de tracking
                      s’applique au plan (entre deux cuts) et suit yeux / nez / bouche.
                    </p>
                  )}
                  <JobProgress job={job} types={['export_clip']} />
                </div>
              )}
            </div>
          </div>

          <aside>
            <div className="card">
              <h2>Transcription</h2>
              <div className="row" style={{ justifyContent: 'flex-start' }}>
                <select value={engine} onChange={(e) => setEngine(e.target.value as 'local' | 'openai')}>
                  <option value="local">Whisper local</option>
                  <option value="openai">API OpenAI</option>
                </select>
                <button className="btn" type="button" disabled={!!busy} onClick={() => void onTranscribe()}>
                  Transcrire
                </button>
                <label className="btn secondary">
                  Importer un .srt
                  <input
                    type="file"
                    hidden
                    accept=".srt,application/x-subrip,text/plain"
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      e.target.value = ''
                      if (f) void onImportSrt(f)
                    }}
                  />
                </label>
              </div>
              <JobProgress job={job} types={['transcribe', 'import_srt']} />
              <p className="hint">Clic pour lire · clic droit pour corriger · SRT DaVinci / YouTube accepté.</p>
              <div className="search-row">
                <input
                  type="search"
                  placeholder="Mot-clé dans le transcript…"
                  value={query}
                  onChange={(e) => { setQuery(e.target.value); setHitIndex(0) }}
                  onKeyDown={(e) => e.key === 'Enter' && void onSearch()}
                />
                <button className="btn secondary tiny" type="button" onClick={() => void onSearch()}>
                  Chercher
                </button>
              </div>
              {query.trim() && (
                <div className="search-nav">
                  <span>{matches.length ? `${hitIndex + 1} / ${matches.length}` : '0 occurrence'}</span>
                  <button type="button" className="btn tiny" disabled={!matches.length} onClick={() => jumpHit(-1)}>↑</button>
                  <button type="button" className="btn tiny" disabled={!matches.length} onClick={() => jumpHit(1)}>↓</button>
                </div>
              )}
              <div className="transcript" ref={txRef}>
                {asset.segments.length > 0 && (
                  <i className="tx-playhead" style={{ top: txBarTop }} aria-hidden />
                )}
                {asset.segments.map((s) => {
                  const segMatches = matches
                    .map((m, i) => ({ ...m, i }))
                    .filter((m) => m.segId === s.id)
                  const isHit = matches[hitIndex]?.segId === s.id
                  const isLive = liveSegId === s.id
                  return editing?.id === s.id ? (
                    <div key={s.id} className="seg-edit">
                      <time>{formatTime(s.start)}</time>
                      <textarea
                        value={draft}
                        autoFocus
                        rows={3}
                        onChange={(e) => setDraft(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') setEditing(null)
                          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                            e.preventDefault()
                            void saveSegment()
                          }
                        }}
                      />
                      <div className="row" style={{ justifyContent: 'flex-start' }}>
                        <button className="btn tiny" type="button" onClick={() => void saveSegment()}>
                          Enregistrer
                        </button>
                        <button className="btn secondary tiny" type="button" onClick={() => setEditing(null)}>
                          Annuler
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      key={s.id}
                      type="button"
                      ref={(el) => { segRefs.current[s.id] = el }}
                      className={`seg ${segMatches.length ? 'hit' : ''} ${isHit ? 'hit-on' : ''} ${isLive ? 'seg-now' : ''}`}
                      onClick={() => {
                        if (mediaRef.current) {
                          mediaRef.current.currentTime = s.start
                          void mediaRef.current.play()
                        }
                      }}
                      onContextMenu={(e) => {
                        e.preventDefault()
                        setMenu({ x: e.clientX, y: e.clientY, seg: s })
                      }}
                    >
                      <time>{formatTime(s.start)}</time>
                      {segMatches.length
                        ? highlightRanges(
                            s.text,
                            segMatches.map((m) => ({ start: m.start, end: m.end, current: m.i === hitIndex })),
                          ).map((node, i) =>
                            node.mark ? (
                              <mark key={i} className={node.current ? 'cur' : undefined}>{node.text}</mark>
                            ) : (
                              <span key={i}>{node.text}</span>
                            ),
                          )
                        : s.text}
                    </button>
                  )
                })}
                {asset.segments.length === 0 && (
                  <p style={{ color: 'var(--muted)' }}>Pas encore de transcript.</p>
                )}
              </div>
            </div>

            <div className="card section">
              <h2>Cibles plateformes</h2>
              {gains.length > 0 && (
                <div className="gain-spark" title="Courbe de gain appliquée par zone">
                  {gains.filter((_, i) => i % Math.ceil(gains.length / 60) === 0).map((g, i) => (
                    <i key={i} style={{ height: `${Math.min(100, Math.abs(g) * 6 + 8)}%` }} />
                  ))}
                </div>
              )}
              <div className="targets">
                {profiles.map((p) => (
                  <div className="target" key={p.id}>
                    <div>
                      <b>{p.label}</b>
                      <div className="delta">
                        {p.target_lufs} LUFS · écart {deltaLufs(asset.integrated_lufs, p.target_lufs)}
                      </div>
                    </div>
                    <button className="btn tiny" type="button" disabled={!!busy} onClick={() => void onLevel(p.id)}>
                      Nivellement
                    </button>
                  </div>
                ))}
              </div>
              <JobProgress job={job} types={['level']} />
            </div>

            {asset.exports.length > 0 && (
              <div className="card section">
                <h2>Livraisons</h2>
                <p className="hint">Téléchargées automatiquement dès qu’elles sont prêtes.</p>
                <ul className="export-list">
                  {asset.exports.map((ex) => (
                    <li key={ex.id}>
                      <a href={ex.download_url} download>
                        {ex.kind === 'clip' ? 'Extrait' : 'Fichier'} · {ex.profile_id}
                        {ex.after_lufs != null ? ` · ${ex.after_lufs.toFixed(1)} LUFS` : ''}
                      </a>
                      {(ex.extra_urls ?? []).map((u, i) => (
                        <a key={u} href={u} download>
                          {' '}
                          · extra {i + 1}
                        </a>
                      ))}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {job?.status === 'error' && job.error && <p className="err">{job.error}</p>}
          </aside>
        </div>
      )}

      {menu && (
        <div
          className="ctx"
          style={{ left: menu.x, top: menu.y }}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            onClick={() => {
              setEditing(menu.seg)
              setDraft(menu.seg.text)
              setMenu(null)
            }}
          >
            Modifier
          </button>
          <button
            type="button"
            onClick={() => {
              if (mediaRef.current) {
                mediaRef.current.currentTime = menu.seg.start
                void mediaRef.current.play()
              }
              setMenu(null)
            }}
          >
            Lire ici
          </button>
        </div>
      )}
    </div>
  )
}

function Waveform({
  peaks,
  clip,
  duration,
}: {
  peaks: number[]
  clip: Clip | null
  duration: number
}) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const w = (canvas.width = canvas.clientWidth * 2)
    const h = (canvas.height = 320)
    ctx.clearRect(0, 0, w, h)
    ctx.fillStyle = '#c4923a'
    const n = peaks.length || 1
    const bar = w / n
    peaks.forEach((p, i) => {
      const bh = Math.max(2, p * h * 0.9)
      ctx.globalAlpha = 0.85
      ctx.fillRect(i * bar, (h - bh) / 2, Math.max(1, bar - 1), bh)
    })
    if (clip && duration > 0) {
      ctx.globalAlpha = 0.25
      ctx.fillStyle = '#efe6d6'
      const x0 = (clip.start / duration) * w
      const x1 = (clip.end / duration) * w
      ctx.fillRect(x0, 0, x1 - x0, h)
    }
  }, [peaks, clip, duration])
  return <canvas ref={ref} />
}
