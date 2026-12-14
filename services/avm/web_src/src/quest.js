// The native listener is installed only for the configured AVM origin.
export const isQuest = () => typeof window !== 'undefined' && typeof window.AvmQuest?.postMessage === 'function'

export async function playOnQuest(id, body = {}) {
  if (!isQuest()) return false
  if (body.reveal) throw new Error('头显上无法打开服务器文件夹')
  const movieId = Number(id)
  if (!Number.isSafeInteger(movieId) || movieId <= 0) throw new Error('无效的影片')
  const { questPlayback } = await import('./api.js')
  const playback = await questPlayback(movieId, { file_id: body.file_id || null, start_at: body.start_at ?? null })
  window.AvmQuest.postMessage(JSON.stringify({ ...playback, queue: !!body.queue }))
  return true
}
