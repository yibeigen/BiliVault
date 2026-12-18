/** 格式工具、共享常量与文件导出辅助。 */

export function fmtDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || ms <= 0) return ''
  const s = Math.round(ms / 1000)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  return h
    ? `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`
    : `${m}:${String(sec).padStart(2, '0')}`
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export function fmtBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return '未知'
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let v = bytes
  let i = 0
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${units[i]}`
}

export function elapsedMs(start?: string | null, end?: string | null): string {
  if (!start) return ''
  const endTime = end ? new Date(end).getTime() : Date.now()
  const diff = Math.max(0, endTime - new Date(start).getTime())
  const s = Math.round(diff / 1000)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}

export function sanitizeFilename(name: string): string {
  return (name || 'document').replace(/[\\/:*?"<>|\r\n\t]+/g, '_').trim() || 'document'
}

function downloadBlob(filename: string, ext: string, mime: string, content: string): void {
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${sanitizeFilename(filename)}.${ext}`
  a.click()
  URL.revokeObjectURL(url)
}

export function downloadMarkdown(filename: string, content: string): void {
  downloadBlob(filename, 'md', 'text/markdown;charset=utf-8', content)
}

export function downloadHtml(filename: string, content: string): void {
  downloadBlob(filename, 'html', 'text/html;charset=utf-8', content)
}

export function errorMessage(err: unknown, fallback = '操作失败'): string {
  if (err instanceof Error && err.message) return err.message
  if (typeof err === 'string' && err) return err
  return fallback
}

export const STATUS_LABEL: Record<string, string> = {
  collected: '待解析',
  parsing: '解析中',
  parsed: '已解析',
  parse_failed: '解析失败',
  distilled: '已蒸馏',
  queued: '排队中',
  running: '执行中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
  paused: '已暂停',
}

export function statusClass(status: string): string {
  if (['parsed', 'completed', 'distilled'].includes(status)) return 'ok'
  if (['parse_failed', 'failed'].includes(status)) return 'err'
  if (['parsing', 'running', 'queued'].includes(status)) return 'busy'
  if (status === 'paused') return 'warn'
  return 'muted'
}

export const TYPE_LABEL: Record<string, string> = {
  video: '视频',
  article: '文章',
  audio: '音频',
  document: '文档',
  image: '图片',
  local_file: '文件',
}

export const PLATFORM_LABEL: Record<string, string> = {
  bilibili: 'B站',
  web: '网页',
  local: '本地',
}

export function platformLabel(platform: string | null | undefined): string {
  if (!platform) return '未知来源'
  return PLATFORM_LABEL[platform] || platform
}

export const DOC_LABEL: Record<string, string> = {
  summary: '精华摘要',
  transcript: '完整转写稿',
  deep_dive: '深度解析稿',
  learning_guide: '系统学习资料',
  synthesis: '合并综述',
}

export const DOC_SHORT: Record<string, string> = {
  summary: '摘要',
  transcript: '转写',
  deep_dive: '深度',
  learning_guide: '学习',
  synthesis: '综述',
}

export const OUTPUT_OPTIONS = [
  { key: 'summary', label: '精华摘要' },
  { key: 'transcript', label: '完整转写稿' },
  { key: 'deep_dive', label: '深度解析稿' },
  { key: 'learning_guide', label: '系统学习资料' },
] as const
