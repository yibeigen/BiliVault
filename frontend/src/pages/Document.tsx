import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, type DocDetail } from '../lib/api'
import { useToast } from '../lib/toast'
import { DOC_LABEL, downloadHtml, downloadMarkdown, errorMessage, fmtDate } from '../lib/utils'
import { CustomModelModal } from '../components/CustomModelModal'
import { Markdown, extractToc } from '../components/Markdown'
import { Confirm, ErrorBox, Icon, Spinner } from '../components/ui'

export function DocumentPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const { toast } = useToast()
  const [doc, setDoc] = useState<DocDetail | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmDel, setConfirmDel] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [showMeta, setShowMeta] = useState(false)
  const [wideMode, setWideMode] = useState(false)
  const [activeHeading, setActiveHeading] = useState('')
  const [modelModalOpen, setModelModalOpen] = useState(false)

  useEffect(() => {
    if (!id) return
    let alive = true
    setDoc(null)
    setError('')
    api.getDocument(id)
      .then((d) => { if (alive) setDoc(d) })
      .catch((e) => { if (alive) setError(errorMessage(e)) })
    return () => { alive = false }
  }, [id])

  const toc = useMemo(() => extractToc(doc?.markdown || ''), [doc?.markdown])

  useEffect(() => {
    if (toc.length === 0) return
    setActiveHeading(toc[0].id)
    const onScroll = () => {
      let current = toc[0].id
      for (const item of toc) {
        const el = document.getElementById(item.id)
        if (el && el.getBoundingClientRect().top <= 120) {
          current = item.id
        }
      }
      setActiveHeading(current)
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [toc])

  if (error) return <ErrorBox message={error} />
  if (!doc) return <Spinner label="加载文稿…" />

  const structured = doc.structured_json || {}
  const evidence = doc.evidence || []
  const inferred = evidence.filter((e) => e.evidence_type === 'ai_inference')
  const mdText = doc.markdown || ''
  const charCount = mdText.replace(/\s+/g, '').length
  const readMins = Math.max(1, Math.round(charCount / 420))
  const imgCount = (mdText.match(/!\[[^\]]*\]\([^)]+\)/g) || []).length

  const handleTimestamp = (label: string) => {
    if (doc.source?.original_url && doc.source.source_type === 'video') {
      const parts = label.split(':').map(Number)
      const sec = parts.length === 3
        ? parts[0] * 3600 + parts[1] * 60 + parts[2]
        : parts[0] * 60 + parts[1]
      const joiner = doc.source.original_url.includes('?') ? '&' : '?'
      window.open(`${doc.source.original_url}${joiner}t=${sec}`, '_blank', 'noreferrer')
    } else if (doc.source_id) {
      nav(`/source/${doc.source_id}`)
    } else {
      toast(`时间点 ${label}`, 'info')
    }
  }

  const copyMarkdown = async () => {
    try {
      await navigator.clipboard.writeText(mdText)
      toast('已复制 Markdown 全文到剪贴板', 'ok')
    } catch {
      toast('复制失败，请使用导出功能', 'err')
    }
  }

  const jumpHeading = (hid: string) => {
    setActiveHeading(hid)
    document.getElementById(hid)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const isLocalRuleDoc =
    doc.document_type !== 'transcript'
    && (!structured.provider || structured.provider === 'local_python' || structured.provider === 'deterministic')

  const hasToc = toc.length >= 2
  const shellCls = 'doc-reader-shell'
    + (showMeta ? ' with-evidence' : '')
    + (!hasToc ? ' no-toc' : '')

  return (
    <div className="fade-in">
      <div className="page-head">
        <div>
          <div className="row wrap" style={{ marginBottom: 6 }}>
            <span className="badge busy">{DOC_LABEL[doc.document_type] || doc.document_type}</span>
            <span className="badge tabular">v{doc.version}</span>
            <span className="badge tabular">{charCount} 字 · 约 {readMins} 分钟</span>
            {imgCount > 0 && <span className="badge ok tabular">{imgCount} 张配图</span>}
            <span className="muted" style={{ fontSize: 12 }}>{fmtDate(doc.created_at)}</span>
            <span className="badge">{structured.model || 'local-nlp'}</span>
          </div>
          <h1 className="page-title">{doc.title}</h1>
          {doc.source && (
            <div className="row wrap" style={{ marginTop: 6 }}>
              <span className="dim" style={{ fontSize: 13 }}>
                来源：
                {doc.source.original_url ? (
                  <a href={doc.source.original_url} target="_blank" rel="noreferrer" style={{ textDecoration: 'underline' }}>
                    {doc.source.title}
                  </a>
                ) : doc.source.title}
              </span>
              <button className="ghost small" onClick={() => nav(`/source/${doc.source_id}`)}>返回来源详情</button>
            </div>
          )}
        </div>
        <div className="row wrap">
          {evidence.length > 0 && (
            <button onClick={() => setShowMeta((v) => !v)}>
              {showMeta ? '收起证据' : `来源证据 (${evidence.length})`}
            </button>
          )}
          <button onClick={() => setWideMode((v) => !v)} title="切换标准 / 宽屏排版">
            <Icon name="columns" size={14} /> {wideMode ? '标准宽' : '宽屏'}
          </button>
          <button onClick={copyMarkdown}>
            <Icon name="copy" size={14} /> 复制 MD
          </button>
          <button onClick={() => window.print()} title="打印或另存为 PDF">
            <Icon name="printer" size={14} /> 打印 / PDF
          </button>
          <button
            className="primary"
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              try {
                const res = await api.exportDocument(doc.id, 'html')
                if (res.content) downloadHtml(doc.title, res.content)
                toast('已导出图文 HTML（图片已内嵌，可离线直接打开）', 'ok')
              } catch (e) {
                toast(errorMessage(e), 'err')
              } finally {
                setBusy(false)
              }
            }}
          >
            <Icon name="download" size={14} /> 导出图文 HTML
          </button>
          <button
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              try {
                await api.exportDocument(doc.id, 'md')
                downloadMarkdown(doc.title, mdText)
                toast('已导出 Markdown', 'ok')
              } catch (e) {
                toast(errorMessage(e), 'err')
              } finally {
                setBusy(false)
              }
            }}
          >
            <Icon name="download" size={14} /> 导出 MD
          </button>
          <button className="danger" onClick={() => setConfirmDel(true)} title="删除文稿">
            <Icon name="trash" size={14} />
          </button>
        </div>
      </div>

      {isLocalRuleDoc && (
        <div
          className="card"
          style={{
            marginBottom: 16,
            padding: '11px 16px',
            borderColor: 'color-mix(in srgb, var(--warn) 42%, transparent)',
            background: 'var(--warn-soft)',
          }}
        >
          <div className="row wrap spread">
            <span style={{ fontSize: 13 }}>
              <strong>本地规则摘录版（未接 AI）：</strong>仅从转写稿中抽取原句，不会纠正语音错字或重写润色。配置任意大模型 / 中转站 API（仅用于文本总结）后，在来源详情页重新蒸馏即可升级为高质量 AI 精修版。
            </span>
            <button type="button" className="small primary" onClick={() => setModelModalOpen(true)}>
              <Icon name="sparkles" size={13} /> 添加自定义模型
            </button>
          </div>
        </div>
      )}

      <div className={shellCls}>
        {showMeta && (
          <div className="detail-meta">
            <div className="card">
              <h3 className="section-title">证据面板</h3>
              <div className="muted" style={{ fontSize: 12, marginBottom: 8 }}>
                共 {evidence.length} 条{inferred.length ? `，其中 AI 推断 ${inferred.length} 条` : ''}
              </div>
              <div className="stack" style={{ maxHeight: 420, overflow: 'auto' }}>
                {evidence.map((e) => (
                  <div
                    key={e.id}
                    className={'evidence-item' + (e.source_id ? ' clickable' : '')}
                    onClick={() => { if (e.source_id) nav(`/source/${e.source_id}`) }}
                    title={e.source_id ? '点击查看原内容' : undefined}
                  >
                    <div className="row spread">
                      <span className={'badge ' + (e.evidence_type === 'ai_inference' ? 'warn' : 'ok')}>
                        {e.evidence_type === 'ai_inference' ? 'AI 推断' : '引用'}
                      </span>
                    </div>
                    {e.quote && <div className="quote">{e.quote}</div>}
                  </div>
                ))}
                {evidence.length === 0 && <p className="dim">本文稿没有逐段证据记录。</p>}
              </div>
            </div>
            {(structured.common_conclusions?.length ?? 0) > 0 && (
              <div className="card">
                <h3 className="section-title">共同结论</h3>
                <ul style={{ paddingLeft: 18, fontSize: 13 }}>
                  {structured.common_conclusions!.map((c, i) => (
                    <li key={`${c.statement}-${i}`}>{c.statement}</li>
                  ))}
                </ul>
              </div>
            )}
            {(structured.conflicts?.length ?? 0) > 0 && (
              <div className="card">
                <h3 className="section-title">观点差异</h3>
                {structured.conflicts!.map((c, i) => (
                  <div key={`${c.topic}-${i}`} style={{ fontSize: 13, marginBottom: 10 }}>
                    <strong>{c.topic}</strong>
                    {c.note && <div className="dim">{c.note}</div>}
                  </div>
                ))}
              </div>
            )}
            {(structured.open_questions?.length ?? 0) > 0 && (
              <div className="card">
                <h3 className="section-title">待核实</h3>
                <ul style={{ paddingLeft: 18, fontSize: 13 }}>
                  {structured.open_questions!.map((x, i) => <li key={`${x}-${i}`}>{x}</li>)}
                </ul>
              </div>
            )}
          </div>
        )}

        <article className={'card doc-paper' + (wideMode ? ' wide' : '')}>
          <Markdown content={mdText} onTimestamp={handleTimestamp} />
        </article>

        {hasToc && (
          <aside className="card doc-toc">
            <div className="section-title" style={{ fontSize: 12, color: 'var(--text-mute)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              目录大纲
            </div>
            <div className="doc-toc-list">
              {toc.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={'doc-toc-link' + (item.level === 3 ? ' l3' : '') + (activeHeading === item.id ? ' active' : '')}
                  onClick={() => jumpHeading(item.id)}
                >
                  {item.text}
                </button>
              ))}
            </div>
          </aside>
        )}
      </div>

      {modelModalOpen && (
        <CustomModelModal
          onClose={() => setModelModalOpen(false)}
          onSaved={() => { setModelModalOpen(false) }}
        />
      )}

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
              nav('/library')
            } catch (e) {
              toast(errorMessage(e), 'err')
              setDeleting(false)
            }
          }}
        />
      )}
    </div>
  )
}
