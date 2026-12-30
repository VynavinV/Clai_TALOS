/** Text layout with the glasses' real font metrics, so nothing wraps or
 *  scrolls in a way we didn't choose. */
import { getTextWidth, pxTruncate } from '@evenrealities/pretext'


/** Break text into lines no wider than `width`. */
export function wrap(text: string, width: number): string[] {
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

export function pages(text: string, width: number, lines: number): string[] {
  const all = wrap(text, width)
  const out: string[] = []
  for (let i = 0; i < all.length; i += lines) out.push(all.slice(i, i + lines).join('\n'))
  return out
}

/** `keep` leaves spacing alone, for lines that are already laid out. */
export const oneLine = (text: string, width: number, keep = false) =>
  pxTruncate(keep ? text.replace(/\n/g, ' ').trimEnd() : text.replace(/\s+/g, ' ').trim(), width)

/** The glasses only align left, so other alignments are made of spaces. */
const SPACE = getTextWidth(' ')
const indent = (text: string, px: number) => ' '.repeat(Math.max(0, Math.floor(px / SPACE))) + text
export const right = (text: string, width: number) => indent(text, width - getTextWidth(text))
export const center = (text: string, width: number) =>
  text.split('\n').map((line) => indent(line, (width - getTextWidth(line)) / 2)).join('\n')

/** Coarse on purpose: every change is a Bluetooth write. */
export function duration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds / 5) * 5)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}
