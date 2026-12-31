/** The SDK side: drawing, gestures, microphone, storage. */
import {
  AudioInputSource, OsEventTypeList, StartUpPageCreateResult,
  type EvenAppBridge, type RebuildPageContainer,
} from '@evenrealities/even_hub_sdk'
import { MENU, type App, type Mic } from './app'
import { structure, type Layout } from './layout'
import type { Store } from './pairing'
import logo from './logo.png?inline'

const pictureName = (i: number) => ({ containerID: 20 + i, containerName: `picture${i}` })

function page({ areas, pictures = [] }: Layout) {
  return {
    containerTotalNum: areas.length + pictures.length,
    textObject: areas.map((a, i) => ({
      containerID: i + 1, containerName: a.id, xPosition: a.x, yPosition: a.y, width: a.w, height: a.h,
      paddingLength: a.pad, borderWidth: a.border ? 1 : 0, borderColor: a.border, borderRadius: a.border ? 8 : 0,
      textColor: a.bright, isEventCapture: a.capture ? 1 : 0, content: (a.text || ' ').slice(0, 1000),
    })),
    imageObject: pictures.map((p, i) => ({ ...pictureName(i), xPosition: p.x, yPosition: p.y, width: p.w, height: p.h })),
    // Must be sent with every rebuild: leaving it out clears the menu.
    menuObject: { menuItems: [
      { itemName: 'Read full output', itemID: MENU.read },
      { itemName: 'Stop everything', itemID: MENU.stop },
    ] },
  } as unknown as RebuildPageContainer
}

const pngBytes = (src: string) => Array.from(atob(src === 'logo' ? logo.split(',')[1] : src), (c) => c.charCodeAt(0))

/** One slow Bluetooth hop must not freeze the app. */
const limit = <T>(work: Promise<T>, fallback: T, ms = 5000): Promise<T> =>
  Promise.race([work.catch(() => fallback), new Promise<T>((done) => setTimeout(() => done(fallback), ms))])

export class Glasses {
  private wanted: Layout = { areas: [] }
  private shown: Layout | null = null
  private queue: Promise<unknown> = Promise.resolve()
  private drawing = false

  constructor(private bridge: EvenAppBridge) {}

  /** Bridge calls can't overlap, so everything goes through one queue. */
  private serial<T>(work: () => Promise<T>): Promise<T> {
    const next = this.queue.then(work)
    this.queue = next.catch(() => undefined)
    return next
  }

  async open(layout: Layout): Promise<void> {
    this.wanted = layout
    await this.serial(async () => {
      const result = await limit(this.bridge.createStartUpPageContainer(page(layout) as any), StartUpPageCreateResult.invalid, 10_000)
      // The page already exists when the phone moved us to another WebView.
      const ok = result === StartUpPageCreateResult.success || await limit(this.bridge.rebuildPageContainer(page(layout)), false)
      this.built(ok ? layout : null)
    })
    this.draw(this.wanted)
  }

  private built(layout: Layout | null): void {
    // Pictures start out blank, whatever they are meant to show.
    this.shown = layout && { areas: layout.areas.map((a) => ({ ...a })), pictures: layout.pictures?.map((p) => ({ ...p, src: '' })) }
  }

  draw = (layout: Layout): void => {
    this.wanted = layout
    if (this.drawing) return
    this.drawing = true
    void this.serial(async () => {
      try { await this.flush() } finally { this.drawing = false }
    })
  }

  /** Send only what changed; the newest layout always wins. */
  private async flush(): Promise<void> {
    for (let sent = true; sent;) {
      sent = false
      if (!this.shown || structure(this.shown) !== structure(this.wanted)) {
        const layout = this.wanted
        const ok = await limit(this.bridge.rebuildPageContainer(page(layout)), false)
        this.built(ok ? layout : null)
        if (!ok) return // the next draw tries again
        sent = true
        continue
      }
      for (const [i, shown] of this.shown.areas.entries()) {
        const { text, bright } = this.wanted.areas[i]
        if (shown.text === text && shown.bright === bright) continue
        const ok = await limit(this.bridge.textContainerUpgrade({
          containerID: i + 1, containerName: shown.id, content: text || ' ', textColor: bright, contentOffset: 0, contentLength: 0,
        } as any), false)
        if (!ok) { this.shown = null; return } // redraw from scratch next time
        Object.assign(shown, { text, bright })
        sent = true
        if (structure(this.shown) !== structure(this.wanted)) break
      }
      // Pictures are slow, so they wait until every word is up, and go one at
      // a time so that a newer screen never waits for more than one of them.
      if (!sent) sent = await this.sendPicture()
    }
  }

  /** Send the first picture that is out of date, if there is one. */
  private async sendPicture(): Promise<boolean> {
    const wanted = this.wanted.pictures ?? []
    const i = wanted.findIndex((p, n) => p.src !== this.shown!.pictures![n].src)
    if (i < 0) return false
    const { src } = wanted[i]
    // A picture can be replaced but not removed.
    if (!src) { this.shown = null; return true }
    this.shown!.pictures![i].src = src // not tried again if it fails: words matter more
    await limit(this.bridge.updateImageRawData({ ...pictureName(i), imageData: pngBytes(src) } as any), null as any)
    return true
  }

  redraw(): void { this.shown = null; this.draw(this.wanted) }

  readonly mic: Mic = {
    start: () => this.serial(() => limit(this.bridge.audioControl(true, AudioInputSource.Glasses), false)),
    stop: async () => { await this.serial(() => limit(this.bridge.audioControl(false), false)) },
  }

  /** Shares the queue: storage and drawing use the same connection. */
  readonly storage: Store = {
    read: () => this.serial(() => limit(this.bridge.getLocalStorage('connection'), '')),
    write: (value) => this.serial(() => limit(this.bridge.setLocalStorage('connection', value), false)),
  }

  exit = (): void => { void this.serial(() => limit(this.bridge.shutDownPageContainer(1), false)) }

  listen(app: App, onOpened: () => void, onClosed: () => void): void {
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
        case OsEventTypeList.FOREGROUND_ENTER_EVENT: this.redraw(); return onOpened()
        case OsEventTypeList.FOREGROUND_EXIT_EVENT: return void app.background()
        case OsEventTypeList.ABNORMAL_EXIT_EVENT:
        case OsEventTypeList.SYSTEM_EXIT_EVENT: void app.background(); return onClosed()
      }
    })
  }
}
