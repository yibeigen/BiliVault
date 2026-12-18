import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type BiliFavFolder, type CreatorVideo } from '../lib/api'
import { useAppState } from '../lib/appState'
import { useToast } from '../lib/toast'
import {
  OUTPUT_OPTIONS, STATUS_LABEL, errorMessage, fmtDate, fmtDuration, statusClass,
} from '../lib/utils'
import { BilibiliQrModal } from './BilibiliQrModal'
import { Checkbox, EmptyState, ErrorBox, Icon, Spinner } from './ui'

export function BilibiliLibraryDistill({
  loggedIn,
  onStarted,
  onLoggedIn,
}: {
  loggedIn?: boolean
  onStarted?: () => void
  onLoggedIn?: () => void | Promise<void>
}) {
  const { refreshCounts } = useAppState()
  const { toast } = useToast()

  const [sourceTab, setSourceTab] = useState<'watchlater' | 'favorites'>('watchlater')
  const [qrOpen, setQrOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loadingAll, setLoadingAll] = useState(false)
  const stopLoadAllRef = useRef(false)
  const [error, setError] = useState('')

  const [items, setItems] = useState<CreatorVideo[]>([])
  const [total, setTotal] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [page, setPage] = useState(1)

  const [folders, setFolders] = useState<BiliFavFolder[]>([])
  const [folderId, setFolderId] = useState('')
  const [folderTitle, setFolderTitle] = useState('')

  const [keyword, setKeyword] = useState('')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [outputs, setOutputs] = useState<string[]>(['summary', 'deep_dive', 'transcript'])
  const [synthesize, setSynthesize] = useState(false)
  const [downloadVideo, setDownloadVideo] = useState(false)
  const [topic, setTopic] = useState('')
  const [starting, setStarting] = useState(false)
  const [started, setStarted] = useState<{ jobId: string; count: number } | null>(null)

  const loadWatchLater = useCallback(async () => {
    setLoading(true); setError(''); setStarted(null)
    try {
      const r = await api.biliWatchLater()
      setItems(r.items)
      setTotal(r.total)
      setHasMore(false)
      setPage(1)
      setPicked(new Set(r.items.filter((i) => !i.collected).slice(0, 10).map((i) => i.url)))
      setTopic('B站稍后再看知识合集')
    } catch (e) {
      setError(errorMessage(e))
      setItems([])
    } finally {
      setLoading(false)
    }
  }, [])

  const loadFavVideos = useCallback(async (mid: string, pn = 1, append = false) => {
    if (!mid) return
    if (append) setLoadingMore(true)
    else { stopLoadAllRef.current = true; setLoadingAll(false); setLoading(true); setError(''); setStarted(null) }
    try {
      const r = await api.biliFavoriteVideos(mid, pn)
      setFolderTitle(r.folder_title)
      setTotal(r.total)
      setHasMore(r.has_more)
      setPage(r.page)
      if (append) {
        setItems((prev) => {
          const seen = new Set(prev.map((x) => x.url))
          return [...prev, ...r.items.filter((x) => !seen.has(x.url))]
        })
      } else {
        setItems(r.items)
        setPicked(new Set(r.items.filter((i) => !i.collected).slice(0, 10).map((i) => i.url)))
        setTopic(`${r.folder_title} · 收藏夹专题`)
      }
      return r
    } catch (e) {
      setError(errorMessage(e))
      if (!append) setItems([])
      return null
    } finally {
      setLoading(false)
      setLoadingMore(false)
    }
  }, [])

  const loadAllFavVideos = async () => {
    if (!folderId || loadingAll || loadingMore || !hasMore) return
    stopLoadAllRef.current = false
    setLoadingAll(true)
    setError('')
    let nextPage = page + 1
    let more: boolean = hasMore
    try {
      while (more && !stopLoadAllRef.current && nextPage <= 100) {
        const r = await api.biliFavoriteVideos(folderId, nextPage)
        setTotal(r.total)
        setPage(r.page)
        setHasMore(r.has_more)
        more = r.has_more
        setItems((prev) => {
          const seen = new Set(prev.map((x) => x.url))
          return [...prev, ...r.items.filter((x) => !seen.has(x.url))]
        })
        nextPage += 1
        if (more && !stopLoadAllRef.current) {
          await new Promise((res) => window.setTimeout(res, 220))
        }
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoadingAll(false)
    }
  }

  const loadFavFolders = useCallback(async () => {
    setLoading(true); setError(''); setStarted(null)
    try {
      const r = await api.biliFavorites()
      setFolders(r.folders)
      if (r.folders.length > 0) {
        const first = r.folders[0]
        setFolderId(first.id)
        await loadFavVideos(first.id, 1, false)
      } else {
        setItems([])
        setTotal(0)
        setLoading(false)
      }
    } catch (e) {
      setError(errorMessage(e))
      setFolders([])
      setItems([])
      setLoading(false)
    }
  }, [loadFavVideos])

  useEffect(() => {
    if (!loggedIn) return
    if (sourceTab === 'watchlater') loadWatchLater()
    else loadFavFolders()
  }, [loggedIn, sourceTab, loadWatchLater, loadFavFolders])

  const filteredItems = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    if (!kw) return items
    return items.filter(
      (v) => v.title.toLowerCase().includes(kw) || (v.author || '').toLowerCase().includes(kw),
    )
  }, [items, keyword])

  const selectable = filteredItems.filter((i) => !i.collected)

  const toggle = (url: string, v: boolean) => {
    const next = new Set(picked)
    v ? next.add(url) : next.delete(url)
    setPicked(next)
  }

  const toggleOutput = (key: string, v: boolean) => {
    setOutputs((prev) => v ? [...new Set([...prev, key])] : prev.filter((k) => k !== key))
  }

  const start = async () => {
    if (picked.size === 0 || outputs.length === 0) return
    setStarting(true); setError('')
    try {
      const urls = items.filter((i) => picked.has(i.url)).map((i) => i.url)
      const r = await api.creatorBatchDistill({
        urls,
        outputs,
        topic: topic.trim() || undefined,
        synthesize,
        download_video: downloadVideo,
      })
      setStarted({ jobId: r.job_id, count: r.videos })
      await refreshCounts()
      onStarted?.()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setStarting(false)
    }
  }

  if (!loggedIn) {
    return (
      <div>
        <EmptyState
          icon="bookmark"
          title="同步 B站「稍后再看」与「我的收藏夹」"
          hint="借鉴 BiliNote / bilibili-summary 工作流：扫码登录你的 B站账号后，可直接勾选稍后再看或任意收藏夹视频，一键批量蒸馏为图文笔记。"
          action={(
            <button className="primary" onClick={() => setQrOpen(true)}>
              <Icon name="tv" size={15} /> 扫码登录 B站
            </button>
          )}
        />
        {qrOpen && (
          <BilibiliQrModal
            onClose={() => setQrOpen(false)}
            onSuccess={async () => {
              setQrOpen(false)
              toast('B站登录成功，正在同步你的清单…', 'ok')
              await onLoggedIn?.()
            }}
          />
        )}
      </div>
    )
  }

  return (
    <div className="creator-panel">
      <div className="row wrap spread" style={{ marginBottom: 12 }}>
        <div className="row wrap">
          <div className="segmented">
            <button
              type="button"
              className={'segmented-btn' + (sourceTab === 'watchlater' ? ' active' : '')}
              onClick={() => setSourceTab('watchlater')}
            >
              <Icon name="clock" size={14} /> 稍后再看
            </button>
            <button
              type="button"
              className={'segmented-btn' + (sourceTab === 'favorites' ? ' active' : '')}
              onClick={() => setSourceTab('favorites')}
            >
              <Icon name="star" size={14} /> 我的收藏夹
            </button>
          </div>
          {sourceTab === 'favorites' && folders.length > 0 && (
            <select
              className="toolbar-select"
              value={folderId}
              onChange={(e) => {
                setFolderId(e.target.value)
                loadFavVideos(e.target.value, 1, false)
              }}
            >
              {folders.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.title}（{f.media_count}）
                </option>
              ))}
            </select>
          )}
        </div>
        <button
          className="small"
          disabled={loading}
          onClick={() => sourceTab === 'watchlater' ? loadWatchLater() : loadFavFolders()}
        >
          <Icon name="refresh" size={13} /> 刷新清单
        </button>
      </div>

      {loading && <Spinner label={sourceTab === 'watchlater' ? '正在读取稍后再看…' : '正在读取收藏夹…'} />}

      {error && (
        <div>
          <ErrorBox
            title="读取 B站清单失败"
            message={error}
            onRetry={() => sourceTab === 'watchlater' ? loadWatchLater() : loadFavFolders()}
          />
          {(error.includes('登录') || error.includes('Cookie')) && (
            <button className="small primary" onClick={() => setQrOpen(true)}>重新扫码登录 B站</button>
          )}
        </div>
      )}

      {!loading && !error && (
        <>
          <div className="row wrap spread">
            <div className="row wrap">
              <strong style={{ fontSize: 13.5 }}>
                {sourceTab === 'watchlater' ? '稍后再看' : (folderTitle || '收藏夹')}
              </strong>
              <span className="dim tabular" style={{ fontSize: 12.5 }}>
                共 {total} 条 · 已载入 {items.length} 条
              </span>
            </div>
            <div className="row wrap" style={{ gap: 8 }}>
              <div className="search-box" style={{ maxWidth: 210, height: 30 }}>
                <Icon name="search" size={13} />
                <input
                  placeholder="筛选标题 / UP主…"
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                />
              </div>
              {sourceTab === 'favorites' && hasMore && (
                loadingAll ? (
                  <button className="small" onClick={() => { stopLoadAllRef.current = true }}>
                    <span className="spinner" /> 停止加载（{items.length}/{total}）
                  </button>
                ) : (
                  <button className="small" disabled={loadingMore} onClick={loadAllFavVideos}>
                    加载全部（余 {Math.max(0, total - items.length)}）
                  </button>
                )
              )}
              <button className="small" onClick={() => setPicked(new Set(selectable.map((i) => i.url)))}>
                全选未采
              </button>
              <button className="small" onClick={() => setPicked(new Set())}>清空</button>
            </div>
          </div>

          {filteredItems.length === 0 ? (
            <div style={{ marginTop: 12 }}>
              <EmptyState
                title={keyword ? '没有匹配的视频' : '当前清单是空的'}
                hint={keyword ? '试试清空搜索关键词。' : '去 B站添加一些稍后再看或收藏视频后再刷新。'}
              />
            </div>
          ) : (
            <div
              className="creator-list"
              onScroll={(e) => {
                if (sourceTab !== 'favorites' || !hasMore || loadingMore || loadingAll) return
                const el = e.currentTarget
                if (el.scrollHeight - el.scrollTop - el.clientHeight < 120) {
                  loadFavVideos(folderId, page + 1, true)
                }
              }}
            >
              {filteredItems.map((v) => (
                <label key={v.url} className={'creator-row' + (picked.has(v.url) ? ' selected' : '')}>
                  <input
                    type="checkbox"
                    style={{ width: 'auto' }}
                    disabled={v.collected}
                    checked={picked.has(v.url)}
                    onChange={(e) => toggle(v.url, e.target.checked)}
                  />
                  {v.cover_url ? (
                    <img
                      className="creator-thumb"
                      src={v.cover_url}
                      alt=""
                      loading="lazy"
                      referrerPolicy="no-referrer"
                    />
                  ) : (
                    <div className="creator-thumb placeholder"><Icon name="play" /></div>
                  )}
                  <div className="grow" style={{ minWidth: 0 }}>
                    <div className="creator-title">{v.title}</div>
                    <div className="source-meta">
                      {v.author && <span>{v.author}</span>}
                      {v.duration_ms ? <span className="meta-dot tabular">{fmtDuration(v.duration_ms)}</span> : null}
                      {v.published_at && <span className="meta-dot">{fmtDate(v.published_at)}</span>}
                      {v.collected && (
                        <span className={'badge ' + statusClass(v.status || '')}>
                          已采集{v.status ? ` · ${STATUS_LABEL[v.status] || v.status}` : ''}
                        </span>
                      )}
                    </div>
                  </div>
                  {v.source_id && (
                    <Link
                      to={`/source/${v.source_id}`}
                      className="dim"
                      style={{ fontSize: 12 }}
                      onClick={(e) => e.stopPropagation()}
                    >
                      查看
                    </Link>
                  )}
                </label>
              ))}
            </div>
          )}

          {sourceTab === 'favorites' && hasMore && (
            <div className="row wrap center" style={{ marginTop: 10, justifyContent: 'center', gap: 8 }}>
              <button
                className="small"
                disabled={loadingMore || loadingAll}
                onClick={() => loadFavVideos(folderId, page + 1, true)}
              >
                {loadingMore ? <span className="spinner" /> : null}
                {loadingMore ? ' 加载中…' : `继续加载（已载入 ${items.length}/${total}，滚动到底也会自动加载）`}
              </button>
              {loadingAll ? (
                <button className="small" onClick={() => { stopLoadAllRef.current = true }}>
                  <span className="spinner" /> 停止加载
                </button>
              ) : (
                <button className="small primary" disabled={loadingMore} onClick={loadAllFavVideos}>
                  一键加载全部（余 {Math.max(0, total - items.length)} 条）
                </button>
              )}
            </div>
          )}

          {items.length > 0 && (
            <>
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
                    label="完成后额外生成一篇综合专题文稿（需 ≥2 条成功）"
                  />
                </div>
                <div style={{ marginTop: 8 }}>
                  <Checkbox
                    checked={downloadVideo}
                    onChange={setDownloadVideo}
                    label="同时下载原视频到本地（供离线播放，会占用较多磁盘空间）"
                  />
                </div>
                {synthesize && (
                  <input
                    style={{ marginTop: 8 }}
                    value={topic}
                    onChange={(e) => setTopic(e.target.value)}
                    placeholder="专题名称"
                  />
                )}
              </div>

              <div className="row wrap spread" style={{ marginTop: 12 }}>
                <span className="dim" style={{ fontSize: 12 }}>
                  已选 {picked.size} 条 · 有字幕直接读取；无字幕自动走本地语音转写并按章节配图。
                </span>
                <button
                  className="primary"
                  onClick={start}
                  disabled={starting || picked.size === 0 || outputs.length === 0}
                >
                  {starting ? <span className="spinner" /> : <Icon name="play" />}
                  {' '}开始批量蒸馏（{picked.size}）
                </button>
              </div>
            </>
          )}
        </>
      )}

      {started && (
        <div className="card" style={{ marginTop: 12, borderColor: 'var(--ok)', background: 'var(--ok-soft)' }}>
          <div className="row wrap spread">
            <span style={{ color: 'var(--ok)', fontWeight: 550 }}>
              已提交 {started.count} 个视频的批量蒸馏任务，正在后台处理。
            </span>
            <Link to="/jobs" className="btn small primary">查看进度 →</Link>
          </div>
        </div>
      )}

      {qrOpen && (
        <BilibiliQrModal
          onClose={() => setQrOpen(false)}
          onSuccess={async () => {
            setQrOpen(false)
            toast('B站扫码登录成功', 'ok')
            await onLoggedIn?.()
          }}
        />
      )}
    </div>
  )
}
