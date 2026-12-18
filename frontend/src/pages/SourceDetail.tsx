import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type DocDetail, type EvidenceItem, type Keyframe, type SourceDetail } from '../lib/api'
import { useAppState } from '../lib/appState'
import { useToast } from '../lib/toast'
import {
  DOC_LABEL, OUTPUT_OPTIONS, STATUS_LABEL, downloadHtml, downloadMarkdown, errorMessage,
  fmtDuration, platformLabel, statusClass,
} from '../lib/utils'
import { Markdown } from '../components/Markdown'
import { CustomModelModal } from '../components/CustomModelModal'
import { Checkbox, Confirm, ErrorBox, Icon, Lightbox, Modal, Spinner, Timestamp } from '../components/ui'

interface BiliPart {
  page: number
  cid?: number
  part?: string
  duration?: number
}

export function SourceDetailPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { refreshCounts } = useAppState()
  const { toast } = useToast()

  const [data, setData] = useState<SourceDetail | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [tab, setTab] = useState('transcript')
  const [docId, setDocId] = useState('')
  const [selected, setSelected] = useState<string[]>(['summary', 'deep_dive', 'transcript'])
  const [subOpen, setSubOpen] = useState(false)
  const [downloadVideo, setDownloadVideo] = useState(false)
  const [noteEdit, setNoteEdit] = useState(false)
  const [noteDraft, setNoteDraft] = useState('')
  const [tagsDraft, setTagsDraft] = useState('')
  const [activeSeg, setActiveSeg] = useState('')
  const [highlightSeg, setHighlightSeg] = useState('')
  const [segQuery, setSegQuery] = useState('')
  const [showBiliEmbed, setShowBiliEmbed] = useState(false)
  const [embedStartSec, setEmbedStartSec] = useState<number | null>(null)
  const [activeKf, setActiveKf] = useState<Keyframe | null>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const segRefs = useRef<Record<string, HTMLDivElement | null>>({})
  const autoPickedFor = useRef('')

  const load = useCallback(async () => {
    if (!id) return
    try {
      const d = await api.getSource(id)
      setData(d)
      setError('')
      if (autoPickedFor.current !== id && d.documents.length > 0) {
        autoPickedFor.current = id
        const preferred =
          d.documents.find((x) => x.document_type === 'deep_dive')
          || d.documents.find((x) => x.document_type === 'summary')
          || d.documents.find((x) => x.document_type === 'learning_guide')
        if (preferred) {
          setTab(`doc:${preferred.id}`)
          setDocId(preferred.id)
        }
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    autoPickedFor.current = ''
    setLoading(true)
    setData(null)
    setTab('transcript')
    setDocId('')
    setSegQuery('')
    setShowBiliEmbed(false)
    setEmbedStartSec(null)
    load()
  }, [load])

  const hasActiveJob = useMemo(
    () => Boolean(data?.jobs.some((j) => j.status === 'running' || j.status === 'queued')),
    [data?.jobs],
  )

  useEffect(() => {
    if (!hasActiveJob) return
    let alive = true
    const t = window.setInterval(() => {
      if (alive) load()
    }, 2500)
    return () => { alive = false; window.clearInterval(t) }
  }, [hasActiveJob, load])

  const filteredSegments = useMemo(() => {
    if (!data) return []
    const q = segQuery.trim().toLowerCase()
    if (!q) return data.segments
    return data.segments.filter((s) => s.text.toLowerCase().includes(q))
  }, [data, segQuery])

  if (loading) return <Spinner label="加载内容详情…" />
  if (!data) return <ErrorBox message={error || '内容不存在'} onRetry={load} />

  const isVideo = data.source_type === 'video'
  const videoRel = isVideo ? (data.extra?.file_relpath as string | undefined) : undefined
  const videoUrl = videoRel ? api.fileUrl(videoRel) : null
  const bvid = typeof data.extra?.bvid === 'string' ? data.extra.bvid : ''
  const currentPage = typeof data.extra?.page === 'number' ? data.extra.page : 1
  const biliPages = Array.isArray(data.extra?.pages) ? (data.extra.pages as BiliPart[]) : []
  const hasText = data.segments.length > 0

  const handleParse = async () => {
    setBusy('parse'); setError('')
    try {
      const r = await api.parseSource(data.id, { download_video: downloadVideo })
      toast(r.downloaded_video ? '解析完成（已下载原视频到本地）' : '解析完成', 'ok')
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy('')
    }
  }

  const handleDistill = async () => {
    setBusy('distill'); setError('')
    try {
      await api.distill(data.id, selected)
      toast('蒸馏任务已提交，正在后台处理', 'ok')
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy('')
    }
  }

  const seek = (ms: number) => {
    const sec = Math.max(0, Math.floor(ms / 1000))
    if (videoRef.current) {
      videoRef.current.currentTime = ms / 1000
      videoRef.current.play().catch(() => {})
    } else if (showBiliEmbed && bvid) {
      setEmbedStartSec(sec)
    } else if (data.original_url && isVideo) {
      const joiner = data.original_url.includes('?') ? '&' : '?'
      window.open(`${data.original_url}${joiner}t=${sec}`, '_blank', 'noreferrer')
    }
  }

  const jumpToSegment = (segmentId: string) => {
    setTab('transcript')
    setDocId('')
    setSegQuery('')
    setHighlightSeg(segmentId)
    window.setTimeout(() => {
      const el = segRefs.current[segmentId]
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }, 60)
    const seg = data.segments.find((s) => s.id === segmentId)
    if (seg?.start_ms !== null && seg?.start_ms !== undefined) {
      seek(seg.start_ms)
    }
  }

  const copyTranscript = async () => {
    const full = data.segments.map((s) => s.text).join('\n')
    try {
      await navigator.clipboard.writeText(full)
      toast('已复制全部文字稿到剪贴板', 'ok')
    } catch {
      toast('复制失败，请手动选择导出', 'err')
    }
  }

  const importPart = async (part: BiliPart) => {
    if (!bvid) return
    const partUrl = `https://www.bilibili.com/video/${bvid}?p=${part.page}`
    try {
      const r = await api.parseUrls(partUrl)
      if (r.created.length > 0) {
        toast(`已导入 P${part.page}，点击前往处理`, 'ok')
        await refreshCounts()
        nav(`/source/${r.created[0].id}`)
      } else if (r.duplicates.length > 0) {
        toast(`P${part.page} 已在采集箱中，正在跳转`, 'info')
        nav(`/source/${r.duplicates[0].id}`)
      }
    } catch (e) {
      toast(errorMessage(e), 'err')
    }
  }

  const openNoteEditor = () => {
    setNoteDraft(data.note || '')
    setTagsDraft((data.tags || []).join(', '))
    setNoteEdit(true)
  }

  const saveMeta = async () => {
    setBusy('meta')
    try {
      const tags = tagsDraft.split(/[,，]/).map((s) => s.trim()).filter(Boolean)
      await api.patchSource(data.id, { note: noteDraft, tags })
      setNoteEdit(false)
      toast('已保存标签与备注', 'ok')
      await load()
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setBusy('')
    }
  }

  const docIdsKey = data.documents.map((d) => d.id).join(',')

  const tabItems = [
    { key: 'transcript', label: `文字稿 (${data.segments.length})` },
    ...data.documents.map((d) => ({ key: `doc:${d.id}`, label: DOC_LABEL[d.document_type] || d.document_type })),
    ...(data.keyframes.length > 0 ? [{ key: 'keyframes', label: `关键帧 (${data.keyframes.length})` }] : []),
    { key: 'evidence', label: '来源与证据' },
  ]

  const biliEmbedUrl = bvid
    ? `https://player.bilibili.com/player.html?bvid=${encodeURIComponent(bvid)}&page=${currentPage}&high_quality=1&autoplay=${embedStartSec !== null ? 1 : 0}${embedStartSec !== null ? `&t=${embedStartSec}` : ''}`
    : ''

  return (
    <div className="fade-in">
      <div className="page-head">
        <div>
          <h1 className="page-title">{data.title || '未命名内容'}</h1>
          <div className="row wrap" style={{ marginTop: 8 }}>
            <span className={data.platform === 'bilibili' ? 'badge bili' : 'badge'}>
              {platformLabel(data.platform)}
            </span>
            <span className={'badge ' + statusClass(data.status)}>{STATUS_LABEL[data.status] || data.status}</span>
            {data.duration_ms ? <span className="badge tabular">{fmtDuration(data.duration_ms)}</span> : null}
            <span className="badge tabular">{data.segments.length} 段文字</span>
            {data.keyframes.length > 0 && (
              <span className="badge ok tabular">{data.keyframes.length} 张截图</span>
            )}
            {data.tags?.map((t) => <span key={t} className="badge">#{t}</span>)}
          </div>
        </div>
        <div className="row wrap">
          {bvid && !videoUrl && (
            <button
              className={showBiliEmbed ? 'bili-btn' : ''}
              onClick={() => setShowBiliEmbed((v) => !v)}
              title="在当前页面嵌入 B站播放器，边看视频边读图文笔记"
            >
              <Icon name="tv" size={15} /> {showBiliEmbed ? '收起内嵌播放器' : '内嵌 B站播放'}
            </button>
          )}
          {data.original_url && (
            <a href={data.original_url} target="_blank" rel="noreferrer" className="btn">
              <Icon name="external" size={15} /> 原视频
            </a>
          )}
          <button className="primary" onClick={handleDistill} disabled={!hasText || selected.length === 0 || busy === 'distill'}>
            {busy === 'distill' ? <span className="spinner" /> : <Icon name="sparkles" size={15} />} 生成图文文稿
          </button>
        </div>
      </div>

      {error && <ErrorBox message={error} onRetry={load} />}
      {data.parse_error && (
        <div className="card" style={{ borderColor: 'var(--err)', background: 'var(--err-soft)', marginBottom: 16 }}>
          <strong style={{ color: 'var(--err)' }}>解析状态</strong>
          <div style={{ fontSize: 13, marginTop: 6, whiteSpace: 'pre-wrap' }}>{data.parse_error}</div>
          <div className="row wrap" style={{ marginTop: 10 }}>
            <Link to="/settings" className="btn small primary">设置：扫码登录 B站 / 开启语音转写</Link>
            <button className="small" onClick={() => setSubOpen(true)}>导入字幕文件</button>
            <button className="small" onClick={handleParse} disabled={busy === 'parse'}>重试解析</button>
          </div>
        </div>
      )}

      <div className="detail">
        <div className="detail-meta">
          <div className="card">
            {data.cover_relpath && (
              <img className="detail-cover" src={api.fileUrl(data.cover_relpath)} alt="" />
            )}
            {videoUrl && (
              <video ref={videoRef} src={videoUrl} controls style={{ width: '100%', marginTop: 10, borderRadius: 8 }} />
            )}
            {data.description && (
              <div
                style={{
                  fontSize: 12.5, marginTop: 10, display: '-webkit-box',
                  WebkitLineClamp: 3, WebkitBoxOrient: 'vertical', overflow: 'hidden',
                }}
                className="dim"
              >
                {data.description}
              </div>
            )}
            {(data.author || data.published_at) && (
              <div className="source-meta" style={{ marginTop: 8 }}>
                {data.author && <span>{data.author}</span>}
                {data.published_at && <span className="meta-dot">{data.published_at.slice(0, 10)}</span>}
              </div>
            )}
            {data.note && (
              <div className="notice" style={{ marginTop: 10 }}>
                <strong>备注：</strong>{data.note}
              </div>
            )}
            <button className="small ghost" style={{ marginTop: 8, paddingLeft: 0 }} onClick={openNoteEditor}>
              编辑标签与备注
            </button>
          </div>

          <div className="card">
            <h3 className="section-title">生成图文文稿</h3>
            <div className="stack" style={{ gap: 6 }}>
              {OUTPUT_OPTIONS.map((o) => (
                <label key={o.key} className="row" style={{ margin: 0, fontSize: 13, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    style={{ width: 'auto' }}
                    checked={selected.includes(o.key)}
                    onChange={(e) => {
                      setSelected(e.target.checked
                        ? [...selected, o.key] : selected.filter((x) => x !== o.key))
                    }}
                  />
                  {o.label}
                  {data.documents.some((d) => d.document_type === o.key) && (
                    <span className="badge ok">已生成</span>
                  )}
                </label>
              ))}
            </div>
            <button
              className="primary"
              style={{ width: '100%', marginTop: 12 }}
              disabled={!hasText || selected.length === 0 || busy === 'distill'}
              onClick={handleDistill}
            >
              {busy === 'distill' ? <span className="spinner" /> : '更新 / 生成所选文稿'}
            </button>
            <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
              {hasText
                ? (isVideo ? '视频摘要与解析稿会自动按章节截取画面并配图。' : '将生成结构化知识文稿。')
                : '需先解析文字稿或导入字幕。'}
            </div>

            <details style={{ marginTop: 12, borderTop: '1px solid var(--border)', paddingTop: 10 }}>
              <summary className="dim" style={{ fontSize: 12.5, cursor: 'pointer' }}>更多操作与状态</summary>
              <div className="stack" style={{ gap: 8, marginTop: 10 }}>
                {isVideo && !videoUrl && (
                  <Checkbox
                    checked={downloadVideo}
                    onChange={setDownloadVideo}
                    label="重新解析时下载原视频到本地"
                  />
                )}
                <div className="row wrap">
                  <button className="small grow" onClick={handleParse} disabled={busy === 'parse'}>
                    {busy === 'parse' ? <span className="spinner" /> : <Icon name="refresh" />} {hasText ? '重新解析' : '开始解析'}
                  </button>
                  <button className="small" onClick={() => setSubOpen(true)}>导入字幕</button>
                </div>
                {data.jobs.slice(0, 3).map((j) => (
                  <Link to="/jobs" key={j.id} className="row spread" style={{ fontSize: 12 }}>
                    <span className="mono dim">{j.id.slice(0, 12)}…</span>
                    <span className={'badge ' + statusClass(j.status)}>{STATUS_LABEL[j.status] || j.status}</span>
                  </Link>
                ))}
              </div>
            </details>
          </div>

          {biliPages.length > 1 && (
            <div className="card">
              <h3 className="section-title">视频分 P（共 {biliPages.length} 集）</h3>
              <div className="stack" style={{ gap: 5, maxHeight: 220, overflowY: 'auto' }}>
                {biliPages.map((p) => {
                  const isCurrent = p.page === currentPage
                  return (
                    <div
                      key={p.page}
                      className={'pick-row' + (isCurrent ? ' selected' : '')}
                      style={{ padding: '6px 9px', alignItems: 'center', justifyContent: 'space-between' }}
                      onClick={() => { if (!isCurrent) importPart(p) }}
                      title={isCurrent ? '当前分P' : '点击导入并打开该分P'}
                    >
                      <span style={{ fontSize: 12.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        P{p.page} {p.part || ''}
                      </span>
                      <span className="badge muted tabular" style={{ flexShrink: 0 }}>
                        {isCurrent ? '当前' : p.duration ? fmtDuration(p.duration * 1000) : '导入'}
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </div>

        <div className="card" style={{ minWidth: 0 }}>
          {showBiliEmbed && biliEmbedUrl && (
            <div className="bili-embed-wrap fade-in">
              <iframe
                key={biliEmbedUrl}
                src={biliEmbedUrl}
                title="B站内嵌播放器"
                allowFullScreen
                referrerPolicy="no-referrer"
                sandbox="allow-scripts allow-same-origin allow-popups allow-presentation"
              />
            </div>
          )}

          <div className="tabs">
            {tabItems.map((t) => (
              <button
                key={t.key}
                className={'tab' + (tab === t.key || (t.key.startsWith('doc:') && docId === t.key.slice(4)) ? ' active' : '')}
                onClick={() => {
                  setTab(t.key)
                  setDocId(t.key.startsWith('doc:') ? t.key.slice(4) : '')
                }}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab === 'transcript' && (
            hasText ? (
              <div>
                <div className="row wrap spread" style={{ marginBottom: 12 }}>
                  <div className="search-box" style={{ maxWidth: 280 }}>
                    <Icon name="search" size={14} />
                    <input
                      placeholder="在文字稿内搜索关键词…"
                      value={segQuery}
                      onChange={(e) => setSegQuery(e.target.value)}
                    />
                    {segQuery && (
                      <button type="button" className="ghost small" style={{ padding: 2 }} onClick={() => setSegQuery('')}>
                        <Icon name="close" size={13} />
                      </button>
                    )}
                  </div>
                  <div className="row wrap">
                    <span className="dim tabular" style={{ fontSize: 12 }}>
                      {segQuery ? `命中 ${filteredSegments.length}/${data.segments.length} 段` : `共 ${data.segments.length} 段`}
                    </span>
                    <button className="small" onClick={copyTranscript}>
                      <Icon name="copy" size={13} /> 复制全文
                    </button>
                    <button
                      className="small"
                      onClick={async () => {
                        try {
                          const r = await api.transcript(data.id)
                          downloadMarkdown(`${data.title}-转写稿`, r.markdown)
                          toast('转写稿已导出', 'ok')
                        } catch (err) {
                          toast(errorMessage(err), 'err')
                        }
                      }}
                    >
                      <Icon name="download" size={13} /> 导出转写稿
                    </button>
                  </div>
                </div>
                <div className="seg-list">
                  {filteredSegments.map((s) => (
                    <div
                      key={s.id}
                      ref={(el) => { segRefs.current[s.id] = el }}
                      className={'seg' + (activeSeg === s.id ? ' active' : '') + (highlightSeg === s.id ? ' highlight' : '')}
                      onMouseEnter={() => setActiveSeg(s.id)}
                      onMouseLeave={() => setActiveSeg('')}
                    >
                      {s.start_ms !== null && <Timestamp ms={s.start_ms} onSeek={seek} />}
                      {s.page_number ? <span className="badge muted">P{s.page_number}</span> : null}
                      <span style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{s.text}</span>
                    </div>
                  ))}
                  {filteredSegments.length === 0 && (
                    <div className="notice center">没有找到包含「{segQuery}」的段落。</div>
                  )}
                </div>
              </div>
            ) : (
              <div className="center" style={{ padding: 40 }}>
                <p className="dim">还没有文字稿。先解析内容，或导入字幕文件。</p>
                <div className="row" style={{ justifyContent: 'center' }}>
                  <button onClick={handleParse} disabled={busy === 'parse'}>解析</button>
                  <button className="primary" onClick={() => setSubOpen(true)}>导入字幕</button>
                </div>
              </div>
            )
          )}

          {tab === 'keyframes' && (
            <div className="keyframe-grid">
              {data.keyframes.map((kf) => (
                <div
                  key={kf.id}
                  className="keyframe-card"
                  onClick={() => setActiveKf(kf)}
                  title="点击查看大图或跳转到该时间点"
                >
                  {kf.file_relpath && <img src={api.fileUrl(kf.file_relpath)} alt="" loading="lazy" />}
                  <div className="kf-meta">
                    <div className="row spread">
                      {kf.timestamp_ms != null && (
                        <button
                          type="button"
                          className="ts-pill"
                          onClick={(e) => { e.stopPropagation(); seek(kf.timestamp_ms!) }}
                        >
                          <Icon name="play" size={9} strokeWidth={2.5} />
                          {fmtDuration(kf.timestamp_ms)}
                        </button>
                      )}
                      <span className="muted" style={{ fontSize: 11 }}>点击放大</span>
                    </div>
                    {kf.ocr_text && <div className="dim" style={{ marginTop: 6 }}>{kf.ocr_text.slice(0, 80)}</div>}
                  </div>
                </div>
              ))}
            </div>
          )}

          {tab === 'evidence' && (
            <EvidenceTab docIdsKey={docIdsKey} onJumpSegment={jumpToSegment} />
          )}

          {docId && (
            <DocView
              docId={docId}
              onSeek={seek}
              onDeleted={async () => {
                setDocId('')
                setTab('transcript')
                await Promise.all([load(), refreshCounts()])
              }}
              onOpenFull={() => nav(`/document/${docId}`)}
            />
          )}
        </div>
      </div>

      {activeKf && activeKf.file_relpath && (
        <Lightbox
          src={api.fileUrl(activeKf.file_relpath)}
          caption={
            [
              activeKf.timestamp_ms != null ? `画面时间：${fmtDuration(activeKf.timestamp_ms)}` : '',
              activeKf.visual_description || '',
              activeKf.ocr_text || '',
            ].filter(Boolean).join(' · ')
          }
          action={activeKf.timestamp_ms != null ? (
            <button
              className="primary small"
              onClick={() => {
                const ms = activeKf.timestamp_ms!
                setActiveKf(null)
                seek(ms)
              }}
            >
              <Icon name="play" size={13} /> 跳转到 {fmtDuration(activeKf.timestamp_ms)}
            </button>
          ) : undefined}
          onClose={() => setActiveKf(null)}
        />
      )}

      {subOpen && (
        <SubtitleModal
          sourceId={data.id}
          onClose={() => setSubOpen(false)}
          onDone={async () => {
            setSubOpen(false)
            toast('字幕已导入', 'ok')
            await Promise.all([load(), refreshCounts()])
          }}
        />
      )}

      {noteEdit && (
        <Modal title="编辑标签与备注" onClose={() => setNoteEdit(false)} width={480}>
          <div className="stack">
            <div>
              <label>标签（用逗号分隔）</label>
              <input value={tagsDraft} onChange={(e) => setTagsDraft(e.target.value)} placeholder="React, 视频笔记" />
            </div>
            <div>
              <label>备注</label>
              <textarea value={noteDraft} onChange={(e) => setNoteDraft(e.target.value)} />
            </div>
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <button onClick={() => setNoteEdit(false)}>取消</button>
              <button className="primary" onClick={saveMeta} disabled={busy === 'meta'}>
                {busy === 'meta' && <span className="spinner" />} 保存
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}

function DocView({ docId, onSeek, onDeleted, onOpenFull }: {
  docId: string
  onSeek: (ms: number) => void
  onDeleted: () => void
  onOpenFull: () => void
}) {
  const { toast } = useToast()
  const [doc, setDoc] = useState<DocDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [confirmDel, setConfirmDel] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [modelModalOpen, setModelModalOpen] = useState(false)

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError('')
    api.getDocument(docId)
      .then((d) => { if (alive) setDoc(d) })
      .catch((e) => { if (alive) setError(errorMessage(e)) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [docId])

  if (loading) return <Spinner label="加载文稿…" />
  if (error) return <ErrorBox message={error} />
  if (!doc) return null

  const copyMd = async () => {
    try {
      await navigator.clipboard.writeText(doc.markdown || '')
      toast('已复制 Markdown 到剪贴板', 'ok')
    } catch {
      toast('复制失败', 'err')
    }
  }

  const isLocalRuleDoc =
    doc.document_type !== 'transcript'
    && (!doc.structured_json?.provider || doc.structured_json.provider === 'local_python' || doc.structured_json.provider === 'deterministic')

  return (
    <div>
      {isLocalRuleDoc && (
        <div
          className="notice"
          style={{
            marginBottom: 12,
            borderColor: 'color-mix(in srgb, var(--warn) 40%, transparent)',
            background: 'var(--warn-soft)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 10,
            flexWrap: 'wrap',
          }}
        >
          <span>
            当前为<strong>本地规则摘录版</strong>（未接 AI，不会纠正语音错字）。接入任意中转站/大模型 API（仅用于总结文章）后点左侧「更新 / 生成所选文稿」即可升级为 AI 精修版。
          </span>
          <button type="button" className="small primary" onClick={() => setModelModalOpen(true)}>
            <Icon name="sparkles" size={13} /> 添加自定义模型
          </button>
        </div>
      )}
      {modelModalOpen && (
        <CustomModelModal
          onClose={() => setModelModalOpen(false)}
          onSaved={() => { setModelModalOpen(false) }}
        />
      )}
      <div className="row wrap spread" style={{ marginBottom: 14, paddingBottom: 10, borderBottom: '1px solid var(--border)' }}>
        <span className="dim tabular" style={{ fontSize: 12 }}>
          {DOC_LABEL[doc.document_type] || doc.document_type} · v{doc.version} · {(doc.markdown || '').length} 字 · 证据 {doc.evidence.length} 条
        </span>
        <div className="row wrap">
          <button className="small" onClick={onOpenFull}>
            <Icon name="maximize" size={13} /> 沉浸阅读页
          </button>
          <button className="small" onClick={copyMd}>
            <Icon name="copy" size={13} /> 复制 MD
          </button>
          <button
            className="small primary"
            onClick={async () => {
              try {
                const res = await api.exportDocument(docId, 'html')
                if (res.content) downloadHtml(doc.title, res.content)
                toast('已导出图文 HTML（图片已内嵌，可离线打开）', 'ok')
              } catch (e) {
                toast(errorMessage(e), 'err')
              }
            }}
          >
            <Icon name="download" size={13} /> 导出图文 HTML
          </button>
          <button
            className="small"
            onClick={async () => {
              try {
                await api.exportDocument(docId, 'md')
                downloadMarkdown(doc.title, doc.markdown || '')
                toast('已导出 Markdown', 'ok')
              } catch (e) {
                toast(errorMessage(e), 'err')
              }
            }}
          >
            <Icon name="download" size={13} /> 导出 MD
          </button>
          <button className="small danger" onClick={() => setConfirmDel(true)}>
            <Icon name="trash" size={13} />
          </button>
        </div>
      </div>
      <Markdown
        content={doc.markdown || ''}
        onTimestamp={(label) => {
          const parts = label.split(':').map(Number)
          const ms = (parts.length === 3
            ? parts[0] * 3600 + parts[1] * 60 + parts[2]
            : parts[0] * 60 + parts[1]) * 1000
          onSeek(ms)
        }}
      />
      {confirmDel && (
        <Confirm
          title="删除文稿"
          message={`确定删除文稿《${doc.title}》吗？`}
          danger
          busy={deleting}
          confirmText="确认删除"
          onCancel={() => setConfirmDel(false)}
          onConfirm={async () => {
            setDeleting(true)
            try {
              await api.deleteDocument(doc.id)
              toast('文稿已删除', 'ok')
              setConfirmDel(false)
              onDeleted()
            } catch (e) {
              toast(errorMessage(e), 'err')
            } finally {
              setDeleting(false)
            }
          }}
        />
      )}
    </div>
  )
}

function EvidenceTab({ docIdsKey, onJumpSegment }: {
  docIdsKey: string
  onJumpSegment: (segmentId: string) => void
}) {
  const [rows, setRows] = useState<(EvidenceItem & { doc_title: string })[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const ids = docIdsKey ? docIdsKey.split(',').filter(Boolean) : []
    if (ids.length === 0) {
      setRows([])
      return
    }
    let alive = true
    setLoading(true)
    setError('')
    Promise.all(ids.map((did) => api.getDocument(did)))
      .then((all) => {
        if (!alive) return
        setRows(all.flatMap((d) => d.evidence.map((e) => ({ ...e, doc_title: d.title }))))
      })
      .catch((e) => { if (alive) setError(errorMessage(e)) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [docIdsKey])

  if (loading) return <Spinner label="加载证据…" />
  if (error) return <ErrorBox message={error} />
  if (rows.length === 0) {
    return <p className="dim">暂无证据记录。生成文稿后会显示来源段落与 AI 推断标记。</p>
  }
  return (
    <div className="stack">
      {rows.map((e) => (
        <div
          key={e.id}
          className={'evidence-item' + (e.segment_id ? ' clickable' : '')}
          onClick={() => { if (e.segment_id) onJumpSegment(e.segment_id) }}
          title={e.segment_id ? '点击跳转到原文段落并定位时间戳' : undefined}
        >
          <div className="row wrap spread">
            <span className="badge">{e.doc_title}</span>
            <span className={'badge ' + (e.evidence_type === 'ai_inference' ? 'warn' : 'ok')}>
              {e.evidence_type === 'ai_inference' ? 'AI 推断' : '来源引用'}
            </span>
          </div>
          {e.quote && <div className="quote">{e.quote}</div>}
          <div className="mono muted" style={{ marginTop: 4 }}>
            {e.segment_id ? `定位段落：${e.segment_id}（点击跳转）` : '（章节级）'}
          </div>
        </div>
      ))}
    </div>
  )
}

function SubtitleModal({ sourceId, onClose, onDone }: {
  sourceId: string; onClose: () => void; onDone: () => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submit = async () => {
    if (!file) return
    setBusy(true); setError('')
    try {
      await api.importSubtitle(sourceId, file)
      onDone()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title="导入字幕 / 转写稿" onClose={onClose} width={480}>
      <p className="dim" style={{ marginTop: 0, fontSize: 13 }}>
        支持 SRT、WebVTT、B站 JSON 字幕，或纯文本（无时间轴）。导入后立即生成完整转写稿，可随时蒸馏。
      </p>
      <input type="file" accept=".srt,.vtt,.json,.txt" onChange={(e) => setFile(e.target.files?.[0] || null)} />
      {error && <div style={{ marginTop: 12 }}><ErrorBox message={error} /></div>}
      <div className="row" style={{ justifyContent: 'flex-end', marginTop: 16 }}>
        <button onClick={onClose}>取消</button>
        <button className="primary" onClick={submit} disabled={!file || busy}>
          {busy && <span className="spinner" />} 导入
        </button>
      </div>
    </Modal>
  )
}
