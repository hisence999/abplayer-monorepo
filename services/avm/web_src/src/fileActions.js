import { post } from './api.js'
import { confirmDialog, fmtSize, toast } from './utils.js'
import { t } from './i18n/index.js'

// 快照预览和请求共用相同的目标，确认期间列表刷新不改变删除范围。
export async function confirmFileDelete(files, { kind, keepId, recordsOnly = false, permanent = false } = {}) {
  if (!files.length) throw new Error(t('stats.noFiles'))
  const body = {
    target_file_ids: files.map(f => f.file_id ?? f.id),
    expected_paths: files.map(f => f.path),
  }
  const bytes = files.reduce((sum, f) => sum + Number(f.size || 0), 0)
  const path = [`${files.length} ${t('maint.files')} · ${bytes ? fmtSize(bytes) : '0 B'}`, ...body.expected_paths].join('\n')
  const title = recordsOnly ? t('maint.delRecTitle') : permanent ? t('detail.permanent') : t('detail.delToTrash')
  const desc = recordsOnly
    ? t('detail.delFromDbDesc') + '\n' + path
    : t(permanent ? 'detail.delWithFileDesc' : 'detail.delToTrashDesc', { path })
  if (!await confirmDialog(title, desc, { danger: true, okText: title })) return null
  if (!recordsOnly) {
    body.to_recycle_bin = !permanent
    if (kind) Object.assign(body, { kind, keep_file_id: keepId })
  }
  const result = await post(recordsOnly ? '/files/delete-records' : '/files/delete', body)
  const done = result.deleted_ids.length
  if (result.failed.length) {
    const first = result.failed[0]
    toast(`${done}/${files.length} · ${first.path} · ${first.error}`, 'err', 8000)
  } else {
    toast(recordsOnly ? t('detail.deleted') : t('maint.cleaned', { n: done }), 'ok')
  }
  return result
}
