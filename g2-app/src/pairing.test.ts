import { expect, test, vi } from 'vitest'
import { loadPairing, savePairing, type Store } from './pairing'

const PAIRED = { server: 'https://talos.example', token: 'secret' }
const none = async () => {}
/** `answers` come first, as a storage that isn't ready yet would give them. */
function store(value: string | null, answers: (string | null | Error)[] = []) {
  const s = {
    value,
    read: vi.fn(async () => {
      if (!answers.length) return s.value
      const answer = answers.shift()!
      if (answer instanceof Error) throw answer
      return answer
    }),
    write: vi.fn(async (v: string) => { s.value = v }),
  }
  return s satisfies Store & { value: string | null }
}
const saved = JSON.stringify(PAIRED)

test('a storage that is empty, failing or garbled at first does not unpair', async () => {
  const phone = store(saved, ['', new Error('bridge not ready'), '{"ser'])
  expect(await loadPairing([phone, store(null)], none)).toEqual(PAIRED)
  expect(phone.read).toHaveBeenCalledTimes(4)
})

test('either copy is enough, and the lost one is put back', async () => {
  const phone = store('')
  const browser = store(saved)
  expect(await loadPairing([phone, browser], none)).toEqual(PAIRED)
  expect(phone.value).toBe(saved)
  expect(browser.write).not.toHaveBeenCalled()
})

test('never paired: gives up after a few seconds', async () => {
  const waits: number[] = []
  expect(await loadPairing([store(''), store(null)], async (ms) => { waits.push(ms) })).toBeNull()
  expect(waits.reduce((a, b) => a + b)).toBeLessThan(6000)
})

test('unpairing on purpose sticks, and keeps the address', async () => {
  const stores = [store(saved), store(saved)]
  await savePairing(stores, { ...PAIRED, token: '' })
  expect(await loadPairing(stores, none)).toEqual({ ...PAIRED, token: '' })
})

test('one failing storage does not stop the other from saving', async () => {
  const broken = store(null)
  broken.write.mockRejectedValue(new Error('full'))
  const good = store(null)
  await savePairing([broken, good], PAIRED)
  expect(good.value).toBe(saved)
})
