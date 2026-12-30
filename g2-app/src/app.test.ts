import { getTextWidth } from '@evenrealities/pretext'
import { beforeEach, expect, test, vi } from 'vitest'
import { ApiError, type Agent, type Api, type FeedState, type Item, type Prompt } from './api'
import { App, MENU } from './app'
import { heightFor, innerWidth, structure, type Layout } from './layout'
import { wrap } from './text'

let app: App, api: Record<keyof Api, any>, mic: { start: any; stop: any }, exit: any, clock: number, shown: Layout, seq: number

/** Every screen any test draws has to be one the glasses can show. */
function check({ areas }: Layout) {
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
const feed = (over: Partial<FeedState> = {}) =>
  app.update({ boot: 'b', seq: ++seq, sig: '', now: clock / 1000, busy: false, items: [], agents: [], prompts: [], ...over })

beforeEach(() => {
  clock = 1_000_000_000; seq = 0
  api = {
    feed: vi.fn(), message: vi.fn(async () => ({ result: 'started' })), dictate: vi.fn(async () => 'check my mail'),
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

test('home shows the logo and the last exchange, and a swipe opens that answer', async () => {
  expect(shown.logo).toBeDefined()
  expect(text('title')).toBe('Ready')
  feed({ boot: 'new', items: [item(1, 'you', 'what is new'), item(2, 'answer', 'Two emails.')] })
  expect(text('last')).toBe('You: what is new\nTwo emails.')
  await app.gesture('down')
  expect(text('title')).toBe('what is new')
  expect(text('body')).toBe('Two emails.')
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
