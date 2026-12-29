import assert from 'node:assert/strict'
import { once } from 'node:events'
import { createServer } from 'node:http'
import { watch } from '@vue/reactivity'
import { walletSessions } from './wallet_client.mjs'

const started = Promise.withResolvers()
const disconnected = Promise.withResolvers()
const calls = []
const server = createServer((req, res) => {
  calls.push([req.url, req.headers['wallet-cursor']])
  if (calls.length === 2) {
    res.once('close', disconnected.resolve)
    started.resolve()
    return
  }
  // Scripted account pages. Authentication is outside this transport test.
  const [id, cursor] = [['101', 'a'], null, ['201', 'b'], ['202', null], ['301', null]][calls.length - 1]
  res.writeHead(200, { 'Content-Type': 'application/json' })
  res.end(JSON.stringify({ items: [[id, 'AVAILABLE']], available: 2, history: 0, cursor }))
})

server.listen(0, '127.0.0.1')
await once(server, 'listening')
const timer = setTimeout(() => { throw Error('wallet session test timed out') }, 8000)
try {
  const sessions = walletSessions('http://127.0.0.1:' + server.address().port)
  const closed = { phase: 'closed', tab: null, items: [], totals: null, cursor: null }
  const a = sessions.begin()
  assert.equal(await a.open('available'), 'ready')
  const pending = a.more()
  await started.promise
  const seen = []
  const stop = watch(sessions.state, page => seen.push(page.items.map(row => row[0])))
  const b = sessions.begin()
  assert.deepEqual(sessions.state.value, closed)
  assert.equal(await b.open('available'), 'ready')
  await disconnected.promise
  assert.equal(await pending, 'obsolete')
  assert.equal(await a.open('history'), 'obsolete')
  assert.equal(await a.more(), 'obsolete')
  assert.equal(a.end(), 'obsolete')
  assert.equal(sessions.state.value.cursor, 'b')
  assert.equal(await b.more(), 'ready')
  assert.deepEqual(sessions.state.value.items.map(row => row[0]), ['201', '202'])
  assert.ok(!seen.flat().includes('101'))
  assert.deepEqual(calls, [
    ['/wallet/available', undefined], ['/wallet/available/next', 'a'],
    ['/wallet/available', undefined], ['/wallet/available/next', 'b']
  ])
  console.log('switch cleared=true oldHTTP=cancelled stale_callbacks=ignored new=201,202 requests=4')

  assert.equal(b.end(), 'closed')
  assert.deepEqual(sessions.state.value, closed)
  assert.equal(await b.open('available'), 'obsolete')
  const relogin = sessions.begin()
  assert.equal(await relogin.open('available'), 'ready')
  assert.equal(b.end(), 'obsolete')
  assert.equal(sessions.state.value.items[0][0], '301')
  assert.equal(calls.length, 5)
  assert.deepEqual(calls.at(-1), ['/wallet/available', undefined])
  stop()
  relogin.end()
  console.log('logout cleared=true relogin=301 old_end=ignored requests=5')
} finally {
  clearTimeout(timer)
  const closed = once(server, 'close')
  server.close()
  server.closeAllConnections()
  await closed
}
