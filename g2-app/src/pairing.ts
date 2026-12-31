/** Remembering which TALOS this phone is paired with. */
export interface Connection { server: string; token: string }

export interface Store {
  read(): Promise<string | null>
  write(value: string): Promise<unknown>
}

/** The Even app's storage can come back empty just after a launch, and an
 *  empty answer looks exactly like never having paired. So ask a few times. */
const RETRY_MS = [0, 300, 700, 1500, 3000]

const quietly = async <T>(work: () => Promise<T>): Promise<T | null> => {
  try { return await work() } catch { return null }
}

function parse(raw: string | null): Connection | null {
  try {
    const { server, token } = JSON.parse(raw || 'null') ?? {}
    return typeof server === 'string' && server && typeof token === 'string' ? { server, token } : null
  } catch { return null }
}

/** Every store holds the same thing, so losing one of them does no harm. */
export async function savePairing(stores: Store[], connection: Connection): Promise<void> {
  for (const store of stores) await quietly(() => store.write(JSON.stringify(connection)))
}

/** The saved pairing from whichever store still has it, or null. */
export async function loadPairing(
  stores: Store[],
  sleep: (ms: number) => Promise<unknown> = (ms) => new Promise((done) => setTimeout(done, ms)),
): Promise<Connection | null> {
  for (const wait of RETRY_MS) {
    if (wait) await sleep(wait)
    const found: (Connection | null)[] = []
    for (const store of stores) found.push(parse(await quietly(() => store.read())))
    const best = found.find((c) => c?.token)
    if (best) {
      // Put back whatever went missing, so the next launch has both again.
      await savePairing(stores.filter((_, i) => found[i]?.token !== best.token), best)
      return best
    }
    // Unpairing on purpose leaves the server without a token: nothing to wait for.
    const unpaired = found.find((c) => c)
    if (unpaired) return unpaired
  }
  return null
}
