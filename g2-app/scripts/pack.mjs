// Build and pack the app for one TALOS server:
//   TALOS_URL=https://my-mac.tailnet.ts.net npm run pack
// The Even app only allows network access to hosts named in the manifest, so
// the address has to be known when packing.
import { execFileSync } from 'node:child_process'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'

const url = process.env.TALOS_URL && new URL(process.env.TALOS_URL)
if (url?.protocol !== 'https:') {
  console.error('Set TALOS_URL to your server\'s https address, for example:\n  TALOS_URL=https://my-mac.tailnet.ts.net npm run pack')
  process.exit(1)
}

const manifest = JSON.parse(readFileSync('app.json', 'utf8'))
manifest.permissions.find((p) => p.name === 'network').whitelist = [url.origin]
mkdirSync('build', { recursive: true })
writeFileSync('build/app.json', JSON.stringify(manifest, null, 2))

const sdk = JSON.parse(readFileSync('node_modules/@evenrealities/even_hub_sdk/package.json', 'utf8')).version
const run = (cmd, args) => execFileSync('npx', [cmd, ...args], { stdio: 'inherit', env: { ...process.env, VITE_TALOS_URL: url.origin } })
run('tsc', [])
run('vite', ['build'])
run('evenhub', ['pack', 'build/app.json', 'dist', '-o', 'clai.ehpk', '--sdk-ver', sdk])
