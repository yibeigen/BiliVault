import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  api,
  type CreatorBatchItem,
  type CreatorGroup,
  type CreatorGroupVideos,
  type CreatorInfo,
  type CreatorOverview,
  type CreatorVideo,
} from '../lib/api'
import { useAppState } from '../lib/appState'
import { useToast } from '../lib/toast'
import {
  OUTPUT_OPTIONS, STATUS_LABEL, errorMessage, fmtDate, fmtDuration, statusClass,
} from '../lib/utils'
import { BilibiliQrModal } from './BilibiliQrModal'
import { Checkbox, Confirm, EmptyState, ErrorBox, Icon, Spinner } from './ui'

const DURATION_OPTIONS = [
  { value: 0, label: '全部时长' },
  { value: 60, label: '≥ 1 分钟' },
  { value: 300, label: '≥ 5 分钟' },
  { value: 900, label: '≥ 15 分钟' },
]

type ActiveView =
  | { type: 'uploads' }
  | { type: 'group'; kind: 'season' | 'series'; id: string; name: string }

function groupKey(kind: 'season' | 'series', id: string): string {
  return `${kind}:${id}`
}

function toBatchItem(v: CreatorVideo, fallbackGroup?: { kind: 'season' | 'series' | 'uncategorized'; id?: string; name: string }): CreatorBatchItem {
  return {
    url: v.url,
    bvid: v.bvid,
    title: v.title,
    author: v.author,
    duration_ms: v.duration_ms,
    published_at: v.published_at,
    cover_url: v.cover_url,
    description: v.description,
    play: v.play,
    group_kind: v.group_kind || fallbackGroup?.kind,
    group_id: v.group_id ?? fallbackGroup?.id ?? null,
    group_name: v.group_name || fallbackGroup?.name,
  }
}

export function CreatorDistill({ onStarted, embedded = false }: {
  onStarted?: () => void
  embedded?: boolean
}) {
  const { refreshCounts } = useAppState()
  const { toast } = useToast()
  const [input, setInput] = useState('')
  const [qrOpen, setQrOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState('')

  const [overview, setOverview] = useState<CreatorOverview | null>(null)
  const [activeView, setActiveView] = useState<ActiveView>({ type: 'uploads' })
  const [groupCache, setGroupCache] = useState<Record<string, CreatorGroupVideos>>({})
  const [groupLoading, setGroupLoading] = useState('')
  const [groupError, setGroupError] = useState('')

  // 列表加载后的本地筛选与排序
  const [keyword, setKeyword] = useState('')
  const [minDuration, setMinDuration] = useState(0)
  const [sortBy, setSortBy] = useState<'date' | 'play' | 'duration'>('date')

  // 支持跨目录单选视频 + 左侧整包勾选合集/系列
  const [pickedVideos, setPickedVideos] = useState<Map<string, CreatorBatchItem>>(new Map())
  const [pickedGroups, setPickedGroups] = useState<Map<string, CreatorGroup>>(new Map())

  const [outputs, setOutputs] = useState<string[]>(['summary', 'transcript', 'deep_dive'])
  const [synthesize, setSynthesize] = useState(false)
  const [downloadVideo, setDownloadVideo] = useState(false)
  const [topic, setTopic] = useState('')

  const [submittingMode, setSubmittingMode] = useState<'' | 'batch_distill' | 'batch_collect' | 'all_collect' | 'all_distill'>('')
  const [confirmCrawlAll, setConfirmCrawlAll] = useState(false)
  const [started, setStarted] = useState<{ jobId: string; summaryText: string; folderId?: string | null } | null>(null)

  const creatorInfo: CreatorInfo | undefined = useMemo(() => {
    if (!overview) return undefined
    return {
      mid: overview.mid,
      name: overview.author || `UID_${overview.mid}`,
      face: overview.face,
      sign: overview.sign,
      space_url: overview.space_url,
    }
  }, [overview])

  const loadGroup = async (
    ov: CreatorOverview,
    kind: 'season' | 'series',
    id: string,
    name: string,
    page = 1,
    append = false,
  ) => {
    const key = groupKey(kind, id)
    if (append) setLoadingMore(true)
    else { setGroupLoading(key); setGroupError('') }
    try {
      const res = await api.creatorGroupVideos({
        mid: ov.mid,
        kind,
        group_id: id,
        page,
        page_size: 30,
        author: ov.author || undefined,
        group_name: name,
      })
      setGroupCache((prev) => {
        const cur = prev[key]
        if (append && cur) {
          const seen = new Set(cur.items.map((x) => x.url))
          return {
            ...prev,
            [key]: { ...res, items: [...cur.items, ...res.items.filter((x) => !seen.has(x.url))] },
          }
        }
        return { ...prev, [key]: res }
      })
    } catch (e) {
      setGroupError(errorMessage(e))
    } finally {
      setGroupLoading('')
      setLoadingMore(false)
    }
  }

  const load = async () => {
    const target = input.trim()
    if (!target) return
    setLoading(true)
    setError('')
    setGroupError('')
    setOverview(null)
    setGroupCache({})
    setPickedVideos(new Map())
    setPickedGroups(new Map())
    setStarted(null)
    setKeyword('')
    try {
      const ov = await api.creatorOverview({ url: target, page: 1 })
      setOverview(ov)
      setTopic(ov.author ? `${ov.author} 视频知识专题` : 'UP 主视频知识专题')

      // 若输入的是具体合集/系列链接，自动定位并展开该合集/系列
      const allGroups = [...ov.seasons, ...ov.series]
      if (ov.selected_kind && ov.selected_id) {
        const matched = allGroups.find((g) => g.kind === ov.selected_kind && g.id === ov.selected_id)
        const targetName = matched?.name || (ov.selected_kind === 'season' ? `合集·${ov.selected_id}` : `系列·${ov.selected_id}`)
        setActiveView({ type: 'group', kind: ov.selected_kind, id: ov.selected_id, name: targetName })
        await loadGroup(ov, ov.selected_kind, ov.selected_id, targetName, 1, false)
      } else if (ov.uploads.blocked && allGroups.length > 0) {
        // 未登录导致全部投稿 412，但合集/系列可用：直接切到第一个合集，方便立刻勾选
        const first = allGroups[0]
        setActiveView({ type: 'group', kind: first.kind, id: first.id, name: first.name })
        await loadGroup(ov, first.kind, first.id, first.name, 1, false)
      } else {
        setActiveView({ type: 'uploads' })
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }

  const openGroupView = async (g: CreatorGroup) => {
    if (!overview) return
    setActiveView({ type: 'group', kind: g.kind, id: g.id, name: g.name })
    setGroupError('')
    const key = groupKey(g.kind, g.id)
    if (!groupCache[key]) {
      await loadGroup(overview, g.kind, g.id, g.name, 1, false)
    }
  }

  const loadMoreUploads = async () => {
    if (!overview || loadingMore) return
    const nextPage = (overview.uploads.page || 1) + 1
    setLoadingMore(true)
    setError('')
    try {
      const r = await api.creatorUploads({ url: overview.mid, page: nextPage })
      setOverview((prev) => {
        if (!prev) return prev
        const existing = new Set(prev.uploads.items.map((x) => x.url))
        const fresh = r.items.filter((x) => !existing.has(x.url))
        return {
          ...prev,
          uploads: {
            ...prev.uploads,
            items: [...prev.uploads.items, ...fresh],
            page: nextPage,
            has_more: Boolean(r.has_more),
            partial: r.partial,
            blocked_reason: r.blocked_reason,
          },
        }
      })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoadingMore(false)
    }
  }

  const activeGroupKey = activeView.type === 'group' ? groupKey(activeView.kind, activeView.id) : ''
  const activeGroupData = activeGroupKey ? groupCache[activeGroupKey] : undefined
  const activeGroupWholeChecked = Boolean(activeGroupKey && pickedGroups.has(activeGroupKey))

  const rawCurrentItems: CreatorVideo[] = useMemo(() => {
    if (!overview) return []
    if (activeView.type === 'uploads') return overview.uploads.items
    return activeGroupData?.items || []
  }, [overview, activeView, activeGroupData])

  const filteredItems = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    const items = rawCurrentItems.filter((v) => {
      if (kw && !v.title.toLowerCase().includes(kw)) return false
      if (minDuration > 0 && (!v.duration_ms || v.duration_ms < minDuration * 1000)) return false
      return true
    })
    if (sortBy === 'play') {
      items.sort((a, b) => (b.play || 0) - (a.play || 0))
    } else if (sortBy === 'duration') {
      items.sort((a, b) => (b.duration_ms || 0) - (a.duration_ms || 0))
    } else {
      items.sort((a, b) => (b.published_at || '').localeCompare(a.published_at || ''))
    }
    return items
  }, [rawCurrentItems, keyword, minDuration, sortBy])

  const uncollectedInView = useMemo(() => filteredItems.filter((i) => !i.collected), [filteredItems])

  const currentFallbackGroup = useMemo(() => {
    if (activeView.type === 'group') {
      return { kind: activeView.kind, id: activeView.id, name: activeView.name } as const
    }
    return { kind: 'uncategorized' as const, name: '未归类投稿' }
  }, [activeView])

  const toggleVideo = (video: CreatorVideo, checked: boolean) => {
    setPickedVideos((prev) => {
      const next = new Map(prev)
      if (checked) next.set(video.url, toBatchItem(video, currentFallbackGroup))
      else next.delete(video.url)
      return next
    })
  }

  const toggleWholeGroup = (g: CreatorGroup, checked: boolean) => {
    const key = groupKey(g.kind, g.id)
    setPickedGroups((prev) => {
      const next = new Map(prev)
      if (checked) next.set(key, g)
      else next.delete(key)
      return next
    })
  }

  const selectAllCurrent = () => {
    const pool = uncollectedInView.length > 0 ? uncollectedInView : filteredItems
    setPickedVideos((prev) => {
      const next = new Map(prev)
      for (const it of pool) {
        next.set(it.url, toBatchItem(it, currentFallbackGroup))
      }
      return next
    })
  }

  const invertCurrent = () => {
    setPickedVideos((prev) => {
      const next = new Map(prev)
      for (const it of filteredItems) {
        if (next.has(it.url)) next.delete(it.url)
        else next.set(it.url, toBatchItem(it, currentFallbackGroup))
      }
      return next
    })
  }

  const clearCurrent = () => {
    setPickedVideos((prev) => {
      const next = new Map(prev)
      for (const it of filteredItems) next.delete(it.url)
      return next
    })
  }

  const toggleOutput = (key: string, v: boolean) => {
    setOutputs((prev) => v ? [...new Set([...prev, key])] : prev.filter((k) => k !== key))
  }

  const groupVideoEstimate = useMemo(() => {
    let sum = 0
    pickedGroups.forEach((g) => { sum += g.total || 0 })
    return sum
  }, [pickedGroups])

  const hasSelection = pickedVideos.size > 0 || pickedGroups.size > 0

  const submitSelected = async (mode: 'collect_only' | 'distill') => {
    if (!overview || !hasSelection) return
    if (mode === 'distill' && outputs.length === 0) return
    setSubmittingMode(mode === 'collect_only' ? 'batch_collect' : 'batch_distill')
    setError('')
    try {
      const groups = Array.from(pickedGroups.values()).map((g) => ({
        kind: g.kind, id: g.id, name: g.name, total: g.total,
      }))
      const items = Array.from(pickedVideos.values())
      const defaultTopic = topic.trim() || (
        groups.length === 1 && items.length === 0
          ? `${overview.author || overview.mid} · ${groups[0].name}`
          : `${overview.author || overview.mid} · 批量${mode === 'collect_only' ? '入库' : '蒸馏'}`
      )
      const r = await api.creatorBatchDistill({
        creator: creatorInfo,
        groups,
        items,
        mode,
        outputs: mode === 'distill' ? outputs : undefined,
        topic: defaultTopic,
        synthesize: mode === 'distill' && synthesize,
        download_video: mode === 'distill' && downloadVideo,
      })
      const desc = mode === 'collect_only'
        ? `已提交入库建目录任务（预计 ${r.videos} 条视频），后台将按「${creatorInfo?.name} / 合集或未归类投稿」自动归档。`
        : `已提交批量蒸馏任务（预计 ${r.videos} 条视频），后台将自动建文件夹并逐条生成笔记。`
      setStarted({ jobId: r.job_id, summaryText: desc, folderId: overview.folder_id })
      toast(mode === 'collect_only' ? '已提交入库建目录任务' : '已提交批量蒸馏任务', 'ok')
      await refreshCounts()
      onStarted?.()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSubmittingMode('')
    }
  }

  const submitCrawlAll = async (mode: 'collect_only' | 'distill') => {
    if (!overview) return
    if (mode === 'distill' && outputs.length === 0) {
      setError('请先在下方至少勾选一种产出类型（如精华摘要、深度解析）')
      return
    }
    setConfirmCrawlAll(false)
    setSubmittingMode(mode === 'collect_only' ? 'all_collect' : 'all_distill')
    setError('')
    try {
      const r = await api.creatorCrawlAll({
        url: overview.space_url || overview.mid,
        mode,
        creator: creatorInfo,
        outputs: mode === 'distill' ? outputs : undefined,
        topic: mode === 'distill'
          ? (topic.trim() || `${overview.author || overview.mid} · 全部视频蒸馏`)
          : `${overview.author || overview.mid} · 全部视频入库`,
        synthesize: mode === 'distill' && synthesize,
        download_video: mode === 'distill' && downloadVideo,
      })
      const desc = mode === 'collect_only'
        ? `已提交「${overview.author || overview.mid}」全部视频入库任务，后台将自动拉全所有合集、系列与未归类投稿并建好文件夹。`
        : `已提交「${overview.author || overview.mid}」全量爬取并蒸馏任务，后台支持随时暂停与断点续传。`
      setStarted({ jobId: r.job_id, summaryText: desc, folderId: overview.folder_id })
      toast(mode === 'collect_only' ? '已开始全量入库建目录' : '已开始一键全量爬取蒸馏', 'ok')
      await refreshCounts()
      onStarted?.()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSubmittingMode('')
    }
  }

  const isCookieBlocked = error.includes('Cookie') || error.includes('-352') || error.includes('412') || error.includes('扫码')
  const totalGroups = (overview?.seasons.length || 0) + (overview?.series.length || 0)
  const hasMoreCurrent = activeView.type === 'uploads'
    ? Boolean(overview && (overview.uploads.has_more || overview.uploads.items.length < overview.uploads.total) && !overview.uploads.blocked)
    : Boolean(activeGroupData?.has_more)

  return (
    <div className={embedded ? 'creator-panel' : 'card creator-panel'}>
      {!embedded && <h3 className="section-title">按博主批量蒸馏</h3>}
      <p className="dim" style={{ fontSize: 13, margin: embedded ? '0 0 10px' : '-4px 0 10px' }}>
        粘贴 B站 UP 主主页链接、合集/系列链接或 UID，先轻量读取主页结构与合集目录，支持按合集/单条精确勾选，或一键全量爬取并自动按「博主 / 合集」建文件夹。
      </p>

      <div className="row wrap">
        <input
          className="grow"
          style={{ minWidth: 260 }}
          placeholder="https://space.bilibili.com/47439309 或合集链接 / UID"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') load() }}
        />
        <button className="primary" onClick={load} disabled={loading || !input.trim()}>
          {loading ? <span className="spinner" /> : <Icon name="search" />} 读取主页结构
        </button>
      </div>

      {loading && <div style={{ marginTop: 12 }}><Spinner label="正在读取博主名片、合集/系列目录与投稿列表…" /></div>}

      {error && (
        <div style={{ marginTop: 12 }}>
          <ErrorBox title="读取失败" message={error} onRetry={load} />
          {isCookieBlocked && (
            <div className="row wrap" style={{ marginTop: -6, fontSize: 12.5 }}>
              <button className="small primary" onClick={() => setQrOpen(true)}>扫码登录 B站</button>
              <Link to="/inbox" className="btn small">改用多链接批量导入</Link>
              <Link to="/jobs" className="btn small">查看/重试历史任务</Link>
            </div>
          )}
        </div>
      )}

      {overview && (
        <div style={{ marginTop: 14 }}>
          {/* 博主卡片 + 一键全量操作栏 */}
          <div className="creator-profile-bar">
            <div className="row" style={{ gap: 12, minWidth: 0, flex: '1 1 280px' }}>
              {overview.face ? (
                <img
                  src={overview.face}
                  alt={overview.author || ''}
                  className="creator-avatar"
                  referrerPolicy="no-referrer"
                />
              ) : (
                <div className="creator-avatar placeholder"><Icon name="user" size={18} /></div>
              )}
              <div style={{ minWidth: 0 }}>
                <div className="row wrap" style={{ gap: 8 }}>
                  <strong style={{ fontSize: 15 }}>{overview.author || `UID ${overview.mid}`}</strong>
                  <span className="badge tabular">共 {overview.archive_count || overview.uploads.total} 投稿</span>
                  {overview.seasons.length > 0 && (
                    <span className="badge bili tabular">{overview.seasons.length} 个合集</span>
                  )}
                  {overview.series.length > 0 && (
                    <span className="badge ok tabular">{overview.series.length} 个系列</span>
                  )}
                  {overview.space_url && (
                    <a href={overview.space_url} target="_blank" rel="noreferrer" className="dim" style={{ fontSize: 12 }}>
                      B站主页 ↗
                    </a>
                  )}
                  {overview.folder_id && (
                    <Link to={`/inbox?folder=${overview.folder_id}`} className="section-link" style={{ fontSize: 12 }}>
                      打开已有文件夹 →
                    </Link>
                  )}
                </div>
                {overview.sign && (
                  <div className="dim" style={{ fontSize: 12, marginTop: 3, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {overview.sign}
                  </div>
                )}
              </div>
            </div>

            <div className="row wrap" style={{ gap: 8 }}>
              <button
                type="button"
                className="small"
                disabled={submittingMode !== ''}
                onClick={() => submitCrawlAll('collect_only')}
                title="自动拉全所有合集/系列与未归类投稿的链接并建好文件夹，暂不解析转写"
              >
                {submittingMode === 'all_collect' ? <span className="spinner" /> : <Icon name="folder" size={14} />}
                {' '}全部入库（仅建目录）
              </button>
              <button
                type="button"
                className="small primary"
                disabled={submittingMode !== '' || outputs.length === 0}
                onClick={() => {
                  if ((overview.archive_count || overview.uploads.total) > 10) setConfirmCrawlAll(true)
                  else submitCrawlAll('distill')
                }}
                title="自动拉全全部视频并按合集归档，逐条解析生成图文笔记（支持暂停与断点续传）"
              >
                {submittingMode === 'all_distill' ? <span className="spinner" /> : <Icon name="sparkles" size={14} />}
                {' '}一键爬取并蒸馏全部
              </button>
            </div>
          </div>

          {/* 两栏结构浏览：左侧合集/系列目录树 + 右侧视频列表 */}
          <div className="creator-explorer">
            <aside className="creator-nav" aria-label="博主主页目录">
              <button
                type="button"
                className={'creator-nav-item' + (activeView.type === 'uploads' ? ' active' : '')}
                onClick={() => setActiveView({ type: 'uploads' })}
              >
                <Icon name="list" size={14} />
                <span className="creator-nav-name">全部投稿</span>
                <span className="creator-nav-count tabular">
                  {overview.uploads.blocked ? '风控' : overview.uploads.total}
                </span>
              </button>

              {overview.seasons.length > 0 && (
                <>
                  <div className="creator-nav-section">合集（{overview.seasons.length}）</div>
                  {overview.seasons.map((s) => {
                    const key = groupKey('season', s.id)
                    const isActive = activeView.type === 'group' && activeView.kind === 'season' && activeView.id === s.id
                    const wholeChecked = pickedGroups.has(key)
                    return (
                      <div key={key} className={'creator-nav-group' + (isActive ? ' active' : '') + (wholeChecked ? ' checked' : '')}>
                        <input
                          type="checkbox"
                          style={{ width: 'auto', flexShrink: 0 }}
                          checked={wholeChecked}
                          title={`整包勾选「${s.name}」全部 ${s.total} 条视频`}
                          onChange={(e) => toggleWholeGroup(s, e.target.checked)}
                        />
                        <button
                          type="button"
                          className="creator-nav-btn"
                          onClick={() => openGroupView(s)}
                          title={`${s.name}（${s.total} 条）`}
                        >
                          <Icon name="folder" size={13} />
                          <span className="creator-nav-name">{s.name}</span>
                          <span className="creator-nav-count tabular">{s.total}</span>
                        </button>
                      </div>
                    )
                  })}
                </>
              )}

              {overview.series.length > 0 && (
                <>
                  <div className="creator-nav-section">系列（{overview.series.length}）</div>
                  {overview.series.map((sr) => {
                    const key = groupKey('series', sr.id)
                    const isActive = activeView.type === 'group' && activeView.kind === 'series' && activeView.id === sr.id
                    const wholeChecked = pickedGroups.has(key)
                    return (
                      <div key={key} className={'creator-nav-group' + (isActive ? ' active' : '') + (wholeChecked ? ' checked' : '')}>
                        <input
                          type="checkbox"
                          style={{ width: 'auto', flexShrink: 0 }}
                          checked={wholeChecked}
                          title={`整包勾选「${sr.name}」全部 ${sr.total} 条视频`}
                          onChange={(e) => toggleWholeGroup(sr, e.target.checked)}
                        />
                        <button
                          type="button"
                          className="creator-nav-btn"
                          onClick={() => openGroupView(sr)}
                          title={`${sr.name}（${sr.total} 条）`}
                        >
                          <Icon name="layers" size={13} />
                          <span className="creator-nav-name">{sr.name}</span>
                          <span className="creator-nav-count tabular">{sr.total}</span>
                        </button>
                      </div>
                    )
                  })}
                </>
              )}

              {totalGroups === 0 && (
                <div className="dim" style={{ fontSize: 12, padding: '8px 10px', lineHeight: 1.5 }}>
                  该博主暂未创建合集或系列，爬取后将统一归入「{overview.author || overview.mid} / 未归类投稿」。
                </div>
              )}

              {totalGroups > 0 && (
                <div className="dim" style={{ fontSize: 11.5, padding: '8px 10px 2px', lineHeight: 1.45, borderTop: '1px solid var(--border)', marginTop: 6 }}>
                  勾选左侧复选框可直接整包采集整个合集/系列；点击名称可展开单选。
                </div>
              )}
            </aside>

            <div className="creator-main">
              <div className="row wrap spread">
                <div className="row wrap" style={{ gap: 8 }}>
                  <strong style={{ fontSize: 13.5 }}>
                    {activeView.type === 'uploads' ? '全部投稿' : activeView.name}
                  </strong>
                  <span className="dim tabular" style={{ fontSize: 12.5 }}>
                    {activeView.type === 'uploads'
                      ? `共 ${overview.uploads.total} 条 · 已载入 ${overview.uploads.items.length} 条`
                      : activeGroupData
                        ? `共 ${activeGroupData.total} 条 · 已载入 ${activeGroupData.items.length} 条`
                        : '加载中…'}
                  </span>
                </div>
                {rawCurrentItems.length > 0 && !activeGroupWholeChecked && (
                  <div className="row wrap">
                    <button className="small" onClick={selectAllCurrent}>
                      {uncollectedInView.length > 0 ? `全选未采 (${uncollectedInView.length})` : '全选当前'}
                    </button>
                    <button className="small" onClick={invertCurrent}>反选</button>
                    <button className="small" onClick={clearCurrent}>清空当前</button>
                  </div>
                )}
              </div>

              {activeGroupWholeChecked && activeView.type === 'group' && (
                <div className="notice" style={{ marginTop: 8, borderColor: 'var(--accent)', background: 'var(--accent-soft)' }}>
                  已整包勾选「<strong>{activeView.name}</strong>」：提交后将自动拉全该{activeView.kind === 'season' ? '合集' : '系列'}内的全部视频，并归入
                  <code>{overview.author || overview.mid} / {activeView.name}</code> 文件夹。
                  若只想挑其中几期，可取消左侧整包勾选后在下方单选。
                </div>
              )}

              {activeView.type === 'uploads' && overview.uploads.blocked && (
                <div className="card" style={{ marginTop: 10, borderColor: 'var(--warn)', background: 'var(--warn-soft)' }}>
                  <div style={{ fontSize: 13, fontWeight: 600 }}>「全部投稿」接口被 B站风控拦截（未登录 412）</div>
                  <div className="dim" style={{ fontSize: 12.5, marginTop: 4 }}>
                    你可以直接点击左侧已读取到的 {totalGroups} 个合集/系列进行勾选与蒸馏；或扫码登录 B站后解锁「全部投稿」和散篇视频。
                  </div>
                  <div className="row wrap" style={{ marginTop: 8 }}>
                    <button className="small primary" onClick={() => setQrOpen(true)}>扫码登录 B站</button>
                  </div>
                </div>
              )}

              {activeView.type === 'uploads' && overview.uploads.partial && !overview.uploads.blocked && (
                <div className="notice" style={{ marginTop: 8 }}>
                  只读取到部分投稿：{overview.uploads.blocked_reason}。可在设置页扫码登录提高稳定性。
                </div>
              )}

              {groupLoading && activeView.type === 'group' && (
                <div style={{ marginTop: 14 }}><Spinner label={`正在读取「${activeView.name}」内的视频…`} /></div>
              )}

              {groupError && activeView.type === 'group' && (
                <div style={{ marginTop: 10 }}>
                  <ErrorBox
                    title="读取合集/系列失败"
                    message={groupError}
                    onRetry={() => loadGroup(overview, activeView.kind, activeView.id, activeView.name, 1, false)}
                  />
                </div>
              )}

              {!groupLoading && rawCurrentItems.length > 0 && (
                <>
                  <div className="row wrap" style={{ marginTop: 10 }}>
                    <div className="search-box" style={{ maxWidth: 240, height: 32 }}>
                      <Icon name="search" size={14} />
                      <input
                        placeholder="在当前列表中筛选标题…"
                        value={keyword}
                        onChange={(e) => setKeyword(e.target.value)}
                      />
                    </div>
                    <select
                      value={minDuration}
                      onChange={(e) => setMinDuration(Number(e.target.value))}
                      className="toolbar-select"
                    >
                      {DURATION_OPTIONS.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
                    </select>
                    <select
                      value={sortBy}
                      onChange={(e) => setSortBy(e.target.value as 'date' | 'play' | 'duration')}
                      className="toolbar-select"
                    >
                      <option value="date">最新发布</option>
                      <option value="play">最多播放</option>
                      <option value="duration">时长最长</option>
                    </select>
                  </div>

                  {filteredItems.length === 0 ? (
                    <div style={{ marginTop: 12 }}>
                      <EmptyState title="没有匹配的视频" hint="可以清空关键词或放宽时长筛选。" />
                    </div>
                  ) : (
                    <div className="creator-list">
                      {filteredItems.map((v) => (
                        <CreatorRow
                          key={v.url}
                          video={v}
                          checked={activeGroupWholeChecked || pickedVideos.has(v.url)}
                          lockedByGroup={activeGroupWholeChecked}
                          onToggle={(c) => toggleVideo(v, c)}
                        />
                      ))}
                    </div>
                  )}

                  {hasMoreCurrent && (
                    <div className="center" style={{ marginTop: 10 }}>
                      <button
                        className="small"
                        disabled={loadingMore}
                        onClick={() => {
                          if (activeView.type === 'uploads') loadMoreUploads()
                          else if (activeGroupData) {
                            loadGroup(overview, activeView.kind, activeView.id, activeView.name, activeGroupData.page + 1, true)
                          }
                        }}
                      >
                        {loadingMore ? <span className="spinner" /> : null}
                        {loadingMore ? ' 加载中…' : '加载更多视频'}
                      </button>
                    </div>
                  )}
                </>
              )}

              {!groupLoading && rawCurrentItems.length === 0 && !(activeView.type === 'uploads' && overview.uploads.blocked) && !groupError && (
                <div style={{ marginTop: 12 }}>
                  <EmptyState title="该目录下暂无视频" hint="可以切换左侧其他合集或系列查看。" />
                </div>
              )}
            </div>
          </div>

          {/* 产出选项与提交栏 */}
          <div className="creator-options">
            <div className="row wrap" style={{ gap: 16 }}>
              {OUTPUT_OPTIONS.map((o) => (
                <Checkbox
                  key={o.key}
                  checked={outputs.includes(o.key)}
                  onChange={(v) => toggleOutput(o.key, v)}
                  label={o.label}
                />
              ))}
            </div>
            <div style={{ marginTop: 10 }}>
              <Checkbox
                checked={synthesize}
                onChange={setSynthesize}
                label="蒸馏完成后额外生成 1 篇综合专题文稿（需 ≥2 条成功，并自动归入该博主/合集目录）"
              />
            </div>
            <div style={{ marginTop: 8 }}>
              <Checkbox
                checked={downloadVideo}
                onChange={setDownloadVideo}
                label="同时下载原视频到本地（按博主/合集分目录存放，会占用较多磁盘空间）"
              />
            </div>
            {synthesize && (
              <input
                style={{ marginTop: 8 }}
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                placeholder="综合专题名称"
              />
            )}
          </div>

          <div className="row wrap spread" style={{ marginTop: 12, gap: 10 }}>
            <div className="dim" style={{ fontSize: 12.5 }}>
              {hasSelection ? (
                <>
                  已选
                  {pickedGroups.size > 0 && <strong> {pickedGroups.size} 个整包合集/系列（约 {groupVideoEstimate} 条）</strong>}
                  {pickedGroups.size > 0 && pickedVideos.size > 0 && ' + '}
                  {pickedVideos.size > 0 && <strong> {pickedVideos.size} 条单选视频</strong>}
                  {' · 自动归档至 '}
                  <strong>{overview.author || overview.mid}</strong> 主文件夹
                </>
              ) : (
                <>请勾选左侧合集/系列或右侧视频，或直接使用右上角「全部入库 / 一键爬取并蒸馏全部」。</>
              )}
            </div>
            <div className="row wrap" style={{ gap: 8 }}>
              <button
                type="button"
                disabled={submittingMode !== '' || !hasSelection}
                onClick={() => submitSelected('collect_only')}
              >
                {submittingMode === 'batch_collect' ? <span className="spinner" /> : <Icon name="folder" size={14} />}
                {' '}仅入库所选（建目录）
              </button>
              <button
                type="button"
                className="primary"
                disabled={submittingMode !== '' || !hasSelection || outputs.length === 0}
                onClick={() => submitSelected('distill')}
              >
                {submittingMode === 'batch_distill' ? <span className="spinner" /> : <Icon name="play" size={14} />}
                {' '}开始批量蒸馏
              </button>
            </div>
          </div>
        </div>
      )}

      {started && (
        <div className="card" style={{ marginTop: 12, borderColor: 'var(--ok)', background: 'var(--ok-soft)' }}>
          <div className="row wrap spread" style={{ gap: 10 }}>
            <span style={{ color: 'var(--ok)', fontSize: 13, fontWeight: 550 }}>{started.summaryText}</span>
            <div className="row wrap">
              <Link to={started.folderId ? `/inbox?folder=${started.folderId}` : '/inbox'} className="btn small">
                查看素材库文件夹
              </Link>
              <Link to="/jobs" className="btn small primary">查看任务进度 →</Link>
            </div>
          </div>
        </div>
      )}

      {confirmCrawlAll && overview && (
        <Confirm
          title={`一键爬取并蒸馏「${overview.author || overview.mid}」全部视频`}
          message={`该博主共约 ${overview.archive_count || overview.uploads.total} 条投稿（含 ${overview.seasons.length} 个合集、${overview.series.length} 个系列）。后台将自动拉全清单、按「博主 / 合集或未归类投稿」建立文件夹，并逐条解析和生成所选笔记。`}
          confirmText="确认开始全量蒸馏"
          busy={submittingMode === 'all_distill'}
          onCancel={() => setConfirmCrawlAll(false)}
          onConfirm={() => submitCrawlAll('distill')}
        >
          <div className="notice" style={{ marginTop: 8 }}>
            如果只想先建好目录、稍后再挑合集慢慢蒸馏，建议改点「全部入库（仅建目录）」。全量蒸馏支持在任务进度页随时暂停与断点续传，已生成过笔记的视频会自动跳过复用。
          </div>
        </Confirm>
      )}

      {qrOpen && (
        <BilibiliQrModal
          onClose={() => setQrOpen(false)}
          onSuccess={async () => {
            setQrOpen(false)
            toast('B站扫码登录成功，正在重新读取主页结构…', 'ok')
            await load()
          }}
        />
      )}
    </div>
  )
}

function CreatorRow({ video, checked, lockedByGroup, onToggle }: {
  video: CreatorVideo
  checked: boolean
  lockedByGroup?: boolean
  onToggle: (v: boolean) => void
}) {
  const [imgFailed, setImgFailed] = useState(false)
  const showImg = video.cover_url && !imgFailed
  return (
    <label className={'creator-row' + (checked ? ' selected' : '')}>
      <input
        type="checkbox"
        style={{ width: 'auto' }}
        disabled={lockedByGroup}
        checked={checked}
        onChange={(e) => onToggle(e.target.checked)}
      />
      {showImg
        ? <img className="creator-thumb" src={video.cover_url!} alt="" loading="lazy"
               referrerPolicy="no-referrer" onError={() => setImgFailed(true)} />
        : <div className="creator-thumb placeholder"><Icon name="play" /></div>}
      <div className="grow" style={{ minWidth: 0 }}>
        <div className="creator-title">{video.title}</div>
        <div className="source-meta">
          {video.duration_ms ? <span className="tabular">{fmtDuration(video.duration_ms)}</span> : null}
          <span>{fmtDate(video.published_at)}</span>
          {video.play != null && <span className="tabular">{video.play.toLocaleString()} 播放</span>}
          {video.collected && (
            <span className={'badge ' + statusClass(video.status || '')}>
              已入库{video.status ? ` · ${STATUS_LABEL[video.status] || video.status}` : ''}
            </span>
          )}
        </div>
      </div>
      {video.source_id && (
        <Link to={`/source/${video.source_id}`} className="dim" style={{ fontSize: 12 }}
              onClick={(e) => e.stopPropagation()}>查看</Link>
      )}
    </label>
  )
}
