import { getTextWidth } from '@evenrealities/pretext'
import { beforeEach, expect, test, vi } from 'vitest'
import type { Agent, Api, FeedState, Item, Prompt } from './api'
import { App, MENU, type Frame } from './app'
import { BODY_LINES, WIDTH, wrap } from './text'

let app: App, api: Record<keyof Api, any>, mic: { start: any; stop: any }, exit: any, clock: number, frame: Frame, seq: number

const agent = (id: string, over: Partial<Agent> = {}): Agent =>
  ({ id, name: id, parent: '', line: 'Thinking', status: 'running', started: clock / 1000 - 12, last: 0, ...over })
const item = (id: number, kind: Item['kind'], text: string, who = 'orchestrator'): Item => ({ id, n: id, agent: who, kind, text, ts: 0 })
const prompt = (over: Partial<Prompt> = {}): Prompt =>
  ({ id: 'p1', title: 'Decision needed', text: 'Ship it?', yes_label: 'Ship', no_label: 'Wait', expires_ts: clock / 1000 + 60, ...over })
const feed = (over: Partial<FeedState> = {}) =>
  app.update({ boot: 'b', seq: ++seq, sig: '', now: clock / 1000, busy: false, items: [], agents: [], prompts: [], ...over })

beforeEach(() => {
  clock = 1_000_000_000; seq = 0
  api = {
    feed: vi.fn(), message: vi.fn(async () => ({ result: 'started' })), transcribe: vi.fn(async () => 'check my mail'),
    answer: vi.fn(async () => {}), stop: vi.fn(async () => ({ run_stopped: true, agents_stopped: 2 })),
  }
  mic = { start: vi.fn(async () => true), stop: vi.fn(async () => {}) }
  exit = vi.fn()
  app = new App(api, mic, (f) => { frame = f }, exit, () => clock)
  feed()
})

test('wrapped lines always fit, even unbroken paths', () => {
  const lines = wrap(`see ${'/very/long/path'.repeat(20)} and then some ordinary words that run on for a while to wrap`)
  expect(lines.length).toBeGreaterThan(2)
  for (const line of lines) expect(getTextWidth(line)).toBeLessThanOrEqual(WIDTH)
})

test('live screen shows the newest tool calls and never overflows', () => {
  feed({ busy: true, agents: [agent('orchestrator')], items: Array.from({ length: 30 }, (_, i) => item(i + 1, i % 2 ? 'ok' : 'tool', `step ${i} ${'x '.repeat(200)}`)) })
  expect(frame.header).toBe('● 1 agent working')
  expect(frame.body.split('\n').length).toBeLessThanOrEqual(BODY_LINES)
  expect(frame.body).toContain('step 29')
  expect(frame.footer).toContain('10s')
})

test('swiping follows one agent and stays on it when the list reorders', async () => {
  const [a, b] = [agent('a'), agent('b')]
  feed({ busy: true, agents: [a, b], items: [item(1, 'tool', 'from a', 'a'), item(2, 'tool', 'from b', 'b')] })
  await app.gesture('down'); await app.gesture('down')
  expect(frame.body).toBe('> from b')
  feed({ busy: true, agents: [b, a] })
  expect(frame.body).toBe('> from b')
})

test('talk: record, review, send', async () => {
  await app.gesture('tap')
  app.audioChunk(new Uint8Array([1, 2])); app.audioChunk(new Uint8Array([3, 4]))
  await app.gesture('tap')
  expect(mic.stop).toHaveBeenCalled()
  expect(api.transcribe).toHaveBeenCalledWith(new Uint8Array([1, 2, 3, 4]))
  expect(frame.body).toBe('check my mail')
  expect(api.message).not.toHaveBeenCalled()
  await app.gesture('tap')
  expect(api.message).toHaveBeenCalledWith('check my mail', 'replace')
})

test('talking during a run offers to add to it first', async () => {
  feed({ busy: true, agents: [agent('orchestrator')] })
  await app.gesture('tap'); await app.gesture('tap')
  expect(frame.footer).toMatch(/▶ Add to this task.*Replace it.*Redo/)
  await app.gesture('tap')
  expect(api.message).toHaveBeenCalledWith('check my mail', 'add')
})

test('double-tap cancels a recording and leaving the app closes the mic', async () => {
  await app.gesture('tap'); await app.gesture('double')
  expect(mic.stop).toHaveBeenCalledTimes(1)
  await app.gesture('tap'); await app.background()
  expect(mic.stop).toHaveBeenCalledTimes(2)
  expect(api.transcribe).not.toHaveBeenCalled()
})

test('a question ignores stray taps, defaults to no, and yes needs a swipe', async () => {
  feed({ busy: true, prompts: [prompt()] })
  expect(frame.header).toContain('1m 0s left')
  expect(frame.footer).toContain('▶ Wait')
  await app.gesture('tap')
  expect(api.answer).not.toHaveBeenCalled()
  clock += 1500
  await app.gesture('down'); await app.gesture('tap')
  expect(api.answer).toHaveBeenCalledWith('p1', 'yes')
})

test('a long question must be read to the end before it can be answered', async () => {
  feed({ prompts: [prompt({ text: 'word '.repeat(400) })] })
  clock += 1500
  await app.gesture('tap')
  expect(api.answer).not.toHaveBeenCalled()
  expect(frame.footer).not.toContain('Wait')
})

test('a question waits for you to finish talking, and closes if answered elsewhere', async () => {
  await app.gesture('tap')
  feed({ prompts: [prompt()] })
  expect(frame.header).toBe('● Listening')
  await app.gesture('double')
  feed({ prompts: [prompt()] })
  expect(frame.body).toBe('Ship it?')
  feed()
  expect(frame.body).toContain('Answered elsewhere')
})

test('a finished answer opens from the top; old answers do not on launch', async () => {
  const text = 'The start. ' + 'more words here '.repeat(80)
  feed({ items: [item(5, 'answer', text)] })
  expect(frame.header).toMatch(/^Clai +1\/\d/)
  expect(frame.body).toContain('The start.')
  feed({ boot: 'restarted', items: [item(9, 'answer', 'history')] })
  await app.gesture('double')
  expect(frame.header).toBe('○ Idle')
})

test('menu: stop everything and read the full output', async () => {
  feed({ busy: true, agents: [agent('orchestrator')], items: [item(1, 'ok', 'line '.repeat(300))] })
  await app.menu(MENU.read)
  expect(frame.header).toMatch(/^Everything +(\d)\/\1$/)
  await app.menu(MENU.stop)
  expect(api.stop).toHaveBeenCalled()
  expect(frame.body).toBe('Everything stopped')
})

test('double-tap on the live screen exits', async () => {
  await app.gesture('double')
  expect(exit).toHaveBeenCalled()
})

test('an answer that lands behind a notice opens once the notice clears', async () => {
  feed({ busy: true, prompts: [prompt()] })
  clock += 1500
  await app.gesture('tap')
  expect(frame.body).toBe('Answered: Wait')
  feed({ items: [item(7, 'answer', 'All done.')] })
  expect(frame.body).toBe('Answered: Wait')
  clock += 3500
  app.tick()
  expect(frame.body).toBe('All done.')
})
