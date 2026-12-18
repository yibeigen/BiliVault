import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, type Collection, type Job, type Source } from '../lib/api'
import { useAppState } from '../lib/appState'
import { useToast } from '../lib/toast'
import { STATUS_LABEL, errorMessage, fmtDate, platformLabel, statusClass } from '../lib/utils'
import { Confirm, ErrorBox, Icon, Spinner } from '../components/ui'

export function Topics() {
  const { refreshCounts } = useAppState()
  const { toast } = useToast()
  const nav = useNavigate()
  const [searchParams] = useSearchParams()
  const appliedUrlFolderRef = useRef(false)

  const [sources, setSources] = useState<Source[]>([])
  const [collections, setCollections] = useState<Collection[]>([])
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [srcQuery, setSrcQuery] = useState('')
  const [topic, setTopic] = useState('')
  const [audience, setAudience] = useState('')
  const [questions, setQuestions] = useState('')
  const [showMoreOpts, setShowMoreOpts] = useState(false)
  const [busy, setBusy] = useState(false)
  const [parsingUnparsed, setParsingUnparsed] = useState(false)
  const [jobId, setJobId] = useState('')
  const [job, setJob] = useState<Job | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [delCol, setDelCol] = useState<Collection | null>(null)
  const pollTimerRef = useRef<number | null>(null)

  const load = useCallback(async () => {
    try {
      const [s, c] = await Promise.all([api.listSources(), api.listCollections()])
      setSources(s.items)
      setCollections(c.items)
      const qFolder = searchParams.get('folder')
      if (qFolder && !appliedUrlFolderRef.current) {
        const target = c.items.find((x) => x.id === qFolder)
        if (target) {
          appliedUrlFolderRef.current = true
          setPicked(new Set(target.source_ids))
          setTopic(target.display_name || target.name)
        }
      }
      setError('')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (!jobId) return
    let stop = false
    const tick = async () => {
      try {
        const j = await api.getJob(jobId)
        if (stop) return
        setJob(j)
        if (j.status === 'completed' || j.status === 'failed' || j.status === 'cancelled') {
          setBusy(false)
          await refreshCounts()
          if (j.status === 'completed') {
            const docs = await api.listDocuments({ type: 'synthesis' })
            const mine = docs.items.find((d) => d.job_id === jobId)
            if (mine && !stop) {
              pollTimerRef.current = window.setTimeout(() => {
                if (!stop) nav(`/document/${mine.id}`)
              }, 700)
            }
          }
          return
        }
        if (!stop) {
          pollTimerRef.current = window.setTimeout(tick, 1200)
        }
      } catch (e) {
        if (stop) return
        setBusy(false)
        setError(errorMessage(e, '查询任务进度失败'))
      }
    }
    tick()
    return () => {
      stop = true
      if (pollTimerRef.current !== null) {
        window.clearTimeout(pollTimerRef.current)
        pollTimerRef.current = null
      }
    }
  }, [jobId, nav, refreshCounts])

  const filteredSources = useMemo(() => {
    const q = srcQuery.trim().toLowerCase()
    if (!q) return sources
    return sources.filter((s) =>
      s.title.toLowerCase().includes(q) || (s.author || '').toLowerCase().includes(q),
    )
  }, [sources, srcQuery])

  const eligible = sources.filter((s) => s.segment_count > 0)
  const selectedSources = sources.filter((s) => picked.has(s.id))
  const unParsedSelected = selectedSources.filter((s) => s.segment_count === 0)

  const parseUnparsed = async () => {
    if (unParsedSelected.length === 0) return
    setParsingUnparsed(true)
    setError('')
    let ok = 0
    const errs: string[] = []
    for (const s of unParsedSelected) {
      try {
        await api.parseSource(s.id)
        ok += 1
      } catch (e) {
        errs.push(`${s.title}：${errorMessage(e)}`)
      }
    }
    setParsingUnparsed(false)
    await load()
    if (errs.length) setError(errs.join('\n'))
    toast(`已解析 ${ok}/${unParsedSelected.length} 条素材`, errs.length ? 'err' : 'ok')
  }

  const submit = async () => {
    setError('')
    if (picked.size < 2) { setError('请至少勾选 2 个相关视频或文章'); return }
    if (!topic.trim()) { setError('请填写合并后的总结标题'); return }
    if (unParsedSelected.length) {
      setError(`有 ${unParsedSelected.length} 个素材还没有文字稿，请先点击「先解析未就绪素材」或取消勾选。`)
      return
    }
    setBusy(true)
    try {
      const r = await api.synthesize({
        source_ids: Array.from(picked),
        topic: topic.trim(),
        audience: audience.trim() || undefined,
        questions: questions.trim() || undefined,
      })
      setJobId(r.job_id)
      await refreshCounts()
    } catch (e) {
      setError(errorMessage(e))
      setBusy(false)
    }
  }

  const applyCollection = (cid: string) => {
    const c = collections.find((x) => x.id === cid)
    if (c) {
      setPicked(new Set(c.source_ids))
      setTopic(c.display_name || c.name)
    }
  }

  const deleteCollection = async () => {
    if (!delCol) return
    try {
      await api.deleteCollection(delCol.id)
      setDelCol(null)
      toast('已删除素材分组', 'ok')
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      toast(errorMessage(e), 'err')
    }
  }

  if (loading) return <Spinner label="加载素材…" />

  return (
    <div className="fade-in">
      <div className="page-head">
        <div>
          <h1 className="page-title">合并总结</h1>
          <p className="page-sub">
            把多个讲同一主题的视频或文章勾在一起，自动去重合并、对比不同观点，写成 1 篇深度综述。
          </p>
        </div>
      </div>

      {error && <ErrorBox message={error} />}

      <div className="detail">
        <div className="detail-meta">
          <div className="card">
            <h3 className="section-title">1. 勾选要合并的素材（至少 2 个）</h3>
            <div className="row spread" style={{ marginBottom: 8 }}>
              <span className="dim tabular" style={{ fontSize: 12 }}>已勾选 <strong>{picked.size}</strong> 个</span>
              <div className="row">
                <button className="small" onClick={() => setPicked(new Set(eligible.map((s) => s.id)))}>全选已解析</button>
                <button className="small" onClick={() => setPicked(new Set())}>清空</button>
              </div>
            </div>
            <div className="search-box" style={{ maxWidth: 'none', marginBottom: 8 }}>
              <Icon name="search" size={14} />
              <input
                value={srcQuery}
                onChange={(e) => setSrcQuery(e.target.value)}
                placeholder="搜索素材标题 / UP主…"
              />
            </div>
            {collections.length > 0 && (
              <select value="" onChange={(e) => { if (e.target.value) applyCollection(e.target.value) }}>
                <option value="" disabled>从博主文件夹 / 已保存分组一键载入…</option>
                {collections.map((c) => (
                  <option key={c.id} value={c.id}>{c.display_name || c.name}（{c.source_ids.length}）</option>
                ))}
              </select>
            )}
            <div className="stack" style={{ marginTop: 12, maxHeight: 460, overflow: 'auto', gap: 6 }}>
              {filteredSources.map((s) => (
                <label
                  key={s.id}
                  className={'pick-row' + (picked.has(s.id) ? ' selected' : '')}
                  style={{ opacity: s.segment_count === 0 ? 0.68 : 1 }}
                >
                  <input
                    type="checkbox"
                    style={{ width: 'auto', flexShrink: 0, marginTop: 2 }}
                    checked={picked.has(s.id)}
                    onChange={(e) => {
                      const next = new Set(picked)
                      e.target.checked ? next.add(s.id) : next.delete(s.id)
                      setPicked(next)
                    }}
                  />
                  <div className="grow" style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 13, fontWeight: 550, lineHeight: 1.4 }}>{s.title}</div>
                    <div className="source-meta" style={{ marginTop: 3 }}>
                      <span className={s.platform === 'bilibili' ? 'badge bili' : ''}>{platformLabel(s.platform)}</span>
                      <span className="tabular">{s.segment_count} 段</span>
                      <span className={'badge ' + statusClass(s.status)}>
                        {STATUS_LABEL[s.status] || s.status}
                      </span>
                    </div>
                  </div>
                </label>
              ))}
              {filteredSources.length === 0 && <p className="dim">没有匹配的素材。</p>}
            </div>
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <h3 className="section-title">2. 填写总结主题</h3>
            <div className="stack">
              <div>
                <label>合并后的综述标题（必填）</label>
                <input
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="例如：AI Agent 原理与主流工具全景对比"
                />
              </div>

              <div>
                <button
                  type="button"
                  className="cform-adv-toggle"
                  onClick={() => setShowMoreOpts((v) => !v)}
                >
                  <span>自定义写作要求（选填：读者背景 / 重点解答的问题）</span>
                  <Icon name={showMoreOpts ? 'chevron-down' : 'chevron-right'} size={15} />
                </button>
                {showMoreOpts && (
                  <div className="stack fade-in" style={{ marginTop: 10 }}>
                    <div>
                      <label>给谁看（选填）</label>
                      <input
                        value={audience}
                        onChange={(e) => setAudience(e.target.value)}
                        placeholder="例如：零基础新手 / 有 1 年开发经验的工程师"
                      />
                    </div>
                    <div>
                      <label>最想搞清楚的问题（选填）</label>
                      <textarea
                        style={{ minHeight: 74 }}
                        value={questions}
                        onChange={(e) => setQuestions(e.target.value)}
                        placeholder="例如：这几个工具各自适合什么场景？不同 UP 主的推荐为什么不一样？"
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="notice">
                将自动生成 <strong>1 篇合并综述</strong>：提炼共同结论、补充各自独有干货、标出观点差异并给出学习顺序。
              </div>

              {unParsedSelected.length > 0 && (
                <div className="card" style={{ borderColor: 'var(--warn)', background: 'var(--warn-soft)' }}>
                  <div className="row wrap spread">
                    <span style={{ fontSize: 12.5 }}>
                      有 {unParsedSelected.length} 个所选素材还没有文字稿，需先解析。
                    </span>
                    <button className="small" onClick={parseUnparsed} disabled={parsingUnparsed}>
                      {parsingUnparsed && <span className="spinner" />} 先解析未就绪素材
                    </button>
                  </div>
                </div>
              )}

              <button className="primary" onClick={submit} disabled={busy || picked.size < 2 || !topic.trim()}>
                {busy ? <span className="spinner" /> : <Icon name="sparkles" size={15} />}
                {picked.size >= 2 ? ` 合并这 ${picked.size} 个素材生成综述` : ' 合并生成 1 篇综述'}
              </button>
            </div>
          </div>

          {job && (
            <div className="card">
              <div className="row spread">
                <strong>生成进度</strong>
                <span className={'badge ' + statusClass(job.status)}>{STATUS_LABEL[job.status] || job.status}</span>
              </div>
              <div className="job-stage" style={{ marginTop: 8 }}>
                {job.progress_note || job.stage || '准备中'}
              </div>
              {(job.status === 'running' || job.status === 'queued') && (
                <div className="indeterminate" style={{ marginTop: 10 }}><i /></div>
              )}
              {job.error_message && <div className="job-err">{job.error_message}</div>}
              {job.status === 'completed' && (
                <p className="dim" style={{ fontSize: 13 }}>合并综述已生成，正在打开…</p>
              )}
            </div>
          )}

          <div className="card">
            <h3 className="section-title">已保存的素材分组</h3>
            {collections.length > 0 ? (
              <div className="stack" style={{ gap: 6 }}>
                {collections.map((c) => (
                  <div key={c.id} className="pick-row" style={{ alignItems: 'center', justifyContent: 'space-between', cursor: 'default' }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 13.5 }}>{c.display_name || c.name}</div>
                      <div className="muted" style={{ fontSize: 12 }}>
                        {c.source_ids.length} 个素材 · {fmtDate(c.created_at)}
                      </div>
                    </div>
                    <div className="row">
                      <button className="small" onClick={() => applyCollection(c.id)}>载入</button>
                      <button className="icon-danger-btn" onClick={() => setDelCol(c)} title="删除分组">
                        <Icon name="trash" size={14} />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="dim" style={{ margin: '0 0 8px', fontSize: 13 }}>
                暂无分组。把勾选好的一批视频存成分组，以后新增相关视频后可以一键载入重新合并。
              </p>
            )}
            <SaveCollection sourceIds={Array.from(picked)} topic={topic} onSaved={load} />
          </div>
        </div>
      </div>

      {delCol && (
        <Confirm
          title="删除素材分组"
          message={`确定删除分组「${delCol.name}」吗？（不会删除里面的视频素材与已生成笔记）`}
          danger
          confirmText="删除"
          onCancel={() => setDelCol(null)}
          onConfirm={deleteCollection}
        />
      )}
    </div>
  )
}

function SaveCollection({ sourceIds, topic, onSaved }: {
  sourceIds: string[]; topic: string; onSaved: () => void
}) {
  const { toast } = useToast()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const save = async () => {
    if (!topic.trim() || sourceIds.length === 0) {
      setError('请先填写标题并勾选至少 1 个素材')
      return
    }
    setBusy(true); setError('')
    try {
      await api.createCollection(topic.trim(), sourceIds)
      toast('已保存为素材分组', 'ok')
      onSaved()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="row wrap" style={{ marginTop: 12 }}>
      <button className="small" onClick={save} disabled={busy || sourceIds.length === 0}>
        {busy && <span className="spinner" />} 把当前 {sourceIds.length} 个素材存成分组
      </button>
      {error && <span style={{ color: 'var(--err)', fontSize: 12 }}>{error}</span>}
    </div>
  )
}
