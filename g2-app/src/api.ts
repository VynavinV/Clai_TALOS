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
export interface FeedState {
  boot: string; seq: number; sig: string; now: number; busy: boolean
  items: Item[]; agents: Agent[]; prompts: Prompt[]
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
    stop: () => post('stop', {}),
  }
}
