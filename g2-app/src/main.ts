import { waitForEvenAppBridge } from '@evenrealities/even_hub_sdk'
import { ApiError, createApi, normalizeServer, pair, type Api, type FeedState } from './api'
import { App, type Frame } from './app'
import { Glasses } from './glasses'

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T
const POLL_S = 20
const UNPAIRED: Frame = { header: 'Clai', body: 'Not paired yet.\nOpen Clai in the Even app on your phone.', footer: 'Double-tap to close' }

const bridge = await waitForEvenAppBridge()
const glasses = new Glasses(bridge)
let connection = { server: '', token: '' }
let api: Api | null = null
let session = 0 // bumping this ends the running poll loop

const needsPairing = () => { throw new ApiError('Pair your phone first', 401) }
const app = new App(
  {
    // Follows whichever server is paired right now.
    feed: (last, wait) => (api ?? needsPairing()).feed(last, wait),
    message: (text, mode) => (api ?? needsPairing()).message(text, mode),
    transcribe: (pcm) => (api ?? needsPairing()).transcribe(pcm),
    answer: (id, answer) => (api ?? needsPairing()).answer(id, answer),
    stop: () => (api ?? needsPairing()).stop(),
  },
  glasses.mic,
  (frame) => glasses.draw(api ? frame : UNPAIRED),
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
      if (error instanceof ApiError && error.status === 401) return unpair('This phone was unpaired. Pair it again to reconnect.')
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

async function unpair(message = ''): Promise<void> {
  session++
  api = null
  connection.token = ''
  await bridge.setLocalStorage('connection', JSON.stringify(connection))
  showPhone(message)
  app.render()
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
    if (!(await bridge.setLocalStorage('connection', JSON.stringify(connection)))) console.warn('pairing was not saved')
    connect()
  } catch (error) {
    $('error').textContent = error instanceof ApiError ? error.message : 'That server address is not valid.'
  } finally {
    button.disabled = false
  }
})
$('unpair').addEventListener('click', () => void unpair())

// -- start -------------------------------------------------------------------

glasses.listen(app, () => { session++ })
try { connection = { ...connection, ...JSON.parse(await bridge.getLocalStorage('connection')) } } catch { /* first launch */ }
$<HTMLInputElement>('server').value = connection.server || import.meta.env.VITE_TALOS_URL || ''
await glasses.open(connection.token ? app.frame() : UNPAIRED)
setInterval(() => app.tick(), 1000)
if (connection.token) connect()
else showPhone()
console.log('CLAI_READY')
