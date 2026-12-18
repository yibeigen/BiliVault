import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type BiliAccount, type Health, type ParseResult, type Stats } from '../lib/api'
import { useAppState } from '../lib/appState'
import { useToast } from '../lib/toast'
import { DOC_LABEL, STATUS_LABEL, errorMessage, fmtDate, platformLabel, statusClass } from '../lib/utils'
import { BilibiliLibraryDistill } from '../components/BilibiliLibraryDistill'
import { BilibiliQrModal } from '../components/BilibiliQrModal'
import { CreatorDistill } from '../components/CreatorDistill'
import { CustomModelModal } from '../components/CustomModelModal'
import { SourceThumb } from '../components/SourceCard'
import { Checkbox, EmptyState, ErrorBox, Icon, type IconName, Spinner } from '../components/ui'

const JOB_TYPE_LABEL: Record<string, string> = {
  parse: '解析内容',
  fetch_transcript: '获取转写',
  distill_single: '单条蒸馏',
  distill_multi_source: '综合蒸馏',
  creator_batch: '批量蒸馏',
  creator_collect: '博主入库建目录',
  creator_crawl_all: '博主全量蒸馏',
}

export function Dashboard() {
  const { refreshCounts } = useAppState()
  const { toast } = useToast()
  const [stats, setStats] = useState<Stats | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [biliAcct, setBiliAcct] = useState<BiliAccount | null>(null)
  const [qrOpen, setQrOpen] = useState(false)
  const [modelModalOpen, setModelModalOpen] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const [mode, setMode] = useState<'creator' | 'bili-lib' | 'links'>('creator')
  const [text, setText] = useState('')
  const [autoDistill, setAutoDistill] = useState(true)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<ParseResult | null>(null)
  const [batchStarted, setBatchStarted] = useState<{ jobId: string; count: number } | null>(null)
  const [formError, setFormError] = useState('')

  const load = useCallback(async () => {
    try {
      const [st, h] = await Promise.all([api.stats(), api.health()])
      setStats(st)
      setHealth(h)
      setError('')
      if (h.bilibili_logged_in) {
        api.biliMe().then(setBiliAcct).catch(() => {})
      } else {
        setBiliAcct(null)
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (!stats || stats.active_jobs === 0) return
    const id = window.setInterval(load, 3000)
    return () => window.clearInterval(id)
  }, [stats?.active_jobs, load])

  const submitLinks = async () => {
    if (!text.trim()) return
    setBusy(true); setFormError(''); setResult(null); setBatchStarted(null)
    try {
      if (autoDistill) {
        // 提取 URL 与裸 BV 号，一键走后台解析 + 蒸馏管线
        const raw = text.trim()
        const urlMatches = raw.match(/https?:\/\/[^\s<>"'）)。，；、\]】]+/g) || []
        const bvMatches = raw.match(/(?<![A-Za-z0-9/])(BV[0-9A-Za-z]{10})(?![A-Za-z0-9])/g) || []
        const urls: string[] = []
        for (const u of urlMatches) {
          const clean = u.replace(/[.,;:!?、。，；：！？）】]+$/, '')
          if (clean && !urls.includes(clean)) urls.push(clean)
        }
        for (const bv of bvMatches) {
          if (!urls.some((u) => u.includes(bv))) {
            urls.push(`https://www.bilibili.com/video/${bv}`)
          }
        }
        if (urls.length === 0) throw new Error('没有识别到有效链接或 BV 号')
        const r = await api.creatorBatchDistill({
          urls,
          outputs: ['summary', 'deep_dive', 'transcript'],
          synthesize: false,
        })
        setBatchStarted({ jobId: r.job_id, count: r.videos })
        setText('')
        toast(`已提交 ${r.videos} 条内容自动解析并蒸馏`, 'ok')
      } else {
        setResult(await api.parseUrls(text))
        setText('')
      }
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      setFormError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  if (loading) return <Spinner label="加载工作台…" />

  const asrLabel = health?.asr === 'faster_whisper'
    ? '本地 Whisper'
    : health?.asr === 'openai_compatible'
      ? '云端语音转写'
      : '仅读平台字幕'
  const llmLabel = health?.llm === 'deterministic'
    ? '本地摘录（点此添加 AI 模型）'
    : (health?.llm_model || 'AI 大模型精修')
  const biliOnline = Boolean(health?.bilibili_logged_in)

  return (
    <div className="fade-in">
      <div className="page-head">
        <div>
          <h1 className="page-title">首页</h1>
          <p className="page-sub">从 B站博主、稍后再看/收藏夹、视频链接或本地文件快速导入，自动生成带截图的图文笔记。</p>
        </div>
        <div className="row wrap">
          <Link to="/library" className="btn"><Icon name="library" /> 打开我的笔记</Link>
          <Link to="/inbox" className="btn primary"><Icon name="plus" /> 管理素材库</Link>
        </div>
      </div>

      {error && <ErrorBox message={error} onRetry={load} />}

      {health && (
        <div className="card engine-strip">
          <div className="engine-pills">
            <button
              type="button"
              className="engine-pill bili-pill"
              onClick={() => setQrOpen(true)}
              title={biliOnline ? '点击切换或刷新 B站登录态' : '点击扫码登录 B站，支持读取 AI 字幕与收藏夹'}
            >
              <i className={'status-dot ' + (biliOnline ? 'bili' : 'muted')} />
              B站：
              <strong>
                {biliAcct?.logged_in && biliAcct.uname
                  ? biliAcct.uname
                  : biliOnline
                    ? '已登录'
                    : '未登录（点此扫码）'}
              </strong>
            </button>
            <span className="engine-pill">语音转写：<strong>{asrLabel}</strong></span>
            {health.llm === 'deterministic' ? (
              <button
                type="button"
                className="engine-pill"
                style={{ cursor: 'pointer' }}
                onClick={() => setModelModalOpen(true)}
                title="API 仅用于总结文章，点击添加自定义模型"
              >
                <Icon name="sparkles" size={13} />
                总结引擎：<strong>{llmLabel}</strong>
              </button>
            ) : (
              <Link to="/settings#sec-llm" className="engine-pill" title="点击切换或管理 AI 总结模型">
                <i className="status-dot ok" />
                总结模型：<strong>{llmLabel}</strong>
              </Link>
            )}
            <span className="engine-pill">
              <i className={'status-dot ' + (health.ffmpeg ? 'ok' : 'err')} />
              截帧引擎：<strong>{health.ffmpeg ? 'FFmpeg 就绪' : '未就绪'}</strong>
            </span>
          </div>
          <Link to="/settings" className="btn small">
            <Icon name="settings" size={14} /> 引擎与账号设置
          </Link>
        </div>
      )}

      {stats && (
        <>
          <div className="stat-grid">
            <StatCard to="/inbox" icon="inbox" label="素材总数" value={stats.total_sources} />
            <StatCard to="/library" icon="library" label="已生成笔记" value={stats.total_documents} />
            <StatCard to="/library" icon="file" label="可定位段落" value={stats.total_segments} />
            <StatCard to="/jobs" icon="tasks" label="进行中任务" value={stats.active_jobs}
                      tone={stats.active_jobs > 0 ? 'accent' : undefined} />
            <StatCard to="/jobs" icon="refresh" label="失败任务" value={stats.failed_jobs}
                      tone={stats.failed_jobs > 0 ? 'err' : undefined} />
            <StatCard to="/topics" icon="layers" label="素材分组" value={stats.collections} />
          </div>

          <section className="card workspace-hub">
            <div className="workspace-hub-head">
              <div className="segmented" role="tablist" aria-label="采集与蒸馏方式">
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === 'creator'}
                  className={'segmented-btn' + (mode === 'creator' ? ' active' : '')}
                  onClick={() => setMode('creator')}
                >
                  <Icon name="user" size={14} /> 按博主批量蒸馏
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === 'bili-lib'}
                  className={'segmented-btn' + (mode === 'bili-lib' ? ' active' : '')}
                  onClick={() => setMode('bili-lib')}
                >
                  <Icon name="bookmark" size={14} /> 稍后再看 / 收藏夹
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === 'links'}
                  className={'segmented-btn' + (mode === 'links' ? ' active' : '')}
                  onClick={() => setMode('links')}
                >
                  <Icon name="link" size={14} /> 链接 / BV号快采
                </button>
              </div>
              <span className="dim" style={{ fontSize: 12.5 }}>
                {mode === 'creator'
                  ? '输入 UP 主主页或 UID，一键勾选批量蒸馏'
                  : mode === 'bili-lib'
                    ? '同步你的 B站稍后再看与收藏夹，勾选即出图文笔记'
                    : '粘贴 B站链接、裸 BV 号或网页文章，支持一键自动蒸馏'}
              </span>
            </div>

            <div className="workspace-hub-body">
              {mode === 'creator' ? (
                <CreatorDistill embedded onStarted={load} />
              ) : mode === 'bili-lib' ? (
                <BilibiliLibraryDistill
                  loggedIn={biliOnline}
                  onStarted={load}
                  onLoggedIn={load}
                />
              ) : (
                <div>
                  <textarea
                    placeholder="粘贴 B站视频链接、裸 BV 号（如 BV1iVKY6NEFh）或网页文章链接，支持一行一个或混在文字里。"
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                  />
                  <div className="row wrap spread" style={{ marginTop: 12 }}>
                    <Checkbox
                      checked={autoDistill}
                      onChange={setAutoDistill}
                      label="采集后自动解析并生成图文文稿（摘要 + 深度解析 + 转写稿）"
                    />
                    <button className="primary" disabled={busy || !text.trim()} onClick={submitLinks}>
                      {busy ? <span className="spinner" /> : <Icon name="sparkles" size={15} />}
                      {autoDistill ? ' 一键采集并生成笔记' : ' 仅加入素材库'}
                    </button>
                  </div>
                  {formError && <div style={{ marginTop: 12 }}><ErrorBox title="采集失败" message={formError} /></div>}
                  {batchStarted && (
                    <div className="card" style={{ marginTop: 12, borderColor: 'var(--ok)', background: 'var(--ok-soft)' }}>
                      <div className="row wrap spread">
                        <span style={{ color: 'var(--ok)', fontWeight: 550 }}>
                          已将 {batchStarted.count} 条链接送入后台自动解析与蒸馏。
                        </span>
                        <Link to="/jobs" className="btn small primary">查看任务进度 →</Link>
                      </div>
                    </div>
                  )}
                  {result && (
                    <div className="card" style={{ marginTop: 12, background: 'var(--bg-soft)' }}>
                      <div className="row wrap">
                        <span className="badge ok">新增 {result.created.length}</span>
                        <span className="badge">重复 {result.duplicates.length}</span>
                        {result.failed.length > 0 && <span className="badge err">失败 {result.failed.length}</span>}
                      </div>
                      {result.created.map((c) => (
                        <div key={c.id} className="row spread" style={{ marginTop: 8 }}>
                          <Link to={`/source/${c.id}`} className="grow">{c.title}</Link>
                          <span className={'badge ' + statusClass(c.status)}>{STATUS_LABEL[c.status] || c.status}</span>
                        </div>
                      ))}
                      {result.failed.map((f) => (
                        <div key={f.url} className="job-err">{f.url}<br />{f.error}</div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>

          <div className="dash-cols">
            <div>
              <div className="section-head">
                <h3 className="section-title">最近采集</h3>
                <Link to="/inbox" className="section-link">查看全部 →</Link>
              </div>
              {stats.recent_sources.length === 0
                ? <EmptyState icon="inbox" title="还没有内容" hint="从上方输入博主主页、同步稍后再看或粘贴第一个链接开始。" />
                : (
                  <div className="stack">
                    {stats.recent_sources.map((s) => (
                      <Link key={s.id} to={`/source/${s.id}`} className="source-row">
                        <SourceThumb source={s} small />
                        <div className="grow" style={{ minWidth: 0 }}>
                          <div className="source-title" style={{ minHeight: 'auto', fontSize: 13.5 }}>{s.title}</div>
                          <div className="source-meta" style={{ marginTop: 2 }}>
                            <span className={s.platform === 'bilibili' ? 'badge bili' : ''}>
                              {platformLabel(s.platform)}
                            </span>
                            <span className="meta-dot">{fmtDate(s.collected_at)}</span>
                            <span className="meta-dot tabular">{s.segment_count} 段</span>
                          </div>
                        </div>
                        <span className={'badge ' + statusClass(s.status)}>{STATUS_LABEL[s.status] || s.status}</span>
                      </Link>
                    ))}
                  </div>
                )}
            </div>

            <div>
              <div className="section-head">
                <h3 className="section-title">进行中任务</h3>
                <Link to="/jobs" className="section-link">任务进度 →</Link>
              </div>
              {stats.active_job_list.length === 0
                ? <EmptyState icon="tasks" title="暂无进行中任务" hint="提交解析或蒸馏后，这里会实时追踪阶段进度。" />
                : (
                  <div className="stack">
                    {stats.active_job_list.map((j) => (
                      <Link key={j.id} to="/jobs" className="card" style={{ display: 'block' }}>
                        <div className="row spread">
                          <strong style={{ fontSize: 13.5 }}>
                            {JOB_TYPE_LABEL[j.job_type] || j.job_type}
                            {j.topic ? ` · ${j.topic}` : ''}
                          </strong>
                          <span className={'badge ' + statusClass(j.status)}>{STATUS_LABEL[j.status] || j.status}</span>
                        </div>
                        <div className="job-stage">{j.progress_note || j.stage || '等待调度'}</div>
                        <div className="indeterminate"><i /></div>
                      </Link>
                    ))}
                  </div>
                )}

              <div className="section-head" style={{ marginTop: 18 }}>
                <h3 className="section-title">最近生成的笔记</h3>
                <Link to="/library" className="section-link">我的笔记 →</Link>
              </div>
              {stats.recent_documents.length === 0
                ? <EmptyState icon="library" title="还没有知识文稿" />
                : (
                  <div className="stack">
                    {stats.recent_documents.map((d) => (
                      <Link key={d.id} to={`/document/${d.id}`} className="source-row">
                        <div className="grow" style={{ minWidth: 0 }}>
                          <div style={{ fontWeight: 550, fontSize: 13.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {d.title}
                          </div>
                          <div className="source-meta" style={{ marginTop: 2 }}>
                            <span>{DOC_LABEL[d.document_type] || d.document_type}</span>
                            <span className="meta-dot">{fmtDate(d.created_at)}</span>
                          </div>
                        </div>
                        <Icon name="arrow-right" size={14} />
                      </Link>
                    ))}
                  </div>
                )}

              {(stats.recent_collections?.length ?? 0) > 0 && (
                <>
                  <div className="section-head" style={{ marginTop: 18 }}>
                    <h3 className="section-title">素材分组</h3>
                    <Link to="/topics" className="section-link">合并总结 →</Link>
                  </div>
                  <div className="stack">
                    {stats.recent_collections!.map((c) => (
                      <Link key={c.id} to="/topics" className="source-row">
                        <div className="grow">{c.name}</div>
                        <span className="badge tabular">{c.count} 来源</span>
                      </Link>
                    ))}
                  </div>
                </>
              )}
            </div>
          </div>
        </>
      )}

      {qrOpen && (
        <BilibiliQrModal
          onClose={() => setQrOpen(false)}
          onSuccess={async () => {
            setQrOpen(false)
            toast('B站扫码登录成功', 'ok')
            await load()
          }}
        />
      )}

      {modelModalOpen && (
        <CustomModelModal
          onClose={() => setModelModalOpen(false)}
          onSaved={async () => {
            setModelModalOpen(false)
            await load()
          }}
        />
      )}
    </div>
  )
}

function StatCard({ to, icon, label, value, tone }: {
  to: string; icon: IconName; label: string; value: number; tone?: string
}) {
  return (
    <Link to={to} className="card stat-card">
      <div className="stat-head">
        <span>{label}</span>
        <span className="stat-icon">
          <Icon name={icon} size={14} />
        </span>
      </div>
      <div className="stat-value" style={tone === 'err' ? { color: 'var(--err)' }
        : tone === 'accent' ? { color: 'var(--accent)' } : {}}>{value}</div>
    </Link>
  )
}
