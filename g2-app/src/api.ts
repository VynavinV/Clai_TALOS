/** Client for TALOS's /api/g2. */

export type ItemKind = 'you' | 'tool' | 'error' | 'text' | 'answer'
export interface Item {
  id: number; n: number; agent: string; kind: ItemKind; text: string; ts: number
  /** Tool steps only: "Search the web", "g2 sdk", how it went, what came back. */
  label?: string; detail?: string; state?: 'running' | 'ok' | 'error'; out?: string
}
export interface Agent {
  id: string; name: string; parent: string; line: string
  status: 'running' | 'done' | 'failed' | 'stopped'
  started: number; last: number
}
export interface Prompt { id: string; title: string; text: string; yes_label: string; no_label: string; expires_ts: number }
/** Something Clai put on the display. Data cards are laid out here; the rest
 *  have `pages` of pictures, or 0 while those are still being drawn. */
export interface Card {
  id: string; n: number; ts: number; title: string; text: string; alert: boolean; pages: number
  kind: 'text' | 'list' | 'table' | 'bars' | 'number' | 'line' | 'html'
  items?: { text?: string; done?: boolean | null; label?: string; value?: number; display?: string }[]
  max?: number
  columns?: string[]
  rows?: string[][]
}
/** Four base64 PNGs, or null where there is nothing to draw. */
export type Tiles = (string | null)[]
/** `state` is empty for things that run, such as scenes. */
export interface Device { id: string; name: string; state: string; action: 'toggle' | 'run' }
export interface FeedState {
  boot: string; seq: number; sig: string; now: number; busy: boolean
  items: Item[]; agents: Agent[]; prompts: Prompt[]
  /** New and changed cards, and the ids of all there are. Absent on a TALOS
   *  from before app 0.3. */
  cards?: Card[]; card_ids?: string[]
  /** A smart home is connected. */
  home?: boolean
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

export interface Api {
  feed(last: FeedState | null, wait: number): Promise<FeedState>
  message(text: string, mode: 'replace' | 'add'): Promise<{ result: 'started' | 'added' | 'answered' }>
  /** Add audio to recording `id` at byte `from`; returns everything heard so
   *  far. Safe to repeat. Status 409 means: start over from byte 0. */
  dictate(id: string, from: number, pcm: Uint8Array, final: boolean): Promise<string>
  answer(id: string, answer: 'yes' | 'no'): Promise<void>
  cardTiles(id: string, page: number): Promise<Tiles>
  devices(): Promise<Device[]>
  /** Switch a device or run a scene; returns all devices as they are now. */
  switchDevice(id: string): Promise<Device[]>
  stop(): Promise<{ run_stopped: boolean; agents_stopped: number }>
}

async function request(url: string, init: RequestInit, timeoutMs: number): Promise<any> {
  let res: Response
  try {
    res = await fetch(url, { ...init, signal: AbortSignal.timeout(timeoutMs) })
  } catch {
    throw new ApiError("Can't reach TALOS", 0)
  }
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new ApiError(body.error || `TALOS returned an error (${res.status})`, res.status)
  return body
}

/** Accepts what people type: adds the scheme, drops any path. */
export function normalizeServer(input: string): string {
  const raw = input.trim()
  return new URL(/^https?:\/\//i.test(raw) ? raw : `https://${raw}`).origin
}

export async function pair(server: string, code: string): Promise<string> {
  const init = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code, name: 'Even G2' }) }
  return (await request(`${server}/api/g2/pair`, init, 15_000)).token
}

export function createApi(server: string, token: string): Api {
  const auth = { Authorization: `Bearer ${token}` }
  const get = (path: string, timeout: number) => request(`${server}/api/g2/${path}`, { headers: auth }, timeout)
  const post = (path: string, body: unknown) =>
    request(`${server}/api/g2/${path}`, {
      method: 'POST', headers: { ...auth, 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }, 15_000)

  return {
    feed: (last, wait) => get(`feed?${new URLSearchParams({
      since: String(last?.seq ?? 0), sig: last?.sig ?? '', boot: last?.boot ?? '', wait: String(wait),
    })}`, (wait + 15) * 1000),
    message: (text, mode) => post('message', { text, mode }),
    dictate: async (id, from, pcm, final) => (await request(
      `${server}/api/g2/dictate?${new URLSearchParams({ id, from: String(from), final: final ? '1' : '0' })}`,
      { method: 'POST', headers: { ...auth, 'Content-Type': 'application/octet-stream' }, body: pcm as BodyInit },
      final ? 60_000 : 20_000)).text,
    answer: async (id, answer) => { await post('prompt', { id, answer }) },
    cardTiles: async (id, page) => (await get(`card?${new URLSearchParams({ id, page: String(page) })}`, 15_000)).tiles,
    devices: async () => (await get('home', 15_000)).devices,
    switchDevice: async (id) => (await post('home', { id })).devices,
    stop: () => post('stop', {}),
  }
}
