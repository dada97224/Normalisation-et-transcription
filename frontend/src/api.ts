import type { Asset, Job, Profile, UrlInspect } from './types'

async function parseError(res: Response): Promise<string> {
  try {
    const data = await res.json()
    return data.detail || JSON.stringify(data)
  } catch {
    return res.statusText
  }
}

export async function getProfiles(): Promise<Profile[]> {
  const res = await fetch('/api/profiles')
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function inspectUrl(url: string): Promise<UrlInspect> {
  const res = await fetch('/api/ingest/inspect', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function uploadFile(file: File): Promise<{ asset_id: string; job_id: string }> {
  if (file.size > 400 * 1024 * 1024) {
    throw new Error(
      'Rush trop lourd pour le glisser-déposer. Collez le chemin Windows complet du fichier (explorateur → Maj+clic droit → Copier en tant que chemin).',
    )
  }
  const body = new FormData()
  body.append('file', file)
  const res = await fetch('/api/assets/upload', { method: 'POST', body })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function importLocalPath(path: string): Promise<{ asset_id: string; job_id: string }> {
  const res = await fetch('/api/assets/from-path', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function importUrl(url: string): Promise<{ asset_id: string; job_id: string }> {
  const res = await fetch('/api/assets/from-url', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function importRssEpisode(url: string): Promise<{ asset_id: string; job_id: string }> {
  const res = await fetch('/api/assets/from-rss', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function getAsset(id: string): Promise<Asset> {
  const res = await fetch(`/api/assets/${id}`)
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function getJob(id: string): Promise<Job> {
  const res = await fetch(`/api/jobs/${id}`)
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function startLevel(assetId: string, profileId: string) {
  const res = await fetch(`/api/assets/${assetId}/level`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ profile_id: profileId }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json() as Promise<{ job_id: string }>
}

export async function startTranscribe(assetId: string, engine: 'local' | 'openai', clipCount = 4) {
  const res = await fetch(`/api/assets/${assetId}/transcribe`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ engine, clip_count: clipCount }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json() as Promise<{ job_id: string }>
}

export async function importSrt(assetId: string, file: File, clipCount = 4) {
  const body = new FormData()
  body.append('file', file)
  body.append('clip_count', String(clipCount))
  const res = await fetch(`/api/assets/${assetId}/transcript/srt`, { method: 'POST', body })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json() as Promise<{ job_id: string }>
}

export async function searchAsset(assetId: string, q: string) {
  const res = await fetch(`/api/assets/${assetId}/search?q=${encodeURIComponent(q)}`)
  if (!res.ok) throw new Error(await parseError(res))
  return res.json() as Promise<{ hits: Array<{ start: number; end: number; excerpt: string }> }>
}

export async function rescoreClips(assetId: string, query: string, clipCount = 4): Promise<Asset> {
  const res = await fetch(`/api/assets/${assetId}/clips/rescore`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, clip_count: clipCount }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function exportClip(
  assetId: string,
  profileId: string,
  start: number,
  end: number,
  subtitleStyle = 'none',
  reframeFaces = false,
  trackers: Array<{ id: string; nx: number; ny: number; t: number }> = [],
) {
  const res = await fetch(`/api/assets/${assetId}/clips/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      profile_id: profileId,
      start,
      end,
      subtitle_style: subtitleStyle,
      reframe_faces: reframeFaces,
      trackers,
    }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json() as Promise<{ job_id: string }>
}

export async function saveTrackers(
  assetId: string,
  trackers: Array<{ id: string; nx: number; ny: number; t: number }>,
): Promise<Asset> {
  const res = await fetch(`/api/assets/${assetId}/trackers`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ trackers }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function ensureProxy(assetId: string) {
  const res = await fetch(`/api/assets/${assetId}/proxy`, { method: 'POST' })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json() as Promise<{ job_id: string | null; ready: boolean }>
}

export async function getSubtitleStyles(): Promise<Array<{ id: string; label: string }>> {
  const res = await fetch('/api/subtitle-styles')
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function updateClipBounds(clipId: string, start: number, end: number): Promise<Asset> {
  const res = await fetch(`/api/clips/${clipId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ start, end }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function updateSegment(assetId: string, segmentId: number, text: string): Promise<Asset> {
  const res = await fetch(`/api/assets/${assetId}/segments/${segmentId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export function pollJob(jobId: string, onTick: (job: Job) => void): Promise<Job> {
  return new Promise((resolve, reject) => {
    const tick = async () => {
      try {
        const job = await getJob(jobId)
        onTick(job)
        if (job.status === 'done') resolve(job)
        else if (job.status === 'error') reject(new Error(job.error || 'Tâche en échec'))
        else setTimeout(tick, 900)
      } catch (err) {
        reject(err)
      }
    }
    void tick()
  })
}
