import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { once } from 'node:events'
import { watch } from '@vue/reactivity'
import { walletClient } from './wallet_client.mjs'

const entered = Promise.withResolvers()
const cancelled = Promise.withResolvers()
const calls = []
const page = (id, cursor) => [200, { items: [[id, 'AVAILABLE']], available: 2, history: 1, cursor }]
const stale = [409, { error: 'REFRESH_REQUIRED' }]
const script = [page(51, 'a'), stale, page(52, 'b'), stale, page(53, 'c'),
  page(52, null), page(54, 'd'), null,
  [200, { items: [[40, 'USED']], available: 2, history: 1, cursor: null }],
  [503, { error: 'UNAVAILABLE' }]]
const server = createServer((req, res) => {
  calls.push([req.url, req.headers['wallet-cursor']])
  const reply = script.shift()
  if (reply === null) {
    res.once('close', () => cancelled.resolve(!res.writableEnded))
    entered.resolve()
    return
  }
  const [code, body] = reply ?? [500, {}]
  res.writeHead(code, { 'Content-Type': 'application/json' })
  res.end(JSON.stringify(body))
})
server.listen(0, '127.0.0.1')
await once(server, 'listening')
const timer = setTimeout(() => { throw Error('HTTP test timeout') }, 10000)
const view = walletClient('http://127.0.0.1:' + server.address().port)
const blocked = []
// Re-enter immediately when a populated list is cleared.
const stop = watch(() => view.state.value.items.length, (length) => {
  if (!length) blocked.push(view.more())
})
try {
  await view.open('available')
  const first = view.more()
  assert.equal(view.more(), 'ignored')
  assert.equal(await first, 'ready')
  assert.equal(await view.more(), 'paused')
  assert.deepEqual(view.state.value, {
    phase: 'paused', tab: 'available', items: [], totals: null, cursor: null
  })
  assert.deepEqual(blocked, ['ignored', 'ignored'])
  assert.equal(view.more(), 'ignored')
  assert.deepEqual(calls, [['/wallet/available', undefined], ['/wallet/available/next', 'a'],
    ['/wallet/available', undefined], ['/wallet/available/next', 'b']])
  console.log('paused requests=4 reload=1 blockedOnClear=2')
  await view.open('available')
  await view.more()
  assert.deepEqual(view.state.value.items.map(x => x[0]), [53, 52])
  assert.equal(view.more(), 'ignored')
  await view.open('available')
  const old = view.more()
  await entered.promise
  await view.open('history')
  assert.equal(await old, 'obsolete')
  assert.equal(await cancelled.promise, true)
  assert.deepEqual(view.state.value.items, [[40, 'USED']])
  assert.equal(view.state.value.tab, 'history')
  assert.equal(await view.open('available'), 'error')
  assert.equal(view.more(), 'ignored')
  view.close()
  assert.equal(view.state.value.phase, 'closed')
  assert.equal(calls.length, 10)
  console.log('manual=53,52 oldHTTP=cancelled history=40 unavailable=error requests=10')
} finally {
  stop()
  view.close()
  server.close()
  server.closeAllConnections()
  clearTimeout(timer)
}
