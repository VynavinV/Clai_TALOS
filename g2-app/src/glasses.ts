/** The SDK side: drawing, gestures, microphone, storage. */
import {
  AudioInputSource, OsEventTypeList, StartUpPageCreateResult,
  type EvenAppBridge, type RebuildPageContainer,
} from '@evenrealities/even_hub_sdk'
import { MENU, type App, type Frame, type Mic } from './app'

const AREAS = [
  { key: 'header', containerID: 1, containerName: 'header', yPosition: 0, height: 36 },
  { key: 'body', containerID: 2, containerName: 'body', yPosition: 40, height: 206 },
  { key: 'footer', containerID: 3, containerName: 'footer', yPosition: 250, height: 36 },
] as const

const brightness = (key: keyof Frame, frame: Frame) => (key === 'footer' && !frame.bright ? 2 : 4)

function page(frame: Frame) {
  return {
    containerTotalNum: AREAS.length,
    textObject: AREAS.map(({ key, ...area }) => ({
      ...area, xPosition: 4, width: 568, borderWidth: 0, borderColor: 0, paddingLength: 4,
      textColor: brightness(key, frame), isEventCapture: key === 'body' ? 1 : 0, content: (frame[key] || ' ').slice(0, 1000),
    })),
    // Must be sent with every rebuild: leaving it out clears the menu.
    menuObject: { menuItems: [
      { itemName: 'Read full output', itemID: MENU.read },
      { itemName: 'Stop everything', itemID: MENU.stop },
    ] },
  } as unknown as RebuildPageContainer
}

/** One slow Bluetooth hop must not freeze the app. */
const limit = <T>(work: Promise<T>, fallback: T, ms = 5000): Promise<T> =>
  Promise.race([work.catch(() => fallback), new Promise<T>((done) => setTimeout(() => done(fallback), ms))])

export class Glasses {
  private wanted: Frame = { header: 'Clai', body: ' ', footer: ' ' }
  private shown: Frame | null = null
  private queue: Promise<unknown> = Promise.resolve()
  private drawing = false

  constructor(private bridge: EvenAppBridge) {}

  /** Bridge calls can't overlap, so everything goes through one queue. */
  private serial<T>(work: () => Promise<T>): Promise<T> {
    const next = this.queue.then(work)
    this.queue = next.catch(() => undefined)
    return next
  }

  async open(frame: Frame): Promise<void> {
    this.wanted = frame
    await this.serial(async () => {
      const result = await limit(this.bridge.createStartUpPageContainer(page(frame) as any), StartUpPageCreateResult.invalid, 10_000)
      // The page already exists when the phone moved us to another WebView.
      const ok = result === StartUpPageCreateResult.success || await limit(this.bridge.rebuildPageContainer(page(frame)), false)
      this.shown = ok ? { ...frame } : null
    })
  }

  draw = (frame: Frame): void => {
    this.wanted = frame
    if (this.drawing) return
    this.drawing = true
    void this.serial(async () => {
      try { await this.flush() } finally { this.drawing = false }
    })
  }

  /** Send only the areas that changed; the newest frame always wins. */
  private async flush(): Promise<void> {
    for (let sent = true; sent;) {
      sent = false
      if (!this.shown) {
        const frame = this.wanted
        if (!(await limit(this.bridge.rebuildPageContainer(page(frame)), false))) return
        this.shown = { ...frame }
      }
      for (const { key, containerID, containerName } of AREAS) {
        const content = this.wanted[key] || ' '
        const textColor = brightness(key, this.wanted)
        if (this.shown[key] === content && textColor === brightness(key, this.shown)) continue
        const ok = await limit(this.bridge.textContainerUpgrade(
          { containerID, containerName, content, textColor, contentOffset: 0, contentLength: 0 } as any), false)
        if (!ok) { this.shown = null; return } // redraw from scratch next time
        this.shown[key] = content
        if (key === 'footer') this.shown.bright = textColor === 4
        sent = true
      }
    }
  }

  redraw(): void { this.shown = null; this.draw(this.wanted) }

  readonly mic: Mic = {
    start: () => this.serial(() => limit(this.bridge.audioControl(true, AudioInputSource.Glasses), false)),
    stop: async () => { await this.serial(() => limit(this.bridge.audioControl(false), false)) },
  }

  exit = (): void => { void this.serial(() => limit(this.bridge.shutDownPageContainer(1), false)) }

  listen(app: App, onClosed: () => void): void {
    this.bridge.onEvenHubEvent((event) => {
      if (event.menuItemClickEvent) return void app.menu(event.menuItemClickEvent.itemID ?? 0)
      if (event.audioEvent) return app.audioChunk(event.audioEvent.audioPcm)
      const source = event.sysEvent ?? event.textEvent
      if (!source) return
      // Zero values are dropped in transit: a missing type is a tap.
      switch (source.eventType ?? OsEventTypeList.CLICK_EVENT) {
        case OsEventTypeList.CLICK_EVENT: return void app.gesture('tap')
        case OsEventTypeList.DOUBLE_CLICK_EVENT: return void app.gesture('double')
        case OsEventTypeList.SCROLL_TOP_EVENT: return void app.gesture('up')
        case OsEventTypeList.SCROLL_BOTTOM_EVENT: return void app.gesture('down')
        case OsEventTypeList.FOREGROUND_ENTER_EVENT: return this.redraw()
        case OsEventTypeList.FOREGROUND_EXIT_EVENT: return void app.background()
        case OsEventTypeList.ABNORMAL_EXIT_EVENT:
        case OsEventTypeList.SYSTEM_EXIT_EVENT: void app.background(); return onClosed()
      }
    })
  }
}
