import { waitForEvenAppBridge } from '@evenrealities/even_hub_sdk'
import { ApiError, createApi, normalizeServer, pair, type Api, type FeedState } from './api'
import { App } from './app'
import { Glasses } from './glasses'
import { loadPairing, savePairing, type Connection, type Store } from './pairing'
import { message } from './views'

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T
const POLL_S = 20
const UNPAIRED = message('Not paired yet.\nOpen Clai in the Even app on your phone.')

const STARTING = message('Connecting…')

const bridge = await waitForEvenAppBridge()
const glasses = new Glasses(bridge)
let connection: Connection = { server: '', token: '' }
let api: Api | null = null
/** A second copy, in case the Even app loses its own. */
const browserStore: Store = {
  read: async () => localStorage.getItem('connection'),
  write: async (value) => localStorage.setItem('connection', value),
}
const stores = [glasses.storage, browserStore]
let looking = false // for a saved pairing
let session = 0 // bumping this ends the running poll loop

const needsPairing = () => { throw new ApiError('Pair your phone first', 401) }
const app = new App(
  {
    // Follows whichever server is paired right now.
    feed: (last, wait) => (api ?? needsPairing()).feed(last, wait),
    message: (text, mode) => (api ?? needsPairing()).message(text, mode),
    dictate: (...audio) => (api ?? needsPairing()).dictate(...audio),
    answer: (id, answer) => (api ?? needsPairing()).answer(id, answer),
    cardTiles: (id, page) => (api ?? needsPairing()).cardTiles(id, page),
    devices: () => (api ?? needsPairing()).devices(),
    switchDevice: (id) => (api ?? needsPairing()).switchDevice(id),
    stop: () => (api ?? needsPairing()).stop(),
  },
  glasses.mic,
  (layout) => glasses.draw(api ? layout : looking ? STARTING : UNPAIRED),
  glasses.exit,
)

const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms))

async function follow(): Promise<void> {
  const mine = ++session
  let last: FeedState | null = null
  let failures = 0
  while (mine === session && api) {
    try {
      const state = await api.feed(last, last ? POLL_S : 0)
      if (mine !== session) return
      last = state
      failures = 0
      showStatus('Connected')
      app.update(state)
    } catch (error) {
      if (mine !== session) return
      if (error instanceof ApiError && error.status === 401) return disconnect('This phone was unpaired. Pair it again to reconnect.')
      const message = error instanceof ApiError ? error.message : 'Something went wrong'
      showStatus(message, true)
      app.setOffline(message)
      await sleep(Math.min(15_000, 1000 * 2 ** failures++))
    }
  }
}

// -- phone screen ------------------------------------------------------------

function showStatus(text: string, bad = false): void {
  $('status').textContent = text
  $('status').classList.toggle('bad', bad)
}

function showPhone(message = ''): void {
  $('pair').hidden = !!api
  $('connected').hidden = !api
  $('server-name').textContent = connection.server
  $('error').textContent = message
}

function connect(): void {
  api = createApi(connection.server, connection.token)
  showPhone()
  showStatus('Connecting')
  app.render()
  void follow()
}

function disconnect(message = ''): void {
  session++
  api = null
  showPhone(message)
  app.render()
}

/** Only the button forgets the pairing. Being turned away by the server
 *  doesn't, so a server that was wrong for a moment costs nothing. */
async function unpair(): Promise<void> {
  connection.token = ''
  disconnect()
  await savePairing(stores, connection)
}

/** Connect with the saved pairing, if there is one and we aren't yet. */
async function resume(): Promise<void> {
  if (api || looking) return
  looking = true
  app.render()
  const saved = await loadPairing(stores)
  looking = false
  if (api) return // paired by hand meanwhile
  if (saved) {
    connection = saved
    $<HTMLInputElement>('server').value = saved.server
  }
  if (saved?.token) connect()
  else app.render()
}

$('pair').addEventListener('submit', async (event) => {
  event.preventDefault()
  const button = $<HTMLButtonElement>('pair-button')
  button.disabled = true
  $('error').textContent = ''
  try {
    const server = normalizeServer($<HTMLInputElement>('server').value)
    connection = { server, token: await pair(server, $<HTMLInputElement>('code').value) }
    $<HTMLInputElement>('code').value = ''
    connect()
    await savePairing(stores, connection)
  } catch (error) {
    $('error').textContent = error instanceof ApiError ? error.message : 'That server address is not valid.'
  } finally {
    button.disabled = false
  }
})
$('unpair').addEventListener('click', () => void unpair())

// -- start -------------------------------------------------------------------

let closed = false
glasses.listen(app, () => {
  // The glasses can drop off and come back without the page restarting.
  if (closed && api) void follow()
  closed = false
  void resume()
}, () => { session++; closed = true })
$<HTMLInputElement>('server').value = import.meta.env.VITE_TALOS_URL || ''
showPhone()
await glasses.open(STARTING)
setInterval(() => app.tick(), 1000)
await resume()
console.log('CLAI_READY')
