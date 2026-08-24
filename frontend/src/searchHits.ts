import type { Segment } from './types'

export type TextMatch = {
  segId: number
  time: number
  start: number
  end: number
}

function fold(value: string) {
  return value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

function termsOf(query: string) {
  return fold(query)
    .split(/\s+/)
    .map((t) => t.trim())
    .filter((t) => t.length > 0)
}

/** Occurrences à surligner et à parcourir (flèches). */
export function collectMatches(segments: Segment[], query: string): TextMatch[] {
  const terms = termsOf(query)
  if (!terms.length) return []
  const phrase = terms.join(' ')
  const out: TextMatch[] = []
  for (const seg of segments) {
    const ranges = rangesIn(seg.text, phrase)
    const use = ranges.length ? ranges : terms.flatMap((t) => rangesIn(seg.text, t))
    // Un segment n'entre dans la nav que s'il contient tous les termes
    const hay = fold(seg.text)
    if (!terms.every((t) => hay.includes(t))) continue
    const unique = ranges.length ? ranges : _dedupe(use)
    for (const [start, end] of unique) {
      out.push({ segId: seg.id, time: seg.start, start, end })
    }
  }
  return out
}

function rangesIn(text: string, needle: string): Array<[number, number]> {
  if (!needle) return []
  const chars = Array.from(text)
  let folded = ''
  const map: number[] = []
  chars.forEach((ch, i) => {
    const f = fold(ch)
    for (let k = 0; k < f.length; k += 1) {
      folded += f[k]
      map.push(i)
    }
  })
  const ranges: Array<[number, number]> = []
  let from = 0
  while (from <= folded.length - needle.length) {
    const idx = folded.indexOf(needle, from)
    if (idx < 0) break
    const startChar = map[idx]
    const lastChar = map[idx + needle.length - 1]
    const start = chars.slice(0, startChar).join('').length
    const end = chars.slice(0, lastChar + 1).join('').length
    ranges.push([start, end])
    from = idx + Math.max(1, needle.length)
  }
  return ranges
}

function _dedupe(ranges: Array<[number, number]>) {
  const seen = new Set<string>()
  const out: Array<[number, number]> = []
  for (const r of ranges) {
    const k = `${r[0]}:${r[1]}`
    if (seen.has(k)) continue
    seen.add(k)
    out.push(r)
  }
  return out.sort((a, b) => a[0] - b[0])
}

export function highlightRanges(
  text: string,
  ranges: Array<{ start: number; end: number; current?: boolean }>,
) {
  const ordered = [...ranges].sort((a, b) => a.start - b.start)
  const nodes: Array<{ text: string; mark?: boolean; current?: boolean }> = []
  let cursor = 0
  for (const r of ordered) {
    const start = Math.max(0, r.start)
    const end = Math.min(text.length, r.end)
    if (end <= cursor) continue
    if (start > cursor) nodes.push({ text: text.slice(cursor, start) })
    nodes.push({ text: text.slice(Math.max(cursor, start), end), mark: true, current: r.current })
    cursor = end
  }
  if (cursor < text.length) nodes.push({ text: text.slice(cursor) })
  return nodes
}
