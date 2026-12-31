// Build and pack the app for one TALOS server:
//   TALOS_URL=https://my-mac.tailnet.ts.net npm run pack
// The Even app only allows network access to hosts named in the manifest, so
// the address has to be known when packing.
//
// Add TALOS_KEY (dashboard, Even G2 page) to include the dashboard widget and
// alerts. The Even app fetches those itself, without a login, so the key goes
// into the package: anyone who gets the package can read them.
import { execFileSync } from 'node:child_process'
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'

const url = process.env.TALOS_URL && new URL(process.env.TALOS_URL)
if (url?.protocol !== 'https:') {
  console.error('Set TALOS_URL to your server\'s https address, for example:\n  TALOS_URL=https://my-mac.tailnet.ts.net npm run pack')
  process.exit(1)
}
const key = process.env.TALOS_KEY?.trim()
if (key && !/^[\w-]{20,}$/.test(key)) {
  console.error('TALOS_KEY doesn\'t look right. Copy it from the Even G2 page on the dashboard.')
  process.exit(1)
}

const json = (path, change) => {
  const data = JSON.parse(readFileSync(path, 'utf8'))
  change(data)
  return JSON.stringify(data, null, 2)
}
mkdirSync('build', { recursive: true })
writeFileSync('build/app.json', json('app.json', (m) => {
  m.permissions.find((p) => p.name === 'network').whitelist = [url.origin]
}))

const sdk = JSON.parse(readFileSync('node_modules/@evenrealities/even_hub_sdk/package.json', 'utf8')).version
const run = (cmd, args) => execFileSync('npx', [cmd, ...args], { stdio: 'inherit', env: { ...process.env, VITE_TALOS_URL: url.origin } })
run('tsc', [])
run('vite', ['build'])
if (key) {
  const base = `${url.origin}/api/g2/ext/${key}`
  writeFileSync('dist/widget/manifest.json', json('dist/widget/manifest.json', (m) => {
    m.data.endpoint = m.data.request.url = `${base}/widget`
    m.notify.endpoint = `${base}/notify`
  }))
} else {
  rmSync('dist/widget', { recursive: true, force: true })
  console.log('No TALOS_KEY: packing without the dashboard widget and alerts.')
}
run('evenhub', ['pack', 'build/app.json', 'dist', '-o', 'clai.ehpk', '--sdk-ver', sdk])
