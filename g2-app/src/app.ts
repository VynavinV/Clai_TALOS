/** Screens and gestures. Knows nothing about the SDK, so it runs in tests. */
import { ApiError, type Agent, type Api, type FeedState, type Item, type Prompt } from './api'
import { BODY_LINES, duration, oneLine, pages, wrap } from './text'

/** `bright` lifts the footer when it holds a choice rather than a hint. */
export interface Frame { header: string; body: string; footer: string; bright?: boolean }
export interface Mic { start(): Promise<boolean>; stop(): Promise<void> }
export type Gesture = 'tap' | 'double' | 'up' | 'down'
export const MENU = { read: 1, stop: 2 } as const

type Screen =
  | { name: 'live' }
  | { name: 'read'; title: string; pages: string[]; page: number }
  | { name: 'listening'; since: number }
  | { name: 'working'; label: string }
  | { name: 'choose'; purpose: 'send' | 'prompt'; title: string; pages: string[]; options: string[]; pos: number; shown: number; text: string; prompt?: Prompt }
  | { name: 'notice'; text: string; until: number }

const MAX_ITEMS = 300
const MAX_RECORDING_MS = 60_000
/** A question can appear just as you tap for something else. */
const PROMPT_GUARD_MS = 1000

export class App {
  private screen: Screen = { name: 'live' }
  private view = 0 // 0 = everything, 1.. = one agent
  private viewId = ''
  private feed: FeedState | null = null
  private items = new Map<number, Item>()
  private seenAnswer = 0
  private audio: Uint8Array[] = []
  private clockOffset = 0
  private answered = new Set<string>()
  offline = ''

  constructor(
    private api: Api,
    private mic: Mic,
    private draw: (frame: Frame) => void,
    private exit: () => void,
    private now: () => number = Date.now,
  ) {}

  // -- data ----------------------------------------------------------------

  update(state: FeedState): void {
    const fresh = this.feed?.boot !== state.boot
    if (fresh) { this.items.clear(); this.seenAnswer = 0 }
    for (const item of state.items) this.items.set(item.id, item)
    for (const id of [...this.items.keys()].slice(0, -MAX_ITEMS)) this.items.delete(id)
    this.feed = state
    this.offline = ''
    this.clockOffset = state.now * 1000 - this.now()

    // Keep looking at the same agent when the list reorders.
    if (this.viewId) {
      const index = state.agents.findIndex((a) => a.id === this.viewId)
      this.view = index + 1
      if (index < 0) this.viewId = ''
    }

    const answer = this.lastAnswer()
    if (fresh) this.seenAnswer = answer?.id ?? 0 // don't replay history on launch
    if (this.screen.name === 'choose' && this.screen.prompt && !state.prompts.some((p) => p.id === (this.screen as any).prompt.id)) {
      this.notice('Answered elsewhere, or timed out')
    }
    this.settle()
    this.render()
  }

  /** Bring up whatever is waiting once the current screen allows it. */
  private settle(): void {
    const { name } = this.screen
    const prompt = this.feed?.prompts.find((p) => !this.answered.has(p.id))
    if (prompt && (name === 'live' || name === 'read' || name === 'notice')) return this.ask(prompt)
    const answer = this.lastAnswer()
    if (answer && answer.id > this.seenAnswer && !this.feed?.busy && name === 'live') {
      this.seenAnswer = answer.id
      this.read('Clai', answer.text, 'start')
    }
  }

  setOffline(message: string): void { this.offline = message; this.render() }

  private lastAnswer(): Item | undefined {
    return [...this.items.values()].reverse().find((i) => i.kind === 'answer' && i.agent === 'orchestrator')
  }

  private get agents(): Agent[] { return this.feed?.agents ?? [] }

  // -- input ---------------------------------------------------------------

  async gesture(g: Gesture): Promise<void> {
    const s = this.screen
    switch (s.name) {
      case 'live':
        if (g === 'tap') return this.listen()
        if (g === 'double') return this.exit()
        this.switchView(g === 'down' ? 1 : -1)
        break
      case 'read':
        if (g === 'tap') return this.listen()
        if (g === 'double') this.screen = { name: 'live' }
        else s.page = clamp(s.page + (g === 'down' ? 1 : -1), 0, s.pages.length - 1)
        break
      case 'listening':
        if (g === 'tap') return this.finishRecording()
        if (g === 'double') { await this.stopMic(); this.screen = { name: 'live' } }
        break
      case 'choose':
        if (s.purpose === 'prompt' && g === 'tap' && this.now() - s.shown < PROMPT_GUARD_MS) return
        if (g === 'double') {
          // Leaves a question unanswered rather than guessing "no".
          if (s.prompt) this.answered.add(s.prompt.id)
          this.screen = { name: 'live' }
        } else if (g === 'tap' && s.pos >= s.pages.length - 1) return this.choose(s)
        else s.pos = clamp(s.pos + (g === 'up' ? -1 : 1), 0, s.pages.length - 1 + s.options.length - 1)
        break
      case 'notice':
        this.screen = { name: 'live' }
        break
    }
    this.render()
  }

  async menu(id: number): Promise<void> {
    if (this.screen.name === 'listening') await this.stopMic()
    if (id === MENU.read) {
      const agent = this.agents[this.view - 1]
      const text = this.visibleItems().map((i) => prefix(i) + i.text).join('\n')
      this.read(agent?.name ?? 'Everything', text || 'Nothing yet.', 'end')
      this.render()
    }
    if (id === MENU.stop) {
      await this.busy('Stopping', async () => {
        const r = await this.api.stop()
        this.notice(r.run_stopped || r.agents_stopped ? 'Everything stopped' : 'Nothing was running')
      })
    }
  }

  audioChunk(pcm: Uint8Array): void {
    if (this.screen.name === 'listening') this.audio.push(pcm.slice())
  }

  /** The app is leaving the foreground: never leave the mic open. */
  async background(): Promise<void> {
    if (this.screen.name !== 'listening') return
    await this.stopMic()
    this.screen = { name: 'live' }
  }

  tick(): void {
    if (this.screen.name === 'notice' && this.now() >= this.screen.until) this.screen = { name: 'live' }
    if (this.screen.name === 'listening' && this.now() - this.screen.since >= MAX_RECORDING_MS) void this.finishRecording()
    this.settle()
    this.render()
  }

  // -- actions -------------------------------------------------------------

  private switchView(step: number): void {
    this.view = (this.view + step + this.agents.length + 1) % (this.agents.length + 1)
    this.viewId = this.agents[this.view - 1]?.id ?? ''
  }

  private read(title: string, text: string, from: 'start' | 'end'): void {
    const p = pages(text)
    this.screen = { name: 'read', title, pages: p, page: from === 'end' ? p.length - 1 : 0 }
  }

  private notice(text: string): void { this.screen = { name: 'notice', text, until: this.now() + 3000 } }

  private async listen(): Promise<void> {
    this.audio = []
    const screen: Screen = { name: 'listening', since: this.now() }
    this.screen = screen
    this.render()
    if (!(await this.mic.start()) && this.screen === screen) this.notice("Couldn't open the microphone")
    this.render()
  }

  private async stopMic(): Promise<void> { await this.mic.stop() }

  private async finishRecording(): Promise<void> {
    await this.busy('Working out what you said', async () => {
      await this.stopMic()
      const text = await this.api.transcribe(concat(this.audio))
      this.audio = []
      if (!text.trim()) return this.notice("Didn't catch that. Tap to try again.")
      const options = this.feed?.busy ? ['Add to this task', 'Replace it', 'Redo'] : ['Send', 'Redo']
      this.screen = { name: 'choose', purpose: 'send', title: 'You said', pages: pages(text), options, pos: 0, shown: this.now(), text }
    })
  }

  private ask(prompt: Prompt): void {
    const text = prompt.title && prompt.title !== 'Decision needed' ? `${prompt.title}\n${prompt.text}` : prompt.text
    // "No" comes first so that a stray tap never approves anything.
    this.screen = {
      name: 'choose', purpose: 'prompt', title: 'Decision needed', pages: pages(text),
      options: [prompt.no_label, prompt.yes_label], pos: 0, shown: this.now(), text, prompt,
    }
  }

  private async choose(s: Extract<Screen, { name: 'choose' }>): Promise<void> {
    const index = s.pos - (s.pages.length - 1)
    if (s.prompt) {
      const prompt = s.prompt
      return this.busy('Answering', async () => {
        await this.api.answer(prompt.id, index === 1 ? 'yes' : 'no')
        this.answered.add(prompt.id)
        this.notice(`Answered: ${s.options[index]}`)
      })
    }
    if (s.options[index] === 'Redo') return this.listen()
    return this.busy('Sending', async () => {
      const r = await this.api.message(s.text, s.options[index] === 'Add to this task' ? 'add' : 'replace')
      this.view = 0
      this.viewId = ''
      if (r.result === 'started') this.screen = { name: 'live' }
      else this.notice(r.result === 'added' ? 'Added to the task' : 'Answered')
    })
  }

  private async busy(label: string, work: () => Promise<void>): Promise<void> {
    const screen: Screen = { name: 'working', label }
    this.screen = screen
    this.render()
    try {
      await work()
    } catch (error) {
      this.notice(error instanceof ApiError ? error.message : 'Something went wrong')
    }
    if (this.screen === screen) this.screen = { name: 'live' }
    this.render()
  }

  // -- drawing -------------------------------------------------------------

  private visibleItems(): Item[] {
    const id = this.agents[this.view - 1]?.id
    return [...this.items.values()].filter((i) => !id || i.agent === id).sort((a, b) => a.id - b.id)
  }

  render(): void { this.draw(this.frame()) }

  frame(): Frame {
    const s = this.screen
    switch (s.name) {
      case 'live': return this.liveFrame()
      case 'read': return {
        header: s.pages.length > 1 ? `${s.title}   ${s.page + 1}/${s.pages.length}` : s.title,
        body: s.pages[s.page],
        footer: s.pages.length > 1 ? 'Swipe for more, tap to talk' : 'Tap to talk, double-tap to go back',
      }
      case 'listening': return {
        header: '● Listening',
        body: `Speak now   ${elapsed((this.now() - s.since) / 1000)}`,
        footer: 'Tap when done, double-tap to cancel',
      }
      case 'working': return { header: this.title(), body: `${s.label}…`, footer: ' ' }
      case 'notice': return { header: this.title(), body: s.text, footer: ' ' }
      case 'choose': {
        const page = Math.min(s.pos, s.pages.length - 1)
        const selected = s.pos - (s.pages.length - 1)
        const left = s.prompt ? `   ${duration(s.prompt.expires_ts - (this.now() + this.clockOffset) / 1000)} left` : ''
        return {
          header: s.title + left,
          body: s.pages[page],
          bright: selected >= 0,
          footer: selected < 0
            ? `Swipe down for more (${page + 1}/${s.pages.length})`
            : s.options.map((o, i) => (i === selected ? `▶ ${o}` : `   ${o}`)).join('     '),
        }
      }
    }
  }

  private title(): string {
    const running = this.agents.filter((a) => a.status === 'running').length
    if (this.offline) return `○ ${this.offline}`
    if (!this.feed) return '○ Connecting'
    if (running) return `● ${running} agent${running === 1 ? '' : 's'} working`
    return this.feed.busy ? '● Working' : '○ Idle'
  }

  private liveFrame(): Frame {
    const agent = this.agents[this.view - 1]
    const several = !agent && new Set([...this.items.values()].slice(-20).map((i) => i.agent)).size > 1
    const lines: string[] = []
    for (const item of this.visibleItems().slice(-40).reverse()) {
      const name = several && item.agent !== 'orchestrator' ? `${this.nameOf(item.agent)}: ` : ''
      lines.unshift(...itemLines(item, name))
      if (lines.length >= BODY_LINES) break
    }
    const active = agent ?? this.agents.find((a) => a.status === 'running')
    const time = active?.status === 'running'
      ? `${elapsed((this.now() + this.clockOffset) / 1000 - active.started)}   `.trimStart() : ''
    const mark = { running: '●', done: '○', failed: '×', stopped: '○' }
    return {
      header: agent ? oneLine(`${mark[agent.status]} ${agent.name}: ${agent.line}`) : this.title(),
      body: lines.slice(-BODY_LINES).join('\n') || (this.offline ? 'Retrying.' : 'Nothing running. Tap and tell Clai what to do.'),
      footer: `${time}Tap to talk${this.agents.length > 1 ? ', swipe to switch agent' : ''}`,
    }
  }

  private nameOf(id: string): string {
    return this.agents.find((a) => a.id === id)?.name ?? id.replace(/^sub-(.+)-[0-9a-f]{6}$/, '$1')
  }
}

const prefix = (item: Item) => ({ you: 'You: ', tool: '> ', ok: '  ', error: '! ', text: '', answer: '' })[item.kind]

/** Tool calls get one line and results two; what the agent writes gets room. */
function itemLines(item: Item, name: string): string[] {
  const text = prefix(item) + name + item.text
  if (item.kind === 'tool') return [oneLine(text)]
  const lines = wrap(text)
  const max = item.kind === 'ok' ? 2 : item.kind === 'error' ? 3 : Infinity
  return lines.length <= max ? lines : [...lines.slice(0, max - 1), oneLine(`${lines[max - 1]} …`)]
}

/** Nothing for the first few seconds, when "0s" would only be noise. */
const elapsed = (seconds: number) => (seconds < 5 ? '' : duration(seconds))

const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n))

function concat(chunks: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0))
  let at = 0
  for (const c of chunks) { out.set(c, at); at += c.length }
  return out
}
