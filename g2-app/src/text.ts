/** Text layout with the glasses' real font metrics, so nothing wraps or
 *  scrolls in a way we didn't choose. */
import { getTextWidth, pxTruncate } from '@evenrealities/pretext'

export const WIDTH = 560
export const BODY_LINES = 7

/** Break text into lines no wider than `width`. */
export function wrap(text: string, width = WIDTH): string[] {
  const out: string[] = []
  for (const paragraph of text.split('\n')) {
    let line = ''
    for (let word of paragraph.split(' ')) {
      const joined = line ? `${line} ${word}` : word
      if (getTextWidth(joined) <= width) { line = joined; continue }
      if (line) out.push(line)
      // A single word wider than the display (a URL, a path): split it.
      while (getTextWidth(word) > width) {
        let cut = word.length - 1
        while (cut > 1 && getTextWidth(word.slice(0, cut)) > width) cut = Math.min(cut - 1, Math.floor(cut * 0.9))
        out.push(word.slice(0, cut))
        word = word.slice(cut)
      }
      line = word
    }
    out.push(line)
  }
  return out
}

export function pages(text: string, lines = BODY_LINES): string[] {
  const all = wrap(text)
  const out: string[] = []
  for (let i = 0; i < all.length; i += lines) out.push(all.slice(i, i + lines).join('\n'))
  return out
}

export const oneLine = (text: string, width = WIDTH) => pxTruncate(text.replace(/\s+/g, ' ').trim(), width)

/** Coarse on purpose: every change is a Bluetooth write. */
export function duration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds / 5) * 5)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}
