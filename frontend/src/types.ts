export type Profile = {
  id: string
  label: string
  description: string
  target_lufs: number
  true_peak: number
  leveling_amount: number
  aspect: string
  export_audio_extra: boolean
}

export type Clip = {
  id: string
  start: number
  end: number
  score: number
  hook: string
  excerpt: string
  thumb_url: string | null
}

export type Segment = {
  id: number
  start: number
  end: number
  text: string
}

export type FaceTracker = {
  id: string
  nx: number
  ny: number
  t: number
}

export type Asset = {
  id: string
  title: string
  kind: 'video' | 'audio'
  source: string
  status: string
  duration: number
  width: number | null
  height: number | null
  integrated_lufs: number | null
  true_peak: number | null
  lra: number | null
  loudness: {
    windows?: Array<{
      start: number
      end: number
      lufs: number | null
      silence: boolean
    }>
    short_term_min?: number
    short_term_max?: number
  } | null
  waveform: number[]
  media_url: string
  poster_url: string | null
  has_proxy: boolean
  trackers: FaceTracker[]
  segments: Segment[]
  clips: Clip[]
  exports: Array<{
    id: string
    profile_id: string
    kind: string
    download_url: string
    extra_urls?: string[]
    after_lufs: number | null
    clip_start: number | null
    clip_end: number | null
  }>
}

export type Job = {
  id: string
  asset_id: string | null
  type: string
  status: 'queued' | 'running' | 'done' | 'error'
  progress: number
  message: string | null
  error: string | null
  result: Record<string, unknown> | null
}

export type RssInspect = {
  type: 'rss'
  title: string
  episodes: Array<{ title: string; url: string; published?: string; duration?: number }>
}

export type UrlInspect =
  | RssInspect
  | { type: 'extractor' | 'direct'; title: string; url: string; duration?: number }
