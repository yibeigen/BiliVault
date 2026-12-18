import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type CreatorBatchSummary, type Job } from '../lib/api'
import { useAppState } from '../lib/appState'
import { useToast } from '../lib/toast'
import { DOC_SHORT, STATUS_LABEL, elapsedMs, errorMessage, fmtDate, statusClass } from '../lib/utils'
import { Confirm, EmptyState, ErrorBox, Icon, Spinner } from '../components/ui'

const JOB_TYPE_TAG: Record<string, string> = {
  parse: '素材解析',
  fetch_transcript: '语音转写',
  distill_single: '单篇总结',
  distill_multi_source: '合并总结',
  creator_batch: '批量总结',
  creator_collect: '博主入库建目录',
  creator_crawl_all: '博主全量蒸馏',
}

const STAGE_NAME: Record<string, string> = {
  start: '启动',
  discover: '拉取主页与合集目录',
  organize: '建立博主与合集文件夹',
  prepare: '整理文字稿',
  chunk: '分段提炼',
  model: 'AI 生成笔记',
  keyframes: '截取关键画面',
  reduce: '提炼来源要点',
  synthesize: '跨来源合并',
  transcript: '生成转写稿',
  render: '排版保存',
  parse: '解析内容',
  collect: '采集视频',
  distill: '生成笔记',
  partial: '部分完成',
  done: '完成',
}

type FilterKey = 'all' | 'active' | 'completed' | 'failed'

function cleanError(raw: string | null | undefined): string {
  if (!raw) return ''
  return raw
    .replace(/^(?:RuntimeError|ValueError|BilibiliError|ParseError|DistillError|LLMError):\s*/i, '')
    .trim()
}

function getBatchSummary(job: Job): CreatorBatchSummary | null {
  if (!['creator_batch', 'creator_collect', 'creator_crawl_all'].includes(job.job_type)) return null
  if (job.meta?.summary && typeof job.meta.summary === 'object') return job.meta.summary
  if (job.audience) {
    try {
      const parsed = JSON.parse(job.audience)
      if (parsed && typeof parsed === 'object') return parsed as CreatorBatchSummary
    } catch {
      return null
    }
  }
  return null
}

function getJobHeadline(job: Job): string {
  if (job.topic && job.topic.trim()) return job.topic.trim()
  if (job.source_titles.length === 1) return job.source_titles[0]
  if (job.source_titles.length > 1) return `${job.source_titles[0]} 等 ${job.source_titles.length} 篇`
  return JOB_TYPE_TAG[job.job_type] || job.job_type
}

function getPrimaryResultLink(job: Job, batch: CreatorBatchSummary | null): { to: string; label: string } | null {
  if (job.status !== 'completed') return null
  if (batch?.mode === 'collect_only' && batch.creator_folder_id) {
    return { to: `/inbox?folder=${batch.creator_folder_id}`, label: '打开博主文件夹' }
  }
  if (batch?.synthesis_document_id) {
    return { to: `/document/${batch.synthesis_document_id}`, label: '查看综述' }
  }
  if (batch?.creator_folder_id && (job.result_documents?.length || 0) > 1) {
    return { to: `/library?folder=${batch.creator_folder_id}`, label: '查看博主笔记' }
  }
  const docs = job.result_documents || []
  if (docs.length > 0) {
    const preferred =
      docs.find((d) => d.document_type === 'synthesis')
      || docs.find((d) => d.document_type === 'deep_dive')
      || docs.find((d) => d.document_type === 'summary')
      || docs[0]
    return {
      to: `/document/${preferred.id}`,
      label: preferred.document_type === 'synthesis' ? '查看综述' : '查看笔记',
    }
  }
  if (batch?.creator_folder_id) {
    return { to: `/inbox?folder=${batch.creator_folder_id}`, label: '打开博主文件夹' }
  }
  const firstSid = job.input_source_ids[0] || batch?.source_ids?.[0]
  if (firstSid) {
    return { to: `/source/${firstSid}`, label: '查看素材' }
  }
  return null
}

export function Jobs() {
  const { refreshCounts } = useAppState()
  const { toast } = useToast()
  const [items, setItems] = useState<Job[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<FilterKey>('all')
  const [busyId, setBusyId] = useState('')
  const [confirmClear, setConfirmClear] = useState(false)
  const [clearing, setClearing] = useState(false)

  const load = useCallback(async () => {
    try {
      const r = await api.listJobs()
      setItems(r.items)
      setError('')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
    const t = window.setInterval(load, 2500)
    return () => window.clearInterval(t)
  }, [load])

  const act = async (job: Job, kind: 'cancel' | 'pause' | 'resume' | 'retry' | 'delete') => {
    setBusyId(job.id)
    try {
      if (kind === 'cancel') await api.cancelJob(job.id)
      else if (kind === 'pause') await api.pauseJob(job.id)
      else if (kind === 'resume') await api.resumeJob(job.id)
      else if (kind === 'retry') await api.retryJob(job.id)
      else {
        await api.deleteJob(job.id)
        toast('已移除该条任务记录', 'ok')
      }
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setBusyId('')
    }
  }

  const handleClearFinished = async () => {
    setClearing(true)
    try {
      const r = await api.clearFinishedJobs()
      setConfirmClear(false)
      toast(`已清理 ${r.removed} 条已结束的任务记录（笔记和素材均保留）`, 'ok')
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setClearing(false)
    }
  }

  const isActiveStatus = (st: string) => st === 'running' || st === 'queued' || st === 'paused'
  const isFailedStatus = (st: string) => st === 'failed' || st === 'cancelled'

  const activeCount = items.filter((j) => isActiveStatus(j.status)).length
  const completedCount = items.filter((j) => j.status === 'completed').length
  const failedCount = items.filter((j) => isFailedStatus(j.status)).length
  const clearableCount = items.filter((j) => j.status === 'completed' || j.status === 'cancelled').length

  const shown = items.filter((j) => {
    if (filter === 'active') return isActiveStatus(j.status)
    if (filter === 'completed') return j.status === 'completed'
    if (filter === 'failed') return isFailedStatus(j.status)
    return true
  })

  const activeList = filter === 'all' ? shown.filter((j) => isActiveStatus(j.status)) : []
  const historyList = filter === 'all' ? shown.filter((j) => !isActiveStatus(j.status)) : shown

  const filterTabs: { key: FilterKey; label: string; count: number }[] = [
    { key: 'all', label: '全部', count: items.length },
    { key: 'active', label: '进行中', count: activeCount },
    { key: 'completed', label: '已完成', count: completedCount },
    { key: 'failed', label: '失败 / 取消', count: failedCount },
  ]

  return (
    <div className="fade-in jobs-wrap">
      <div className="page-head">
        <div>
          <h1 className="page-title">任务进度</h1>
          <p className="page-sub">查看视频解析、语音转写与 AI 总结进度，完成后可直接打开生成的笔记。</p>
        </div>
        <div className="row">
          {clearableCount > 0 && (
            <button onClick={() => setConfirmClear(true)}>
              <Icon name="trash" size={14} /> 清理已完成 ({clearableCount})
            </button>
          )}
          <button onClick={load}><Icon name="refresh" size={14} /> 刷新</button>
        </div>
      </div>

      {error && <ErrorBox message={error} onRetry={load} />}

      <div className="toolbar-bar">
        <div className="segmented" role="tablist" aria-label="任务状态筛选">
          {filterTabs.map((f) => (
            <button
              key={f.key}
              type="button"
              role="tab"
              aria-selected={filter === f.key}
              className={'segmented-btn' + (filter === f.key ? ' active' : '')}
              onClick={() => setFilter(f.key)}
            >
              {f.label}
              {f.count > 0 && <span className="tabular" style={{ marginLeft: 4, opacity: 0.75 }}>({f.count})</span>}
            </button>
          ))}
        </div>
        <div className="grow" />
        <span className="row dim tabular" style={{ fontSize: 12, gap: 6 }}>
          {activeCount > 0 && <i className="status-dot busy" />}
          {activeCount > 0 ? `${activeCount} 个任务处理中` : `共 ${shown.length} 条记录`}
        </span>
      </div>

      {loading ? <Spinner label="加载任务进度…" /> : shown.length === 0 ? (
        <EmptyState
          icon="tasks"
          title={filter === 'all' ? '还没有处理记录' : '当前分类下暂无任务'}
          hint="去首页粘贴 B站链接、同步收藏夹，或在素材库点击生成笔记后，这里会实时显示进度。"
          action={<Link to="/" className="btn primary small">去首页添加内容</Link>}
        />
      ) : (
        <div className="stack" style={{ gap: 18 }}>
          {activeList.length > 0 && (
            <div>
              <div className="job-section-label">
                <i className="status-dot busy" /> 正在处理 ({activeList.length})
              </div>
              <div className="jobs-table">
                {activeList.map((j) => (
                  <JobTableRow key={j.id} job={j} busy={busyId === j.id} onAct={act} />
                ))}
              </div>
            </div>
          )}

          {historyList.length > 0 && (
            <div>
              {activeList.length > 0 && (
                <div className="job-section-label">历史记录 ({historyList.length})</div>
              )}
              <div className="jobs-table">
                <div className="jobs-table-head">
                  <span>任务内容</span>
                  <span>生成产出</span>
                  <span>耗时 / 时间</span>
                  <span style={{ textAlign: 'right' }}>操作</span>
                </div>
                {historyList.map((j) => (
                  <JobTableRow key={j.id} job={j} busy={busyId === j.id} onAct={act} />
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {confirmClear && (
        <Confirm
          title="清理已结束的任务记录"
          message={`将清除 ${clearableCount} 条已完成/已取消的历史任务记录。你生成的图文笔记和素材文件会完好保留，不会受到任何影响。`}
          confirmText="确认清理"
          busy={clearing}
          onCancel={() => setConfirmClear(false)}
          onConfirm={handleClearFinished}
        />
      )}
    </div>
  )
}

function JobTableRow({
  job,
  busy,
  onAct,
}: {
  job: Job
  busy: boolean
  onAct: (job: Job, kind: 'cancel' | 'pause' | 'resume' | 'retry' | 'delete') => void
}) {
  const [errExpanded, setErrExpanded] = useState(false)
  const active = job.status === 'running' || job.status === 'queued'
  const paused = job.status === 'paused'
  const failed = job.status === 'failed'
  const cancelled = job.status === 'cancelled'
  const batch = getBatchSummary(job)
  const primaryLink = getPrimaryResultLink(job, batch)
  const headline = getJobHeadline(job)
  const typeTag = JOB_TYPE_TAG[job.job_type] || job.job_type
  const duration = job.started_at ? elapsedMs(job.started_at, job.completed_at) : ''
  const batchFailed = batch?.failed ?? []
  const shownBatchFailed = errExpanded ? batchFailed : batchFailed.slice(0, 3)

  const iconTone = active ? 'busy' : paused ? 'warn' : failed ? 'err' : job.status === 'completed' ? 'ok' : ''
  const rowCls = 'job-item' + (active || paused ? ' is-active' : '') + (failed ? ' is-failed' : '')
  const singleSourceId = job.input_source_ids.length === 1 ? job.input_source_ids[0] : ''
  const stageText = STAGE_NAME[job.stage || ''] || job.stage || ''

  let subtitle = ''
  if (active || paused) {
    subtitle = `正在${stageText || '处理'}${job.progress_note && job.progress_note !== '已完成' ? ` · ${job.progress_note}` : ''}`
  } else if (failed) {
    subtitle = stageText ? `在「${stageText}」阶段失败` : '执行失败'
  } else if (cancelled) {
    subtitle = '已手动取消'
  } else if (batch) {
    if (batch.mode === 'collect_only') {
      subtitle = `入库 ${batch.succeeded ?? 0} 条${batch.folder_count ? ` · 已建 ${batch.folder_count} 个子文件夹` : ''}${batchFailed.length > 0 ? ` · 失败 ${batchFailed.length} 条` : ''}`
    } else {
      subtitle = `成功 ${batch.succeeded ?? 0} 篇${batch.skipped_distilled ? `（复用已有 ${batch.skipped_distilled} 篇）` : ''}${batchFailed.length > 0 ? `，失败 ${batchFailed.length} 篇` : ''}`
    }
  } else if (job.source_titles.length > 1) {
    subtitle = `合并 ${job.source_titles.length} 篇素材`
  } else {
    subtitle = '已生成完成'
  }

  return (
    <div className={rowCls}>
      <div className="job-item-grid">
        {/* 列 1：状态图标 + 标题 + 副标题 */}
        <div className="job-col-title">
          <div className={`job-icon-wrap ${iconTone}`}>
            {active ? (
              <span className="spinner" />
            ) : paused ? (
              <Icon name="pause" size={16} />
            ) : failed ? (
              <Icon name="alert" size={17} />
            ) : job.status === 'completed' ? (
              <Icon name="check-circle" size={17} />
            ) : (
              <Icon name="close" size={16} />
            )}
          </div>
          <div className="job-main">
            <div className="job-head-line">
              {primaryLink ? (
                <Link to={primaryLink.to} className="job-title" title={headline}>{headline}</Link>
              ) : singleSourceId ? (
                <Link to={`/source/${singleSourceId}`} className="job-title" title={headline}>{headline}</Link>
              ) : (
                <span className="job-title" title={headline}>{headline}</span>
              )}
              <span className="badge">{typeTag}</span>
              {(active || paused || failed || cancelled) && (
                <span className={'badge ' + statusClass(job.status)}>
                  {STATUS_LABEL[job.status] || job.status}
                </span>
              )}
            </div>
            <div className="job-sub-line">{subtitle}</div>
          </div>
        </div>

        {/* 列 2：生成产出 */}
        <div className="job-col-outputs">
          {job.selected_outputs.length > 0 ? (
            job.selected_outputs.map((o) => (
              <span key={o} className="doc-mini-pill">{DOC_SHORT[o] || o}</span>
            ))
          ) : (
            <span className="muted" style={{ fontSize: 12 }}>—</span>
          )}
        </div>

        {/* 列 3：耗时 / 创建时间 */}
        <div className="job-col-time">
          <span>{duration ? `耗时 ${duration}` : '—'}</span>
          <span className="muted" style={{ fontSize: 11.5 }}>{fmtDate(job.created_at)}</span>
        </div>

        {/* 列 4：操作 */}
        <div className="job-col-actions">
          {active && (
            <>
              <button className="small" disabled={busy} onClick={() => onAct(job, 'pause')}>暂停</button>
              <button className="small" disabled={busy} onClick={() => onAct(job, 'cancel')}>取消</button>
            </>
          )}
          {paused && (
            <>
              <button className="small primary" disabled={busy} onClick={() => onAct(job, 'resume')}>继续</button>
              <button className="small" disabled={busy} onClick={() => onAct(job, 'cancel')}>取消</button>
            </>
          )}
          {(failed || cancelled) && (
            <button className="small primary" disabled={busy} onClick={() => onAct(job, 'retry')}>
              <Icon name="refresh" size={13} /> 重试
            </button>
          )}
          {primaryLink && (
            <Link to={primaryLink.to} className="btn small">
              {primaryLink.label} <Icon name="arrow-right" size={13} />
            </Link>
          )}
          {!active && !paused && (
            <button
              type="button"
              className="icon-danger-btn"
              disabled={busy}
              title="删除此条任务记录（不删笔记与素材）"
              aria-label="删除任务记录"
              onClick={() => onAct(job, 'delete')}
            >
              <Icon name="trash" size={14} />
            </button>
          )}
        </div>
      </div>

      {active && <div className="indeterminate"><i /></div>}

      {job.error_message && (
        <div className="job-err">{cleanError(job.error_message)}</div>
      )}

      {batchFailed.length > 0 && !job.error_message && (
        <div className="job-err">
          {shownBatchFailed.map((f, i) => (
            <div key={`${f.url || f.stage || 'err'}-${i}`}>
              {f.title || f.url || f.stage}：{cleanError(f.error)}
            </div>
          ))}
          {batchFailed.length > 3 && (
            <button
              type="button"
              className="ghost small"
              style={{ marginTop: 4, padding: '2px 6px', color: 'var(--err)' }}
              onClick={() => setErrExpanded((v) => !v)}
            >
              {errExpanded ? '收起' : `展开全部 ${batchFailed.length} 条失败详情`}
            </button>
          )}
        </div>
      )}
    </div>
  )
}
