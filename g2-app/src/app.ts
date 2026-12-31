/** Screens and gestures. Knows nothing about the SDK, so it runs in tests. */
import { ApiError, type Agent, type Api, type Card, type Device, type FeedState, type Item, type Prompt, type Tiles } from './api'
import type { Layout } from './layout'
import { duration, pages } from './text'
import * as views from './views'

export interface Mic { start(): Promise<boolean>; stop(): Promise<void> }
export type Gesture = 'tap' | 'double' | 'up' | 'down'
export const MENU = { read: 1, stop: 2 } as const

/** One recording: what the microphone gave, and how much TALOS has. */
interface Recording {
  name: 'listening'
  id: string
  since: number
  audio: Uint8Array[]
  bytes: number
  sent: number
  heard: string
  levels: number[]
  peak: number
  drawn: number
  sending?: Promise<void>
  retryAt: number
  trouble: string
  /** The mic is closed and the final text is on its way. */
  checking: boolean
}

type Screen =
  | { name: 'live' }
  | { name: 'read'; title: string; pages: string[]; page: number }
  | { name: 'card'; id: string; page: number; since: number }
  | { name: 'devices'; list: Device[]; pos: number; switching: boolean }
  | Recording
  | { name: 'working'; label: string }
  | { name: 'choose'; title: string; pages: string[]; options: string[]; pos: number; shown: number; text: string; prompt?: Prompt; recording?: Recording }
  | { name: 'notice'; text: string; until: number }

const MAX_ITEMS = 300
const MAX_RECORDING_MS = 120_000
/** New audio worth sending while you talk: 0.3 s of 16 kHz 16-bit sound. */
const LIVE_BYTES = 9600
const METER_MS = 250
/** A question can appear just as you tap for something else. */
const PROMPT_GUARD_MS = 1000
/** Opening the app this soon after an alert is about that alert. */
const ALERT_FRESH_S = 900

type HomeOption = 'Talk' | 'Last answer' | 'Cards' | 'Smart home'

export class App {
  private screen: Screen = { name: 'live' }
  private view = 0 // 0 = everything, 1.. = one agent
  private viewId = ''
  private feed: FeedState | null = null
  private items = new Map<number, Item>()
  private seenAnswer = 0
  private cards = new Map<string, Card>()
  private seenCard = 0
  /** Pictures by card version and page, newest last. */
  private tiles = new Map<string, Tiles | 'loading'>()
  private homePos = 0
  private clockOffset = 0
  private answered = new Set<string>()
  private closed = new Set<string>()
  /** A message was just sent; its run shows up in the feed a moment later. */
  private startingUntil = 0
  offline = ''

  constructor(
    private api: Api,
    private mic: Mic,
    private draw: (layout: Layout) => void,
    private exit: () => void,
    private now: () => number = Date.now,
  ) {}

  // -- data ----------------------------------------------------------------

  update(state: FeedState): void {
    const fresh = this.feed?.boot !== state.boot
    if (fresh) { this.items.clear(); this.cards.clear(); this.seenAnswer = 0 }
    for (const item of state.items) this.items.set(item.id, item)
    for (const id of [...this.items.keys()].slice(0, -MAX_ITEMS)) this.items.delete(id)
    for (const card of state.cards ?? []) { this.cards.delete(card.id); this.cards.set(card.id, card) }
    for (const id of this.cards.keys()) if (!state.card_ids?.includes(id)) this.cards.delete(id)
    this.feed = state
    this.offline = ''
    if (state.busy) this.startingUntil = 0
    this.clockOffset = state.now * 1000 - this.now()

    // Keep looking at the same agent when the list reorders.
    if (this.viewId) {
      const index = state.agents.findIndex((a) => a.id === this.viewId)
      this.view = index + 1
      if (index < 0) this.viewId = ''
    }

    const answer = this.lastAnswer()
    if (fresh) this.seenAnswer = answer?.id ?? 0 // don't replay history on launch
    if (fresh) {
      const alert = this.newestCard((c) => c.alert && state.now - c.ts < ALERT_FRESH_S)
      this.seenCard = alert ? alert.n - 1 : this.newestCard()?.n ?? 0
    }
    if (this.screen.name === 'card' && !this.cards.has(this.screen.id)) this.screen = { name: 'live' }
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
    if (prompt && ['live', 'read', 'notice', 'card', 'devices'].includes(name)) return this.ask(prompt)
    const card = this.newestCard((c) => c.n > this.seenCard)
    if (card && ['live', 'read', 'notice', 'card'].includes(name)) {
      this.seenCard = card.n
      // An update to a card you have closed, or aren't looking at, stays put.
      if (this.screen.name === 'card' ? this.screen.id !== card.id : !this.closed.has(card.id)) return this.openCard(card)
    }
    const answer = this.lastAnswer()
    if (answer && answer.id > this.seenAnswer && !this.feed?.busy && name === 'live') {
      this.seenAnswer = answer.id
      this.startingUntil = 0
      this.readAnswer(answer)
    }
  }

  private newestCard(test: (c: Card) => boolean = () => true): Card | undefined {
    return [...this.cards.values()].reverse().find(test)
  }

  private openCard(card: Card): void {
    this.closed.delete(card.id)
    this.seenCard = Math.max(this.seenCard, card.n)
    this.screen = { name: 'card', id: card.id, page: 0, since: this.lastAnswer()?.id ?? 0 }
  }

  /** The reply that came with the card on screen. */
  private cardReply(since: number): Item | undefined {
    const answer = this.lastAnswer()
    return answer && answer.id > since && !this.feed?.busy ? answer : undefined
  }

  private leaveCard(s: Extract<Screen, { name: 'card' }>): void {
    this.closed.add(s.id)
    // A short reply was already readable under the card.
    const reply = this.cardReply(s.since)
    if (reply && views.fitsHint(reply.text)) this.seenAnswer = reply.id
    this.screen = { name: 'live' }
  }

  /** Swipe through the pages of a card, then on to the older and newer ones. */
  private turnCard(s: Extract<Screen, { name: 'card' }>, step: number): void {
    const page = s.page + step
    if (page >= 0 && page < views.cardPages(this.cards.get(s.id)!)) { s.page = page; return }
    const order = [...this.cards.keys()].reverse()
    const next = this.cards.get(order[order.indexOf(s.id) + step])
    if (!next) return
    s.id = next.id
    s.page = step > 0 ? 0 : views.cardPages(next) - 1
  }

  /** The pictures for a card page, fetched the first time they are needed. */
  private tilesFor(card: Card, page: number): Tiles | undefined {
    if (!views.isPicture(card)) return undefined
    const key = `${card.id}:${card.n}:${page}`
    const known = this.tiles.get(key)
    if (known && known !== 'loading') return known
    // Until an updated picture arrives, the one before it is still good.
    const before = [...this.tiles].reverse().find(([k, v]) => v !== 'loading' && k.startsWith(`${card.id}:`) && k.endsWith(`:${page}`))
    const meanwhile = before?.[1] as Tiles | undefined
    if (known) return meanwhile
    this.tiles.set(key, 'loading')
    for (const old of [...this.tiles.keys()].slice(0, -12)) this.tiles.delete(old)
    this.api.cardTiles(card.id, page).then(
      (tiles) => { this.tiles.set(key, tiles); this.render() },
      // Its words stay up; ask again in a while.
      () => { setTimeout(() => this.tiles.delete(key), 3000) },
    )
    return meanwhile
  }

  setOffline(message: string): void { this.offline = message; this.render() }

  private lastAnswer(): Item | undefined {
    return [...this.items.values()].reverse().find((i) => i.kind === 'answer' && i.agent === 'orchestrator')
  }

  private lastRequest(before = Infinity): Item | undefined {
    return [...this.items.values()].reverse().find((i) => i.kind === 'you' && i.id < before)
  }

  private readAnswer(answer: Item): void {
    this.read(this.lastRequest(answer.id)?.text || 'Clai', answer.text, 'start')
  }

  private get resting(): boolean { return !this.feed?.busy && this.now() >= this.startingUntil }

  private get agents(): Agent[] { return this.feed?.agents ?? [] }

  // -- input ---------------------------------------------------------------

  async gesture(g: Gesture): Promise<void> {
    const s = this.screen
    switch (s.name) {
      case 'live':
        if (g === 'double') return this.exit()
        if (this.resting) {
          const options = this.homeOptions()
          const chosen = options[Math.min(this.homePos, options.length - 1)]
          if (g !== 'tap') this.homePos = clamp(this.homePos + (g === 'down' ? 1 : -1), 0, options.length - 1)
          else if (chosen === 'Last answer') this.readAnswer(this.lastAnswer()!)
          else if (chosen === 'Cards') this.openCard(this.newestCard()!)
          else if (chosen === 'Smart home') return this.openDevices()
          else return this.listen()
        } else if (g === 'tap') return this.listen()
        else this.switchView(g === 'down' ? 1 : -1)
        break
      case 'card':
        if (g === 'tap') return this.listen()
        if (g === 'double') { this.leaveCard(s); this.settle() } else this.turnCard(s, g === 'down' ? 1 : -1)
        break
      case 'devices':
        if (g === 'double') this.screen = { name: 'live' }
        else if (g === 'tap') return this.switchDevice(s)
        else if (!s.switching) s.pos = clamp(s.pos + (g === 'down' ? 1 : -1), 0, s.list.length - 1)
        break
      case 'read':
        if (g === 'tap') return this.listen()
        if (g === 'double') this.screen = { name: 'live' }
        else s.page = clamp(s.page + (g === 'down' ? 1 : -1), 0, s.pages.length - 1)
        break
      case 'listening':
        if (g === 'tap') return this.finishRecording(s)
        if (g === 'double') { await this.stopMic(); this.screen = { name: 'live' } }
        break
      case 'choose':
        if (s.prompt && g === 'tap' && this.now() - s.shown < PROMPT_GUARD_MS) return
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
      const text = views.transcript(this.visibleItems(), (id) => this.nameOf(id))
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
    const s = this.screen
    if (s.name !== 'listening') return
    s.audio.push(pcm.slice())
    s.bytes += pcm.length
    s.peak = Math.max(s.peak, loudness(pcm))
    if (this.now() - s.drawn >= METER_MS) {
      s.levels = [...s.levels, s.peak].slice(-views.METER_BARS)
      s.peak = 0
      s.drawn = this.now()
      this.render()
    }
    this.sendLive(s)
  }

  /** The app is leaving the foreground: never leave the mic open. */
  async background(): Promise<void> {
    if (this.screen.name !== 'listening' || this.screen.checking) return
    await this.stopMic()
    this.screen = { name: 'live' }
  }

  tick(): void {
    if (this.screen.name === 'notice' && this.now() >= this.screen.until) this.screen = { name: 'live' }
    if (this.screen.name === 'listening' && this.now() - this.screen.since >= MAX_RECORDING_MS) void this.finishRecording(this.screen)
    this.settle()
    this.render()
  }

  // -- actions -------------------------------------------------------------

  private homeOptions(): HomeOption[] {
    const options: HomeOption[] = ['Talk']
    if (this.lastAnswer()) options.push('Last answer')
    if (this.cards.size) options.push('Cards')
    if (this.feed?.home) options.push('Smart home')
    return options
  }

  private async openDevices(): Promise<void> {
    await this.busy('Loading your home', async () => {
      const list = await this.api.devices()
      if (list.length) this.screen = { name: 'devices', list, pos: 0, switching: false }
      else this.notice('Home Assistant has no lights, switches or scenes to show')
    })
  }

  private async switchDevice(s: Extract<Screen, { name: 'devices' }>): Promise<void> {
    if (s.switching) return
    s.switching = true
    this.render()
    const id = s.list[s.pos].id
    try {
      s.list = await this.api.switchDevice(id)
      s.pos = Math.max(0, s.list.findIndex((d) => d.id === id))
      if (!s.list.length && this.screen === s) this.screen = { name: 'live' }
    } catch (error) {
      if (this.screen === s) this.notice(error instanceof ApiError ? error.message : 'Something went wrong')
    }
    s.switching = false
    this.render()
  }

  private switchView(step: number): void {
    this.view = (this.view + step + this.agents.length + 1) % (this.agents.length + 1)
    this.viewId = this.agents[this.view - 1]?.id ?? ''
  }

  private read(title: string, text: string, from: 'start' | 'end'): void {
    const p = pages(text, views.READER.width, views.READER.lines)
    this.screen = { name: 'read', title, pages: p, page: from === 'end' ? p.length - 1 : 0 }
  }

  private notice(text: string, ms = 2500): void { this.screen = { name: 'notice', text, until: this.now() + ms } }

  private async listen(): Promise<void> {
    const screen: Recording = {
      name: 'listening', id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`, since: this.now(),
      audio: [], bytes: 0, sent: 0, heard: '', levels: [], peak: 0, drawn: 0, retryAt: 0, trouble: '', checking: false,
    }
    this.screen = screen
    this.render()
    if (!(await this.mic.start()) && this.screen === screen) this.notice("Couldn't open the microphone")
    this.render()
  }

  private async stopMic(): Promise<void> { await this.mic.stop() }

  /** While you talk: send what's new, show what came back, repeat. */
  private sendLive(s: Recording): void {
    const ready = () => this.screen === s && !s.checking && s.bytes - s.sent >= LIVE_BYTES && this.now() >= s.retryAt
    if (s.sending || !ready()) return
    s.sending = (async () => {
      while (ready()) {
        try {
          s.heard = await this.dictate(s, false)
          s.trouble = ''
        } catch (error) {
          // The recording is safe here; the next piece of audio tries again.
          s.trouble = error instanceof ApiError && error.status !== 409 ? `${error.message}. Still recording.` : ''
          s.retryAt = this.now() + 1000
        }
        if (this.screen === s) this.render()
      }
    })().finally(() => { s.sending = undefined })
  }

  private async dictate(s: Recording, final: boolean): Promise<string> {
    const end = s.bytes
    try {
      const text = await this.api.dictate(s.id, s.sent, concat(s.audio).subarray(s.sent, end), final)
      s.sent = end
      return text.trim()
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) s.sent = 0 // TALOS restarted
      throw error
    }
  }

  private async finishRecording(s: Recording): Promise<void> {
    if (s.checking) return
    s.checking = true
    this.render()
    await this.stopMic()
    await s.sending
    let text = ''
    for (let attempt = 0; this.screen === s; attempt++) {
      try {
        text = await this.dictate(s, true)
        break
      } catch (error) {
        if (attempt === 0 && error instanceof ApiError && error.status === 409) continue
        if (this.screen !== s) return
        // Don't make anyone say it all again.
        this.review(error instanceof ApiError ? error.message : 'Something went wrong', s.heard || 'Your recording is kept.', ['Try again', 'Discard'], s)
        return this.render()
      }
    }
    if (this.screen !== s) return // cancelled meanwhile
    if (!text) this.notice("Didn't catch that. Tap to try again.")
    else this.review('Send this?', text, this.feed?.busy ? ['Add to this task', 'Replace it', 'Redo'] : ['Send', 'Redo'])
    this.render()
  }

  private review(title: string, text: string, options: string[], recording?: Recording): void {
    this.screen = {
      name: 'choose', title, pages: pages(text, views.REVIEW.width, views.REVIEW.lines),
      options, pos: 0, shown: this.now(), text, recording,
    }
  }

  private ask(prompt: Prompt): void {
    const options = [prompt.no_label, prompt.yes_label]
    let text = prompt.title && prompt.title !== 'Decision needed' ? `${prompt.title}\n${prompt.text}` : prompt.text
    // Never ask for a choice whose words are cut off.
    if (!views.labelsFit(options)) text += `\n1. ${options[0]}\n2. ${options[1]}`
    // "No" comes first so that a stray tap never approves anything.
    this.screen = {
      name: 'choose', title: 'Clai needs an answer', pages: pages(text, views.REVIEW.width, views.REVIEW.lines),
      options: views.labelsFit(options) ? options : options.map((o, i) => `${i + 1}. ${o}`), pos: 0, shown: this.now(), text, prompt,
    }
  }

  private async choose(s: Extract<Screen, { name: 'choose' }>): Promise<void> {
    const index = s.pos - (s.pages.length - 1)
    if (s.prompt) {
      const prompt = s.prompt
      return this.busy('Answering', async () => {
        await this.api.answer(prompt.id, index === 1 ? 'yes' : 'no')
        this.answered.add(prompt.id)
        this.notice(`Answered: ${s.options[index]}`, 1200)
      })
    }
    if (s.recording) {
      this.screen = s.recording
      s.recording.checking = false
      if (index === 0) return this.finishRecording(s.recording)
      this.screen = { name: 'live' }
      return this.render()
    }
    if (s.options[index] === 'Redo') return this.listen()
    return this.busy('Sending', async () => {
      const r = await this.api.message(s.text, s.options[index] === 'Add to this task' ? 'add' : 'replace')
      this.view = 0
      this.viewId = ''
      if (r.result === 'started') {
        this.startingUntil = this.now() + 5000
        this.closed.clear() // a card shown for this request may be one closed earlier
        this.screen = { name: 'live' }
      }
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

  render(): void {
    // Home always starts on Talk, so one tap from anywhere quiet is enough.
    if (this.screen.name !== 'live' || !this.resting) this.homePos = 0
    this.draw(this.layout())
  }

  layout(): Layout {
    const s = this.screen
    switch (s.name) {
      case 'live': return this.resting ? this.home() : this.live()
      case 'read': return views.reader(s)
      case 'devices': return views.devices({ list: s.list, selected: s.pos, switching: s.switching })
      case 'card': {
        const card = this.cards.get(s.id)!
        s.page = Math.min(s.page, views.cardPages(card) - 1) // an update can be shorter
        const reply = this.cardReply(s.since)
        return views.shownCard({
          card, page: s.page, tiles: this.tilesFor(card, s.page),
          hint: reply ? reply.text : `Tap to talk     ${this.cards.size > 1 ? 'Swipe for more' : 'Double-tap to go back'}`,
        })
      }
      case 'working': return views.message(`${s.label}…`)
      case 'notice': return views.message(s.text)
      case 'listening': {
        const seconds = (this.now() - s.since) / 1000
        return views.dictation({
          ...s, time: views.elapsed(seconds),
          placeholder: seconds > 3 && !s.bytes ? 'No sound from the microphone yet.' : 'Speak now',
        })
      }
      case 'choose': {
        const page = Math.min(s.pos, s.pages.length - 1)
        const more = s.pos < s.pages.length - 1
        return views.choice({
          title: s.title, text: s.pages[page], options: s.options,
          selected: s.pos - (s.pages.length - 1),
          aside: s.prompt ? `${duration(s.prompt.expires_ts - (this.now() + this.clockOffset) / 1000)} left` : '',
          more: more ? `Swipe down to read on (${page + 1} of ${s.pages.length})` : '',
        })
      }
    }
  }

  private home(): Layout {
    const status = this.offline || (this.feed ? 'Ready' : 'Connecting…')
    const answer = this.lastAnswer()
    const options = this.homeOptions()
    return views.home({
      status, request: this.lastRequest(answer?.id)?.text ?? '', answer: answer?.text ?? '',
      options, selected: Math.min(this.homePos, options.length - 1),
    })
  }

  private live(): Layout {
    const agent = this.agents[this.view - 1]
    const active = agent ?? this.agents.find((a) => a.status === 'running')
    const running = this.agents.filter((a) => a.status === 'running').length
    return views.live({
      title: this.offline ? `○ ${this.offline}` : agent ? agent.name : running > 1 ? `${running} agents working` : 'Clai is working',
      time: active?.status === 'running' ? views.elapsed((this.now() + this.clockOffset) / 1000 - active.started) : '',
      items: this.visibleItems().slice(-40), agents: this.agents, selected: this.view, nameOf: (id) => this.nameOf(id),
    })
  }

  private nameOf(id: string): string {
    return this.agents.find((a) => a.id === id)?.name ?? id.replace(/^sub-(.+)-[0-9a-f]{6}$/, '$1')
  }
}

/** 0 to 1: a quiet room is near 0, normal speech near the glasses about 0.6. */
function loudness(pcm: Uint8Array): number {
  const view = new DataView(pcm.buffer, pcm.byteOffset, pcm.byteLength)
  const samples = Math.floor(pcm.byteLength / 2)
  let sum = 0
  for (let i = 0; i < samples; i++) sum += view.getInt16(i * 2, true) ** 2
  const db = 10 * Math.log10((samples ? sum / samples : 0) / 32768 ** 2 + 1e-12)
  return clamp((db + 55) / 40, 0, 1)
}

const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n))

function concat(chunks: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0))
  let at = 0
  for (const c of chunks) { out.set(c, at); at += c.length }
  return out
}
