import { getTextWidth } from '@evenrealities/pretext'
import { beforeEach, expect, test, vi } from 'vitest'
import { ApiError, type Agent, type Api, type Card, type Device, type FeedState, type Item, type Prompt } from './api'
import { App, MENU } from './app'
import { heightFor, innerWidth, structure, type Layout } from './layout'
import { wrap } from './text'

let app: App, api: Record<keyof Api, any>, mic: { start: any; stop: any }, exit: any, clock: number, shown: Layout, seq: number

/** Every screen any test draws has to be one the glasses can show. */
function check({ areas, pictures = [] }: Layout) {
  expect(pictures.length).toBeLessThanOrEqual(4)
  for (const p of pictures) expect(p.w <= 288 && p.h <= 144 && p.x + p.w <= 576 && p.y + p.h <= 288).toBe(true)
  for (const { id } of areas) expect(id.length).toBeLessThanOrEqual(16)
  expect(areas.length).toBeLessThanOrEqual(8)
  expect(areas.filter((a) => a.capture).length).toBe(1)
  expect(new Set(areas.map((a) => a.id)).size).toBe(areas.length)
  for (const a of areas) {
    const where = `${a.id}: ${JSON.stringify(a.text)}`
    expect(a.x >= 0 && a.y >= 0 && a.x + a.w <= 576 && a.y + a.h <= 288, where).toBe(true)
    const lines = a.text.split('\n')
    // Taller text would scroll; wider text would wrap and then scroll.
    expect(heightFor(lines.length, a.pad, a.border), where).toBeLessThanOrEqual(a.h)
    for (const line of lines) expect(getTextWidth(line), where).toBeLessThanOrEqual(innerWidth(a.w, a.pad, a.border))
  }
}
const area = (id: string) => shown.areas.find((a) => a.id === id)
const text = (id: string) => area(id)?.text.trim() ?? ''
const chosen = () => shown.areas.filter((a) => a.id.startsWith('option') && a.text.includes('▶')).map((a) => a.text.replace('▶', '').trim())
const settled = () => new Promise((done) => setTimeout(done))
const sound = (seconds: number, level = 3000) => new Uint8Array(new Int16Array(seconds * 16000).fill(level).buffer)

const agent = (id: string, over: Partial<Agent> = {}): Agent =>
  ({ id, name: id, parent: '', line: 'Thinking', status: 'running', started: clock / 1000 - 12, last: 0, ...over })
const item = (id: number, kind: Item['kind'], text: string, who = 'orchestrator'): Item => ({ id, n: id, agent: who, kind, text, ts: 0 })
const step = (id: number, label: string, detail: string, state: Item['state'], out = '', who = 'orchestrator'): Item =>
  ({ ...item(id, 'tool', `${label} ${detail}`, who), label, detail, state, out })
const prompt = (over: Partial<Prompt> = {}): Prompt =>
  ({ id: 'p1', title: 'Decision needed', text: 'Ship it?', yes_label: 'Ship', no_label: 'Wait', expires_ts: clock / 1000 + 60, ...over })
const show = (n: number, over: Partial<Card> = {}): Card =>
  ({ id: `c${n}`, n, ts: clock / 1000, title: `Card ${n}`, text: 'hello', alert: false, pages: 0, kind: 'text', ...over })
const HOME: Device[] = [
  { id: 'light.desk', name: 'Desk lamp', state: 'On', action: 'toggle' }, { id: 'scene.film', name: 'Film', state: '', action: 'run' },
  { id: 'switch.fan', name: 'Fan', state: 'Off', action: 'toggle' },
]
const feed = (over: Partial<FeedState> = {}) =>
  app.update({ boot: 'b', seq: ++seq, sig: '', now: clock / 1000, busy: false, items: [], agents: [], prompts: [], ...over })

beforeEach(() => {
  clock = 1_000_000_000; seq = 0
  api = {
    feed: vi.fn(), message: vi.fn(async () => ({ result: 'started' })), dictate: vi.fn(async () => 'check my mail'),
    cardTiles: vi.fn(async () => ['a', null, null, 'd']), devices: vi.fn(async () => HOME), switchDevice: vi.fn(async () => HOME),
    answer: vi.fn(async () => {}), stop: vi.fn(async () => ({ run_stopped: true, agents_stopped: 2 })),
  }
  mic = { start: vi.fn(async () => true), stop: vi.fn(async () => {}) }
  exit = vi.fn()
  app = new App(api, mic, (layout) => { check(layout); shown = layout }, exit, () => clock)
  feed()
})

test('wrapped lines always fit, even unbroken paths', () => {
  const lines = wrap(`see ${'/very/long/path'.repeat(20)} and then some ordinary words that run on for a while to wrap`, 560)
  expect(lines.length).toBeGreaterThan(2)
  for (const line of lines) expect(getTextWidth(line)).toBeLessThanOrEqual(560)
})

test('home: one tap talks, swiping reaches the last answer', async () => {
  expect(shown.pictures?.[0].src).toBe('logo')
  expect([text('title'), text('menu')]).toEqual(['Ready', '▶ Talk'])
  await app.gesture('tap')
  expect(text('title')).toBe('● Listening')
  await app.gesture('double')
  feed({ boot: 'new', items: [item(1, 'you', 'what is new'), item(2, 'answer', 'Two emails.')] })
  expect(text('last')).toBe('You: what is new\nTwo emails.')
  await app.gesture('down')
  expect(text('menu')).toMatch(/▶ Last answer/)
  await app.gesture('tap')
  expect(text('title')).toBe('what is new')
  expect(text('body')).toBe('Two emails.')
  await app.gesture('double')
  expect(text('menu')).toMatch(/^▶ Talk/) // back to where one tap talks
})

test('a card opens by itself, with the short reply under it', async () => {
  feed({ busy: true, agents: [agent('orchestrator')], items: [item(1, 'you', 'show my list')], cards: [show(5, { kind: 'list', title: 'Shopping', items: [{ text: 'Milk', done: true }, { text: 'Eggs', done: false }, { text: 'Tea' }] })], card_ids: ['c5'] })
  expect(text('title')).toBe('Shopping')
  expect(text('body').split('\n').map((l) => l.replace(/ +/g, ' '))).toEqual(['● Milk', '○ Eggs', '• Tea'])
  feed({ items: [item(6, 'answer', "Here's your list.")], card_ids: ['c5'] })
  expect(text('hint')).toBe("Here's your list.")
  await app.gesture('double')
  expect(text('title')).toBe('Ready') // the reply was read already
  expect(text('menu')).toContain('Cards')
})

test('a long reply still opens once its card is closed', async () => {
  feed({ items: [item(6, 'answer', 'long words '.repeat(30))], cards: [show(5)], card_ids: ['c5'] })
  expect(text('title')).toBe('Card 5')
  await app.gesture('double')
  expect(text('body')).toContain('long words')
})

test('updating a card changes it in place, and never reopens a closed one', async () => {
  const bars = (value: number, n: number) => show(n, { id: 'build', kind: 'bars', max: 100, items: [{ label: 'Build', value, display: `${value}%` }] })
  feed({ cards: [bars(10, 5)], card_ids: ['build'] })
  const [before, length] = [structure(shown), area('bars')!.text.length]
  feed({ cards: [bars(90, 6)], card_ids: ['build'] })
  expect(text('values')).toBe('90%')
  expect(area('bars')!.text.length).toBeGreaterThan(length)
  expect(structure(shown)).not.toBe('') // still a valid screen
  expect(before).toContain('labels')
  await app.gesture('double')
  feed({ cards: [bars(95, 7)], card_ids: ['build'] })
  expect(text('title')).toBe('Ready')
  feed({ card_ids: [] })
  expect(text('menu')).not.toContain('Cards')
})

test('cards: old ones stay closed on launch, except the one an alert was about', () => {
  feed({ boot: 'x', cards: [show(5)], card_ids: ['c5'] })
  expect(text('title')).toBe('Ready')
  feed({ boot: 'y', cards: [show(5, { alert: true })], card_ids: ['c5'] })
  expect(text('title')).toBe('Card 5')
})

test('swiping goes through the pages of a card and on to older cards', async () => {
  const rows = Array.from({ length: 8 }, (_, i) => [`Row ${i}`, 'x '.repeat(60), `${i}`])
  feed({ cards: [show(5), show(6, { kind: 'table', columns: ['Name', 'Note', 'N'], rows })], card_ids: ['c5', 'c6'] })
  expect(text('aside')).toBe('● ○')
  expect(text('column0')).toMatch(/^Name\n─+\nRow 0/)
  await app.gesture('down')
  expect(text('column0')).toContain('Row 7')
  await app.gesture('down')
  expect(text('title')).toBe('Card 5')
  await app.gesture('down')
  expect(text('title')).toBe('Card 5')
  await app.gesture('up')
  expect(text('column0')).toContain('Row 7')
})

test('a picture card shows its words until the picture arrives', async () => {
  feed({ cards: [show(5, { kind: 'number', text: '72° Living room' })], card_ids: ['c5'] })
  expect(text('body')).toBe('72° Living room')
  feed({ cards: [show(6, { id: 'c5', kind: 'number', text: '72° Living room', pages: 1 })], card_ids: ['c5'] })
  expect(text('body')).toBe('72° Living room')
  await settled()
  expect(shown.pictures?.map((p) => p.src)).toEqual(['a', '', '', 'd'])
  api.cardTiles.mockResolvedValueOnce(['new', null, null, null])
  feed({ cards: [show(7, { id: 'c5', kind: 'number', pages: 1 })], card_ids: ['c5'] })
  expect(shown.pictures?.[0].src).toBe('a') // no flash of words between updates
  await settled()
  expect(shown.pictures?.[0].src).toBe('new')
  expect(api.cardTiles).toHaveBeenCalledTimes(2)
})

test('a question comes up over a card', () => {
  feed({ cards: [show(5)], card_ids: ['c5'], prompts: [prompt()] })
  expect(chosen()).toEqual(['Wait'])
})

test('smart home: switch what is marked, one at a time', async () => {
  feed({ home: true })
  await app.gesture('down')
  expect(text('menu')).toContain('▶ Smart home')
  await app.gesture('tap')
  expect(text('aside')).toBe('1 on')
  expect(text('states').split('\n')).toEqual(['● On', 'Run', '○ Off'])
  await app.gesture('down'); await app.gesture('down')
  let finish = (_: Device[]) => {}
  api.switchDevice.mockReturnValueOnce(new Promise((done) => { finish = done }))
  const switching = app.gesture('tap')
  expect(text('states')).toMatch(/…$/)
  await app.gesture('tap'); await app.gesture('up') // ignored meanwhile
  finish(HOME.map((d) => (d.id === 'switch.fan' ? { ...d, state: 'On' } : d))); await switching
  expect(api.switchDevice.mock.calls).toEqual([['switch.fan']])
  expect(text('states')).toMatch(/● On$/)
  api.switchDevice.mockRejectedValueOnce(new ApiError("Can't reach Home Assistant", 502))
  await app.gesture('tap')
  expect(text('message')).toBe("Can't reach Home Assistant")
})

test('works with a TALOS that has no cards or smart home', () => {
  feed({ items: [item(1, 'answer', 'hi')] })
  expect(text('body')).toBe('hi')
})

test('live: the running step in the card, earlier ones below with only useful results', () => {
  feed({ busy: true, agents: [agent('orchestrator')], items: [
    item(1, 'you', 'fix it'), step(2, 'Read', 'a.py', 'ok', 'old output'), step(3, 'Run', 'npm test', 'error', 'exit 1'),
    step(4, 'Search the web', 'sdk', 'ok', '12 results'), step(5, 'Edit', 'b.py', 'running'),
  ] })
  expect(text('title')).toBe('Clai is working')
  expect(text('aside')).toBe('10s')
  expect([text('now'), text('detail')]).toEqual(['▶ Edit', 'b.py'])
  const lines = text('steps').split('\n').map((l) => l.trim().replace(/\s+/g, ' '))
  expect(lines).toEqual(['• Search the web sdk', '└ 12 results', '× Run npm test', '└ exit 1'])
})

test('live: thinking, then the answer as it is written', () => {
  feed({ busy: true, agents: [agent('orchestrator')], items: [item(1, 'you', 'tell me')] })
  expect([text('now'), text('detail')]).toEqual(['◌ Thinking', 'You: tell me'])
  const before = structure(shown)
  feed({ busy: true, agents: [agent('orchestrator')], items: [item(2, 'text', `${'word '.repeat(200)}the end`)] })
  expect(text('now')).toBe('▶ Writing')
  expect(text('steps')).toMatch(/the end$/)
  expect(structure(shown)).toBe(before) // so nothing blinks
})

test('live: huge tool output never overflows', () => {
  feed({ busy: true, agents: [agent('orchestrator')], items: Array.from({ length: 30 }, (_, i) =>
    step(i + 1, `Step ${i}`, 'x '.repeat(200), i % 2 ? 'ok' : 'error', 'y\nz '.repeat(200))) })
  expect(text('steps')).toContain('Step 29')
})

test('swiping follows one agent and stays on it when the list reorders', async () => {
  const [a, b] = [agent('a'), agent('b')]
  const items = [step(1, 'Read', 'from a', 'running', '', 'a'), step(2, 'Read', 'from b', 'running', '', 'b')]
  feed({ busy: true, agents: [a, b], items })
  expect(text('title')).toBe('2 agents working')
  expect(text('now')).toBe('▶ b: Read')
  await app.gesture('down')
  expect(text('detail')).toBe('from a')
  feed({ busy: true, agents: [b, a] })
  expect(text('detail')).toBe('from a')
  expect(text('agents')).toMatch(/▶ +a$/)
})

test('many agents: the list keeps the selected one in sight', async () => {
  feed({ busy: true, agents: Array.from({ length: 12 }, (_, i) => agent(`agent-number-${i}`)) })
  for (let i = 0; i < 12; i++) await app.gesture('down')
  expect(text('agents')).toContain('▶')
})

test('talk: words appear while speaking, then review, then send', async () => {
  await app.gesture('tap')
  expect(text('heard')).toBe('Speak now')
  api.dictate.mockResolvedValueOnce('check')
  app.audioChunk(sound(0.4))
  await settled()
  expect(text('heard')).toBe('check▌')
  api.dictate.mockResolvedValueOnce('check my')
  app.audioChunk(sound(0.1)) // too little to bother
  app.audioChunk(sound(0.3))
  await settled()
  expect(text('heard')).toBe('check my▌')
  app.audioChunk(sound(0.1))
  await app.gesture('tap')
  expect(mic.stop).toHaveBeenCalled()
  // Every byte exactly once, and one id throughout.
  const calls = api.dictate.mock.calls
  expect(calls.map(([, from, pcm, final]: any) => [from, pcm.length, final])).toEqual([[0, 12800, false], [12800, 12800, false], [25600, 3200, true]])
  expect(new Set(calls.map(([id]: any) => id)).size).toBe(1)
  expect(calls[0][0]).toMatch(/^[\w-]{8,64}$/)
  expect(text('text')).toBe('check my mail')
  expect(chosen()).toEqual(['Send'])
  expect(api.message).not.toHaveBeenCalled()
  await app.gesture('tap')
  expect(api.message).toHaveBeenCalledWith('check my mail', 'replace')
  expect(text('title')).toBe('Clai is working') // not back to "Ready" while the run starts
})

test('the meter follows the voice, and a dead microphone is called out', async () => {
  await app.gesture('tap')
  clock += 300; app.audioChunk(sound(0.1, 0))
  expect(text('meter')).toMatch(/^▁+$/)
  clock += 300; app.audioChunk(sound(0.1, 4000))
  expect(text('meter')).toMatch(/[▅▆▇█]$/)
  await app.gesture('double'); await app.gesture('tap')
  clock += 4000; app.tick()
  expect(text('heard')).toBe('No sound from the microphone yet.')
})

test('a long dictation shows its end', async () => {
  api.dictate.mockResolvedValue(`${'some words '.repeat(80)}last thing`)
  await app.gesture('tap'); app.audioChunk(sound(1)); await settled()
  expect(text('heard')).toMatch(/last thing▌$/)
})

test('a dropped connection keeps the recording and carries on', async () => {
  await app.gesture('tap')
  api.dictate.mockRejectedValueOnce(new ApiError("Can't reach TALOS", 0))
  app.audioChunk(sound(0.4)); await settled()
  expect(text('hint')).toContain('Still recording')
  app.audioChunk(sound(0.4)); await settled()
  expect(api.dictate).toHaveBeenCalledTimes(1) // waits before trying again
  clock += 1100
  api.dictate.mockRejectedValueOnce(new ApiError('Recording lost', 409)) // TALOS restarted
  app.audioChunk(sound(0.4)); await settled()
  clock += 1100
  app.audioChunk(sound(0.4)); await settled()
  expect(api.dictate.mock.lastCall.slice(1, 3)).toEqual([0, sound(1.6)])
  api.dictate.mockRejectedValueOnce(new ApiError("Can't reach TALOS", 0))
  await app.gesture('tap')
  expect(text('title')).toBe("Can't reach TALOS")
  expect(chosen()).toEqual(['Try again'])
  await app.gesture('tap')
  expect(text('title')).toBe('Send this?')
})

test('talking during a run offers to add to it first', async () => {
  feed({ busy: true, agents: [agent('orchestrator')] })
  await app.gesture('tap'); await app.gesture('tap')
  expect(shown.areas.filter((a) => a.id.startsWith('option')).length).toBe(3)
  expect(chosen()).toEqual(['Add to this task'])
  await app.gesture('tap')
  expect(api.message).toHaveBeenCalledWith('check my mail', 'add')
})

test('double-tap cancels, even while the final text is on its way; leaving closes the mic', async () => {
  await app.gesture('tap'); await app.gesture('double')
  expect(mic.stop).toHaveBeenCalledTimes(1)
  expect(api.dictate).not.toHaveBeenCalled()
  await app.gesture('tap'); await app.background()
  expect(mic.stop).toHaveBeenCalledTimes(2)
  let answer = (_: string) => {}
  api.dictate.mockReturnValueOnce(new Promise((done) => { answer = done }))
  await app.gesture('tap')
  const finishing = app.gesture('tap')
  await settled()
  expect(text('title')).toBe('○ Checking')
  await app.gesture('double')
  answer('never mind'); await finishing
  expect(text('title')).toBe('Ready')
})

test('a question ignores stray taps, defaults to no, and yes needs a swipe', async () => {
  feed({ busy: true, prompts: [prompt()] })
  expect(text('aside')).toBe('1m 0s left')
  expect(chosen()).toEqual(['Wait'])
  await app.gesture('tap')
  expect(api.answer).not.toHaveBeenCalled()
  clock += 1500
  await app.gesture('down')
  expect(chosen()).toEqual(['Ship'])
  await app.gesture('tap')
  expect(api.answer).toHaveBeenCalledWith('p1', 'yes')
})

test('a long question must be read to the end before it can be answered', async () => {
  feed({ prompts: [prompt({ text: 'word '.repeat(400) })] })
  clock += 1500
  await app.gesture('tap')
  expect(api.answer).not.toHaveBeenCalled()
  expect(chosen()).toEqual([])
  expect(text('hint')).toContain('read on')
})

test('answers too long for a button are spelled out in the question', () => {
  const yes = 'Yes, delete every file in the backup folder for good'
  feed({ prompts: [prompt({ yes_label: yes, no_label: 'Keep them all exactly where they are now' })] })
  expect(text('text').replace(/\n/g, ' ')).toContain(`2. ${yes}`)
  expect(chosen()[0]).toMatch(/^1\. Keep/)
})

test('a question waits for you to finish talking, and closes if answered elsewhere', async () => {
  await app.gesture('tap')
  feed({ prompts: [prompt()] })
  expect(text('title')).toBe('● Listening')
  await app.gesture('double')
  feed({ prompts: [prompt()] })
  expect(text('text')).toBe('Ship it?')
  feed()
  expect(text('message')).toContain('Answered elsewhere')
})

test('a finished answer opens from the top; old answers do not on launch', async () => {
  feed({ items: [item(4, 'you', 'story please'), item(5, 'answer', `The start. ${'more words here '.repeat(80)}`)] })
  expect(text('title')).toBe('story please')
  expect(text('aside')).toMatch(/^●( ○)+$/)
  expect(text('body')).toContain('The start.')
  await app.gesture('down')
  expect(text('aside')).toMatch(/^○ ●/)
  feed({ boot: 'restarted', items: [item(9, 'answer', 'history')] })
  await app.gesture('double')
  expect(text('title')).toBe('Ready')
})

test('menu: stop everything and read the full output', async () => {
  feed({ busy: true, agents: [agent('orchestrator')], items: [step(1, 'Run', 'ls', 'ok', 'line '.repeat(500))] })
  await app.menu(MENU.read)
  expect(text('title')).toBe('Everything')
  expect(text('aside')).toMatch(/^(\d+) \/ \1$|^[○ ]*●$/)
  await app.menu(MENU.stop)
  expect(api.stop).toHaveBeenCalled()
  expect(text('message')).toBe('Everything stopped')
})

test('double-tap on the home screen exits', async () => {
  await app.gesture('double')
  expect(exit).toHaveBeenCalled()
})

test('an answer that lands behind a notice opens once the notice clears', async () => {
  feed({ busy: true, prompts: [prompt()] })
  clock += 1500
  await app.gesture('tap')
  expect(text('message')).toBe('Answered: Wait')
  feed({ items: [item(7, 'answer', 'All done.')] })
  expect(text('message')).toBe('Answered: Wait')
  clock += 3500
  app.tick()
  expect(text('body')).toBe('All done.')
})
