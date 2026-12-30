/** The screens, as functions from data to layout. */
import { getTextWidth } from '@evenrealities/pretext'
import type { Agent, Item } from './api'
import { BRIGHT, DIM, heightFor, innerWidth, type Area, type Brightness, type Layout } from './layout'
import { center, duration, oneLine, right, wrap } from './text'

const W = 576
const CARD = { pad: 8, border: 7 }
const TOP = 38 // first row under the title
const FULL = innerWidth(W, 4)
const CARD_TEXT = innerWidth(W, CARD.pad, CARD.border)

export const READER = { width: FULL, lines: 7 }
export const REVIEW = { width: CARD_TEXT, lines: 5 }

const plainArea = (id: string, x: number, y: number, w: number, lines: number, text: string, bright: Brightness): Area =>
  ({ id, x, y, w, h: heightFor(lines, 4), pad: 4, border: 0, text, bright })
const card = (id: string, x: number, y: number, w: number, lines: number, text: string, bright: Brightness = BRIGHT): Area =>
  ({ id, x, y, w, h: heightFor(lines, CARD.pad, CARD.border), ...CARD, text, bright })

const titleBar = (title: string, aside = ''): Area[] => [
  plainArea('title', 0, 0, 416, 1, oneLine(title, 408), BRIGHT),
  plainArea('aside', 416, 0, 160, 1, right(oneLine(aside, 150), 150), DIM),
]
const hintBar = (text: string, x = 0): Area => plainArea('hint', x, 247, W - x, 1, text, DIM)

// -- home ---------------------------------------------------------------------

export function home(status: string, request: string, answer: string): Layout {
  const x = 180
  const w = W - x
  const inner = innerWidth(w, 4)
  const last = request || answer
    ? [request && oneLine(`You: ${request}`, inner), ...wrap(answer, inner).slice(0, answer ? 2 : 0).map((l) => oneLine(l, inner))].filter(Boolean).join('\n')
    : 'Ask for anything.'
  return {
    logo: { x: 34, y: 78 },
    areas: [
      plainArea('title', x, 46, w, 1, oneLine(status, inner), BRIGHT),
      plainArea('last', x, 82, w, 3, last, DIM),
      { ...card('talk', x, 184, 166, 1, center('Tap to talk', innerWidth(166, CARD.pad, CARD.border))), capture: true },
      hintBar(answer ? 'Swipe for the last answer' : ' ', x),
    ],
  }
}

// -- live ---------------------------------------------------------------------

export interface LiveData {
  title: string
  time: string
  /** Oldest first, already limited to the agent being looked at. */
  items: Item[]
  agents: Agent[]
  /** 0 for all of them, otherwise a position in `agents` counted from 1. */
  selected: number
  nameOf(id: string): string
}

const MARK = { running: '●', done: '○', failed: '×', stopped: '○' }
/** Marks have different widths; this keeps the words after them in line. */
const mark = (symbol: string, width = 25) => symbol + ' '.repeat(Math.round((width - getTextWidth(symbol)) / 5))

export function live(d: LiveData): Layout {
  const column = d.agents.length > 1 ? 172 : 0
  const x = column ? column + 8 : 0
  const w = W - x
  const inner = innerWidth(w, CARD.pad, CARD.border)
  const lineWidth = innerWidth(w, 4)
  const now = current(d)
  const below = now.writing ? wrap(now.writing, lineWidth).slice(-4) : history(d, now.item, lineWidth, 4)
  const areas: Area[] = [
    ...titleBar(d.title, d.time),
    card('now', x, TOP, w, 2, oneLine(now.label, inner)),
    { ...plainArea('detail', x + 5, TOP + 32, w - 10, 1, oneLine(now.detail, inner) || ' ', DIM) },
    { ...plainArea('steps', x, 120, w, 4, below.join('\n') || ' ', now.writing ? BRIGHT : DIM), capture: true },
    hintBar(column ? 'Tap to talk     Swipe to switch agent' : 'Tap to talk', x),
  ]
  if (column) areas.push(card('agents', 0, TOP, column, 7, agentColumn(d, innerWidth(column, CARD.pad, CARD.border)), BRIGHT))
  return { areas }
}

function agentColumn({ agents, selected }: LiveData, width: number): string {
  const rows = ['All', ...agents.map((a) => a.name)].map((name, i) => {
    const symbol = i === selected ? '▶' : i ? MARK[agents[i - 1].status] : ' '
    return oneLine(mark(symbol) + name, width, true)
  })
  // Seven fit: keep the selected one in sight.
  const from = Math.max(0, Math.min(selected - 3, rows.length - 7))
  return rows.slice(from, from + 7).join('\n')
}

/** The one thing happening right now. */
function current(d: LiveData): { label: string; detail: string; item?: Item; writing?: string } {
  const agent = d.agents[d.selected - 1]
  const running = new Set(d.agents.filter((a) => a.status === 'running').map((a) => a.id))
  const who = (id: string) => (!agent && d.agents.length > 1 ? `${d.nameOf(id)}: ` : '')
  const step = d.items.findLast((i) => i.kind === 'tool' && i.state === 'running' && running.has(i.agent))
  if (step) return { label: `▶ ${who(step.agent)}${step.label ?? step.text}`, detail: step.detail ?? '', item: step }
  if (agent && agent.status !== 'running') {
    const label = { done: '○ Finished', failed: '× Failed', stopped: '○ Stopped' }[agent.status]
    const answer = d.items.findLast((i) => i.kind === 'answer' || i.kind === 'error')
    return { label, detail: '', writing: answer?.text, item: answer }
  }
  const last = d.items.at(-1)
  if (last?.kind === 'text' && running.has(last.agent)) {
    return { label: `▶ ${who(last.agent)}Writing`, detail: '', item: last, writing: last.text }
  }
  const request = d.items.findLast((i) => i.kind === 'you')
  return { label: '◌ Thinking', detail: request ? `You: ${request.text}` : '' }
}

/** Results that only say it worked. */
const NOTHING = /^(ok|done|started|success)\.?$/i

/** What came before, newest first, so the latest sits next to the card. */
function history(d: LiveData, skip: Item | undefined, width: number, max: number): string[] {
  const lines: string[] = []
  const several = !d.selected && d.agents.length > 1
  let newest = true
  for (const item of d.items.toReversed()) {
    if (lines.length >= max) break
    if (item === skip || item.kind === 'you') continue
    const who = several && item.agent !== 'orchestrator' ? `${d.nameOf(item.agent)}: ` : ''
    if (item.kind === 'tool') {
      const symbol = { ok: '•', error: '×', running: '▶' }[item.state ?? 'ok']
      lines.push(oneLine(`${mark(symbol)}${who}${item.label ?? item.text}   ${item.detail ?? ''}`, width, true))
      // Results only where they matter: the latest one, and what went wrong.
      if (item.out && !NOTHING.test(item.out) && (newest || item.state === 'error')) lines.push(oneLine(`${mark('')}└ ${item.out}`, width, true))
    } else {
      const symbol = item.kind === 'error' ? '×' : '•'
      lines.push(oneLine(`${mark(symbol)}${who}${item.text}`, width, true))
    }
    newest = false
  }
  return lines.slice(0, max)
}

/** Everything, for the reader. */
export function transcript(items: Item[], nameOf: (id: string) => string): string {
  let speaker = ''
  return items.flatMap((i) => {
    const heading = i.agent !== speaker && i.agent !== 'orchestrator' ? [`── ${nameOf(i.agent)} ──`] : []
    speaker = i.agent
    if (i.kind === 'tool') {
      const symbol = { ok: '•', error: '×', running: '▶' }[i.state ?? 'ok']
      return [...heading, `${symbol} ${i.label ?? i.text} ${i.detail ?? ''}`.trim(), ...(i.out ? [`└ ${i.out}`] : [])]
    }
    return [...heading, { you: 'You: ', error: '× ', text: '', answer: '' }[i.kind] + i.text]
  }).join('\n')
}

// -- talking ------------------------------------------------------------------

const BARS = '▁▂▃▄▅▆▇█'
export const METER_BARS = 27

/** `levels` are 0 to 1, oldest first. */
export function dictation(d: { heard: string; levels: number[]; time: string; checking: boolean; placeholder: string; trouble: string }): Layout {
  const lines = wrap(d.heard + (d.checking ? '' : '▌'), CARD_TEXT)
  const bars = [...Array(METER_BARS).fill(0), ...d.levels].slice(-METER_BARS)
  return {
    areas: [
      ...titleBar(d.checking ? '○ Checking' : '● Listening', d.time),
      plainArea('meter', 8, TOP - 2, W - 16, 1, d.checking ? ' ' : bars.map((l) => BARS[Math.round(l * 7)]).join(''), DIM),
      // The end is what you just said.
      { ...card('heard', 0, 74, W, 5, d.heard ? lines.slice(-5).join('\n') : d.placeholder), capture: true },
      hintBar(d.trouble || (d.checking ? ' ' : 'Tap when done     Double-tap to cancel')),
    ],
  }
}

/** Text to approve, with buttons. `selected` is -1 while there is more to read. */
export function choice(d: { title: string; aside: string; text: string; options: string[]; selected: number; more: string }): Layout {
  const pad = 5
  const gap = 8
  const widths = d.options.map((o) => getTextWidth(o) + 25 + 8 + 2 * (pad + 1))
  const each = Math.floor((W - gap * (d.options.length - 1)) / d.options.length)
  const fits = widths.reduce((a, b) => a + b, gap * (widths.length - 1)) <= W
  let x = 0
  const buttons = d.options.map((option, i): Area => {
    const w = fits ? widths[i] : each
    const on = i === d.selected
    const area: Area = {
      id: `option${i}`, x, y: 202, w, h: heightFor(1, pad, 1), pad, border: CARD.border, bright: on ? BRIGHT : DIM,
      text: oneLine(`${mark(on ? '▶' : ' ')}${option}`, innerWidth(w, pad, 1), true),
    }
    x += w + gap
    return area
  })
  return {
    areas: [
      ...titleBar(d.title, d.aside),
      { ...card('text', 0, TOP, W, REVIEW.lines, d.text), capture: true },
      ...buttons,
      ...(d.more ? [hintBar(d.more)] : []),
    ],
  }
}

/** Do these labels show in full on their buttons? */
export function labelsFit(options: string[]): boolean {
  const each = Math.floor((W - 8 * (options.length - 1)) / options.length)
  return options.every((o) => getTextWidth(o) + 25 + 8 + 12 <= each)
}

// -- reading and messages -------------------------------------------------------

export function reader(d: { title: string; pages: string[]; page: number }): Layout {
  const n = d.pages.length
  const dots = n < 2 ? '' : n <= 6 ? d.pages.map((_, i) => (i === d.page ? '●' : '○')).join(' ') : `${d.page + 1} / ${n}`
  return {
    areas: [
      { ...plainArea('title', 0, 0, 416, 1, oneLine(d.title, 408), DIM) },
      plainArea('aside', 416, 0, 160, 1, right(dots, 150), BRIGHT),
      { ...plainArea('body', 0, TOP, W, READER.lines, d.pages[d.page], BRIGHT), capture: true },
      hintBar('Tap to talk     Double-tap to go back'),
    ],
  }
}

export function message(text: string): Layout {
  const w = 420
  const inner = innerWidth(w, 12, CARD.border)
  const lines = wrap(text, inner).slice(0, 3)
  if (lines.length === 1) lines.unshift('')
  return { areas: [{
    id: 'message', x: (W - w) / 2, y: 86, w, h: heightFor(3, 12, CARD.border), pad: 12, border: CARD.border,
    text: center(lines.join('\n'), inner), bright: BRIGHT, capture: true,
  }] }
}

/** Nothing for the first few seconds, when "0s" would only be noise. */
export const elapsed = (seconds: number) => (seconds < 5 ? '' : duration(seconds))
