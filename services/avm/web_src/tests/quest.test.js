import test from 'node:test'
import assert from 'node:assert/strict'
import { isQuest, playOnQuest } from '../src/quest.js'
import { playMovie, streamUrl, getPlaybackFile, playbackInfo, prepareStream, prepareStreamStatus, setProgress } from '../src/api.js'

const descriptor = { movie_id: 7, media_path: '/api/quest/media/signed', state_path: '/api/quest/state/signed', position: 42 }
let sent, requests
function setup(native = true) {
  sent = []; requests = []
  globalThis.window = native ? { AvmQuest: { postMessage: data => sent.push(JSON.parse(data)) } } : {}
  globalThis.localStorage = { getItem: () => 'test-admin-token' }
  globalThis.fetch = async (url, options) => { requests.push({ url, options }); return Response.json(descriptor) }
}

test('ordinary browser retains the server playback route', async () => {
  setup(false)
  assert.equal(isQuest(), false)
  assert.equal(await playOnQuest(7), false)
  await playMovie(7)
  assert.equal(requests[0].url, '/api/movies/7/play')
  assert.equal(sent.length, 0)
})

test('web stream, remux, and progress refer to the same file', async () => {
  setup(false)
  await getPlaybackFile(7)
  assert.equal(streamUrl(7, 9), '/api/stream/7?file_id=9')
  assert.equal(streamUrl(7, 9, 123), '/api/stream/7?file_id=9&r=123')
  await playbackInfo(7, 9)
  await prepareStream(7, 9)
  await prepareStreamStatus(7, 9)
  await setProgress(7, { file_id: 9, position: 1500, duration: 3600 })
  assert.deepEqual(requests.map(r => r.url), [
    '/api/movies/7/playback-file', '/api/movies/7/playback-info?file_id=9',
    '/api/movies/7/prepare-stream?file_id=9', '/api/movies/7/prepare-stream/status?file_id=9',
    '/api/movies/7/progress',
  ])
  assert.deepEqual(JSON.parse(requests[4].options.body), { file_id: 9, position: 1500, duration: 3600 })
})

test('Quest gets an authenticated scoped descriptor, preserving resume and file choice', async () => {
  setup()
  await playMovie(7, { file_id: 9, start_at: 0, queue: true })
  assert.equal(requests[0].url, '/api/quest/playback/7')
  assert.deepEqual(JSON.parse(requests[0].options.body), { file_id: 9, start_at: 0 })
  assert.equal(requests[0].options.headers['X-Access-Token'], 'test-admin-token')
  assert.deepEqual(sent[0], { ...descriptor, queue: true })
  assert.ok(!JSON.stringify(sent).includes('test-admin-token'))
  await playOnQuest(7)
  assert.equal(JSON.parse(requests[1].options.body).start_at, null)
})

test('invalid IDs and folder requests never reach the native bridge or server', async () => {
  setup()
  for (const id of [0, -1, 'x', 1.2, Number.MAX_SAFE_INTEGER + 1]) await assert.rejects(playOnQuest(id))
  await assert.rejects(playOnQuest(7, { reveal: true }))
  assert.equal(sent.length, 0)
  assert.equal(requests.length, 0)
})

test('backend and connection failures are surfaced without launching a player', async () => {
  setup()
  globalThis.fetch = async () => Response.json({ detail: 'File unavailable' }, { status: 404 })
  await assert.rejects(playOnQuest(7), /File unavailable/)
  globalThis.fetch = async () => { throw Error('offline') }
  await assert.rejects(playOnQuest(7), /无法连接服务器/)
  assert.equal(sent.length, 0)
})
