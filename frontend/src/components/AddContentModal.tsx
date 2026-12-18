import { useRef, useState } from 'react'
import { api, type Preview, type UploadResult } from '../lib/api'
import { errorMessage, fmtDuration, platformLabel } from '../lib/utils'
import { ErrorBox, Icon, Modal, Spinner } from './ui'

export function AddContentModal({ onClose, onDone }: {
  onClose: () => void
  onDone: (msg: string) => void
}) {
  const [tab, setTab] = useState<'url' | 'text' | 'file'>('url')
  const [url, setUrl] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [checking, setChecking] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [uploading, setUploading] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [uploads, setUploads] = useState<UploadResult[]>([])
  const fileRef = useRef<HTMLInputElement>(null)

  const check = async () => {
    if (!url.trim()) return
    setChecking(true); setError(''); setPreview(null)
    try {
      setPreview(await api.previewUrl(url.trim()))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setChecking(false)
    }
  }

  const submitUrl = async () => {
    setError(''); setSubmitting(true)
    try {
      const r = await api.parseUrls(url)
      if (r.failed.length) throw new Error(r.failed[0].error)
      onDone(r.duplicates.length && !r.created.length
        ? '该链接已在采集箱中（已去重）。'
        : `已添加 ${r.created.length} 条内容。`)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSubmitting(false)
    }
  }

  const submitText = async () => {
    setError(''); setSubmitting(true)
    try {
      await api.createText(title.trim() || '手动录入内容', body)
      onDone('已保存手动录入的内容。')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSubmitting(false)
    }
  }

  const submitFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setUploading(true); setError('')
    try {
      const r = await api.uploadFiles(files)
      setUploads(r.created)
      const okCount = r.created.filter((u) => !u.error).length
      if (r.created.length > 0 && okCount === r.created.length) {
        onDone(okCount === 1
          ? `已导入《${r.created[0].filename}》。`
          : `已导入 ${okCount} 个文件。`)
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setUploading(false)
    }
  }

  const uploadedOkCount = uploads.filter((u) => !u.error).length
  const closeSafely = () => {
    if (uploadedOkCount > 0) onDone(`已导入 ${uploadedOkCount} 个文件。`)
    else onClose()
  }

  return (
    <Modal title="添加内容" onClose={closeSafely} width={620}>
      <div className="tabs">
        <button className={'tab' + (tab === 'url' ? ' active' : '')} onClick={() => setTab('url')}>链接 / BV号</button>
        <button className={'tab' + (tab === 'text' ? ' active' : '')} onClick={() => setTab('text')}>粘贴文字</button>
        <button className={'tab' + (tab === 'file' ? ' active' : '')} onClick={() => setTab('file')}>本地文件</button>
      </div>

      {tab === 'url' && (
        <div className="stack">
          <div>
            <label>视频或文章链接（支持直接填 BV 号，如 BV1iVKY6NEFh）</label>
            <textarea
              style={{ minHeight: 74 }}
              value={url}
              placeholder="https://www.bilibili.com/video/BV... 或 BV1xxxxxxxxxx 或任意网页文章链接"
              onChange={(e) => { setUrl(e.target.value); setPreview(null) }}
            />
          </div>
          <div className="row wrap">
            <button onClick={check} disabled={checking || !url.trim()}>
              {checking ? <span className="spinner" /> : <Icon name="search" />} 预览元数据
            </button>
            <span className="muted" style={{ fontSize: 12 }}>
              无字幕 B站视频将自动调用本地 Whisper 转写语音。
            </span>
          </div>
          {preview && (
            <div className="card preview-card" style={{ background: 'var(--bg-soft)' }}>
              {preview.cover_url && <img src={preview.cover_url} alt="" referrerPolicy="no-referrer" />}
              <div style={{ marginTop: 10, fontWeight: 600 }}>{preview.title}</div>
              <div className="source-meta" style={{ marginTop: 4 }}>
                <span className={preview.platform === 'bilibili' ? 'badge bili' : ''}>{platformLabel(preview.platform)}</span>
                {preview.author && <span className="meta-dot">{preview.author}</span>}
                {preview.duration_ms ? <span className="meta-dot tabular">{fmtDuration(preview.duration_ms)}</span> : null}
                {preview.duplicate && <span className="badge">已在库中</span>}
              </div>
              {preview.capabilities?.notes && (
                <div className="notice" style={{ marginTop: 10 }}>{preview.capabilities.notes}</div>
              )}
            </div>
          )}
          {error && <ErrorBox message={error} />}
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button onClick={onClose}>取消</button>
            <button className="primary" onClick={submitUrl} disabled={submitting || !url.trim()}>
              {submitting && <span className="spinner" />} 加入采集箱
            </button>
          </div>
        </div>
      )}

      {tab === 'text' && (
        <div className="stack">
          <div>
            <label>标题</label>
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="例如：某篇文章 / 会议记录" />
          </div>
          <div>
            <label>正文（至少 20 字）</label>
            <textarea
              style={{ minHeight: 180 }}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder="直接粘贴文字内容，空行会被当作段落分隔。"
            />
          </div>
          {error && <ErrorBox message={error} />}
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button onClick={onClose}>取消</button>
            <button className="primary" onClick={submitText} disabled={submitting || body.trim().length < 20}>
              {submitting && <span className="spinner" />} 保存
            </button>
          </div>
        </div>
      )}

      {tab === 'file' && (
        <div className="stack">
          <div
            className={'dropzone' + (dragOver ? ' drag-over' : '')}
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragOver(false)
              submitFiles(e.dataTransfer.files)
            }}
          >
            <div style={{ color: 'var(--accent)', marginBottom: 8 }}>
              <Icon name="upload" size={24} />
            </div>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>点击选择文件，或拖拽到此处上传</div>
            <div className="muted" style={{ fontSize: 12 }}>
              支持视频（mp4/mkv/mov）、音频（mp3/m4a/wav）、文档（PDF/DOCX/MD/TXT/HTML）与图片（需启用 OCR）
            </div>
            <input
              ref={fileRef}
              type="file"
              multiple
              style={{ display: 'none' }}
              accept=".mp4,.mkv,.mov,.avi,.webm,.mp3,.m4a,.wav,.flac,.pdf,.docx,.md,.txt,.html,.htm,.png,.jpg,.jpeg,.webp"
              onChange={(e) => submitFiles(e.target.files)}
            />
          </div>
          {uploading && <Spinner label="上传并解析中…" />}
          {uploads.map((u, idx) => (
            <div key={`${u.filename}-${idx}`} className="pick-row" style={{ justifyContent: 'space-between' }}>
              <span>{u.filename}</span>
              {u.error
                ? <span className="badge err">{u.error}</span>
                : <span className="badge ok">{u.status === 'parsed' ? '已解析' : '已导入'}</span>}
            </div>
          ))}
          {error && <ErrorBox message={error} />}
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button onClick={closeSafely}>{uploadedOkCount > 0 ? '完成并刷新' : '关闭'}</button>
          </div>
        </div>
      )}
    </Modal>
  )
}
