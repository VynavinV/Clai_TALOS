/** What a screen is made of: text areas and pictures at fixed places. */
export type Brightness = 0 | 1 | 2 | 3 | 4
/** Two levels apart, or the difference doesn't show on the glasses. */
export const BRIGHT: Brightness = 4
export const DIM: Brightness = 2

export interface Area {
  id: string
  x: number; y: number; w: number; h: number
  pad: number
  /** 0 for none, up to 15 for the brightest line. */
  border: number
  text: string
  bright: Brightness
  /** Receives taps and swipes. Exactly one area per screen. */
  capture?: boolean
}
export interface Picture {
  x: number; y: number; w: number; h: number
  /** 'logo', a base64 PNG, or '' for nothing yet. */
  src: string
}
/** At most 8 areas and 4 pictures. */
export interface Layout { areas: Area[]; pictures?: Picture[] }

export const LINE = 27
export const LOGO = 112

/** Text that exactly fills an area gets a scroll bar, which then eats swipes. */
const SPARE = 6
const frameOf = (pad: number, border: number) => 2 * (pad + (border ? 1 : 0))

export const heightFor = (lines: number, pad: number, border = 0) => lines * LINE + frameOf(pad, border) + SPARE
export const innerWidth = (w: number, pad: number, border = 0) => w - frameOf(pad, border)

/** Same places and borders: only words, brightness and pictures differ, which
 *  the glasses can change without blinking. */
export const structure = ({ areas, pictures = [] }: Layout) => JSON.stringify([
  areas.map(({ text: _text, bright: _bright, ...place }) => place),
  pictures.map(({ src: _src, ...place }) => place),
])
