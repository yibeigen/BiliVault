import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, type Collection, type FolderNode, type FolderTreeResponse, type Source } from '../lib/api'
import { useAppState } from '../lib/appState'
import { useToast } from '../lib/toast'
import { STATUS_LABEL, TYPE_LABEL, errorMessage, fmtDate, fmtDuration, platformLabel, statusClass } from '../lib/utils'
import { AddContentModal } from '../components/AddContentModal'
import { BatchImportModal } from '../components/BatchImportModal'
import { findActiveFolder } from '../components/FolderSidebar'
import { SourceCard, SourceThumb } from '../components/SourceCard'
import { Checkbox, Confirm, EmptyState, ErrorBox, Icon, Modal, Spinner } from '../components/ui'

const STATUS_OPTIONS = [
  { key: '', label: '全部状态' },
  { key: 'collected', label: '待解析' },
  { key: 'parsing', label: '解析中' },
  { key: 'parsed', label: '已解析' },
  { key: 'parse_failed', label: '解析失败' },
]

function FolderThumbMosaic({ covers, icon = 'folder' }: {
  covers?: string[]
  icon?: 'folder' | 'layers'
}) {
  const valid = (covers || []).filter(Boolean).slice(0, 4)
  if (valid.length === 0) {
    return (
      <div className="fcard-cover empty">
        <Icon name={icon} size={22} />
      </div>
    )
  }
  if (valid.length === 1) {
    return (
      <div className="fcard-cover single">
        <img src={api.fileUrl(valid[0])} alt="" loading="lazy" />
      </div>
    )
  }
  return (
    <div className={'fcard-cover mosaic' + (valid.length === 2 ? ' two' : '')}>
      {valid.map((rel, i) => (
        <img key={`${rel}-${i}`} src={api.fileUrl(rel)} alt="" loading="lazy" />
      ))}
    </div>
  )
}

export function Inbox() {
  const { refreshCounts } = useAppState()
  const { toast } = useToast()
  const nav = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const [items, setItems] = useState<Source[]>([])
  const [collections, setCollections] = useState<Collection[]>([])
  const [folderTree, setFolderTree] = useState<FolderTreeResponse | null>(null)
  const [folderId, setFolderId] = useState<string>(() => {
    const raw = searchParams.get('folder') || ''
    return raw === '__ungrouped__' ? '' : raw
  })
  const [initialLoading, setInitialLoading] = useState(true)
  const [fetching, setFetching] = useState(false)
  const [error, setError] = useState('')

  const [filter, setFilter] = useState('')
  const [platform, setPlatform] = useState('')
  const [sourceType, setSourceType] = useState('')
  const [search, setSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [filterOpen, setFilterOpen] = useState(false)
  const filterBoxRef = useRef<HTMLDivElement | null>(null)

  const [view, setView] = useState<'grid' | 'list'>('list')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [addOpen, setAddOpen] = useState(false)
  const [batchOpen, setBatchOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<Source | null>(null)
  const [collectOpen, setCollectOpen] = useState(false)

  const [deleteTarget, setDeleteTarget] = useState<Source | 'batch' | null>(null)
  const [deleteFiles, setDeleteFiles] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const [busy, setBusy] = useState('')
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedSearch(search.trim()), 240)
    return () => window.clearTimeout(t)
  }, [search])

  useEffect(() => {
    const qf = searchParams.get('folder') || ''
    const norm = qf === '__ungrouped__' ? '' : qf
    if (norm !== folderId) setFolderId(norm)
  }, [searchParams]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!filterOpen) return
    const onDocClick = (e: MouseEvent) => {
      if (filterBoxRef.current && !filterBoxRef.current.contains(e.target as Node)) {
        setFilterOpen(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [filterOpen])

  const openFolder = (nextId: string) => {
    setFolderId(nextId)
    setSelected(new Set())
    const nextParams = new URLSearchParams(searchParams)
    if (nextId) nextParams.set('folder', nextId)
    else nextParams.delete('folder')
    setSearchParams(nextParams, { replace: true })
  }

  const hasFilters = Boolean(filter || platform || sourceType || debouncedSearch)
  const activeFilterCount = (filter ? 1 : 0) + (platform ? 1 : 0) + (sourceType ? 1 : 0)

  const load = useCallback(async () => {
    abortRef.current?.abort()
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setFetching(true)
    try {
      // 根目录且无搜索/筛选时：只拉散落的未归组文件 + 文件夹树（各博主内容收在对应文件夹里）
      const collectionQuery = folderId
        ? folderId
        : (hasFilters ? undefined : '__ungrouped__')

      const [r, tree] = await Promise.all([
        api.listSources({
          status: filter || undefined,
          platform: platform || undefined,
          type: sourceType || undefined,
          search: debouncedSearch || undefined,
          collection_id: collectionQuery,
        }, ctrl.signal),
        api.folderTree().catch(() => null),
      ])
      setItems(r.items)
      if (tree) setFolderTree(tree)
      setSelected((prev) => {
        if (prev.size === 0) return prev
        const valid = new Set(r.items.map((x) => x.id))
        const next = new Set(Array.from(prev).filter((id) => valid.has(id)))
        return next.size === prev.size ? prev : next
      })
      setError('')
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') return
      setError(errorMessage(e))
    } finally {
      if (!ctrl.signal.aborted) {
        setFetching(false)
        setInitialLoading(false)
      }
    }
  }, [filter, platform, sourceType, debouncedSearch, folderId, hasFilters])

  useEffect(() => {
    load()
    return () => abortRef.current?.abort()
  }, [load])

  const activeFolder = useMemo(() => findActiveFolder(folderTree, folderId), [folderTree, folderId])
  const selectedItems = items.filter((i) => selected.has(i.id))

  // 当前层级应显示的子文件夹：根目录显示博主+自定义分组；进博主目录后仅在真正存在合集/系列时展示子文件夹
  const visibleFolders: FolderNode[] = useMemo(() => {
    if (!folderTree || hasFilters) return []
    if (!folderId) {
      return [...folderTree.creators, ...folderTree.custom_groups]
    }
    if (activeFolder?.node.kind === 'creator') {
      const kids = (activeFolder.node.children || []).filter((k) => k.source_count > 0 || k.document_count > 0)
      const hasRealCollections = kids.some((k) => k.kind === 'season' || k.kind === 'series')
      return hasRealCollections ? kids : []
    }
    return []
  }, [folderTree, folderId, activeFolder, hasFilters])

  const toggle = (id: string, v: boolean) => {
    const next = new Set(selected)
    v ? next.add(id) : next.delete(id)
    setSelected(next)
  }

  const clearFilters = () => {
    setFilter('')
    setPlatform('')
    setSourceType('')
    setSearch('')
  }

  const copyDiskPath = async (p: string) => {
    try {
      await navigator.clipboard.writeText(p)
      toast('已复制本地文件夹路径', 'ok')
    } catch {
      toast('复制路径失败', 'err')
    }
  }

  const exportFolderZip = async (cid: string) => {
    setBusy('export')
    try {
      const r = await api.exportFolderZip(cid)
      const a = document.createElement('a')
      a.href = api.fileUrl(r.relpath)
      a.download = r.relpath.split('/').pop() || 'folder-notes.zip'
      document.body.appendChild(a)
      a.click()
      a.remove()
      toast(`已打包导出 ${r.documents} 篇笔记`, 'ok')
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setBusy('')
    }
  }

  const openDelete = (target: Source | 'batch') => {
    setDeleteFiles(false)
    setDeleteTarget(target)
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      if (deleteTarget === 'batch') {
        const r = await api.batchDeleteSources(Array.from(selected), deleteFiles)
        setSelected(new Set())
        toast(`已删除 ${r.deleted} 条记录${r.files_removed ? `，并清理 ${r.files_removed} 个文件` : '（本地文件保留）'}`, 'ok')
      } else {
        const r = await api.deleteSource(deleteTarget.id, deleteFiles)
        setSelected((prev) => {
          const next = new Set(prev); next.delete(deleteTarget.id); return next
        })
        toast(`已删除记录${r.files_removed ? `，并清理 ${r.files_removed} 个文件` : '（本地文件保留）'}`, 'ok')
      }
      setDeleteTarget(null)
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setDeleting(false)
    }
  }

  const distillSelected = async () => {
    if (selectedItems.length === 0) return
    setBusy('distill')
    try {
      const outputs = ['summary', 'deep_dive', 'transcript']
      let submitted = 0
      for (const s of selectedItems) {
        if (s.segment_count === 0) continue
        await api.distill(s.id, outputs)
        submitted += 1
      }
      setSelected(new Set())
      if (submitted > 0) {
        toast(`已提交 ${submitted} 个蒸馏任务`, 'ok')
      } else {
        toast('所选内容都还没有解析出文字，请先解析或导入字幕。', 'info')
      }
      await Promise.all([load(), refreshCounts()])
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setBusy('')
    }
  }

  const parseSelected = async () => {
    if (selectedItems.length === 0) return
    setBusy('parse')
    setError('')
    const errors: string[] = []
    let ok = 0
    for (const s of selectedItems) {
      try {
        await api.parseSource(s.id)
        ok += 1
      } catch (e) {
        errors.push(`${s.title}：${errorMessage(e)}`)
      }
    }
    setBusy('')
    toast(`解析完成 ${ok} 条${errors.length ? `，${errors.length} 条失败` : ''}`, errors.length ? 'err' : 'ok')
    if (errors.length) setError(errors.join('\n'))
    setSelected(new Set())
    await Promise.all([load(), refreshCounts()])
  }

  const openAddToCollection = async () => {
    try {
      const r = await api.listCollections()
      setCollections(r.items)
      setCollectOpen(true)
    } catch (e) {
      toast(errorMessage(e), 'err')
    }
  }

  const totalCount = folderId
    ? items.length
    : (hasFilters ? items.length : (folderTree?.total_sources ?? items.length))
  const isAllEmpty = !initialLoading && visibleFolders.length === 0 && items.length === 0

  return (
    <div className="fade-in">
      <div className="page-head">
        <div>
          <h1 className="page-title">素材库</h1>
          <p className="page-sub">按博主与合集自动归档，支持检索、批量解析与生成笔记。</p>
        </div>
        <div className="row">
          <button onClick={() => setBatchOpen(true)}><Icon name="layers" size={15} /> 批量导入</button>
          <button className="primary" onClick={() => setAddOpen(true)}><Icon name="plus" size={15} /> 添加素材</button>
        </div>
      </div>

      {error && <ErrorBox message={error} onRetry={load} />}

      {/* 唯一一行统一操作栏：面包屑 + 搜索 + 折叠筛选 + 视图切换 */}
      <div className="finder-bar">
        <nav className="finder-crumb" aria-label="文件夹路径">
          <button
            type="button"
            className={'crumb-btn' + (!folderId ? ' current' : '')}
            onClick={() => openFolder('')}
          >
            全部内容
          </button>
          {activeFolder?.parent && (
            <>
              <span className="crumb-sep">/</span>
              <button
                type="button"
                className="crumb-btn"
                onClick={() => openFolder(activeFolder.parent!.id)}
              >
                {activeFolder.parent.name}
              </button>
            </>
          )}
          {activeFolder && (
            <>
              <span className="crumb-sep">/</span>
              <span className="crumb-current">{activeFolder.node.name}</span>
            </>
          )}
          <span className="crumb-count tabular">{totalCount}</span>
        </nav>

        <div className="finder-actions">
          {activeFolder && (
            <div className="row" style={{ gap: 4 }}>
              {activeFolder.fullDiskPath && (
                <button
                  type="button"
                  className="ghost small"
                  title={`复制本地路径：${activeFolder.fullDiskPath}`}
                  onClick={() => copyDiskPath(activeFolder.fullDiskPath!)}
                >
                  <Icon name="copy" size={13} /> 目录路径
                </button>
              )}
              {activeFolder.node.source_count >= 2 && (
                <Link to={`/topics?folder=${activeFolder.id}`} className="btn ghost small">
                  <Icon name="layers" size={13} /> 合并总结
                </Link>
              )}
              {activeFolder.node.document_count > 0 && (
                <button
                  type="button"
                  className="ghost small"
                  disabled={busy !== ''}
                  onClick={() => exportFolderZip(activeFolder.id)}
                >
                  <Icon name="download" size={13} /> 导出笔记
                </button>
              )}
            </div>
          )}

          <div className="search-box finder-search">
            <Icon name="search" size={14} />
            <input
              placeholder="搜索标题 / 博主…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            {search && (
              <button type="button" className="ghost small" style={{ padding: 2 }} onClick={() => setSearch('')} aria-label="清空搜索">
                <Icon name="close" size={12} />
              </button>
            )}
            {fetching && !initialLoading && <span className="spinner" />}
          </div>

          <div className="filter-pop-wrap" ref={filterBoxRef}>
            <button
              type="button"
              className={'small' + (activeFilterCount > 0 ? ' active-filter-btn' : '')}
              onClick={() => setFilterOpen((v) => !v)}
            >
              <Icon name="sliders" size={13} />
              筛选{activeFilterCount > 0 ? ` (${activeFilterCount})` : ''}
            </button>
            {filterOpen && (
              <div className="filter-popover fade-in">
                <div className="filter-pop-row">
                  <label>状态</label>
                  <select value={filter} onChange={(e) => setFilter(e.target.value)}>
                    {STATUS_OPTIONS.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
                  </select>
                </div>
                <div className="filter-pop-row">
                  <label>平台</label>
                  <select value={platform} onChange={(e) => setPlatform(e.target.value)}>
                    <option value="">全部平台</option>
                    <option value="bilibili">B站</option>
                    <option value="web">网页文章</option>
                    <option value="local">本地文件</option>
                  </select>
                </div>
                <div className="filter-pop-row">
                  <label>类型</label>
                  <select value={sourceType} onChange={(e) => setSourceType(e.target.value)}>
                    <option value="">全部类型</option>
                    <option value="video">视频</option>
                    <option value="article">文章</option>
                    <option value="document">文档</option>
                    <option value="audio">音频</option>
                    <option value="image">图片</option>
                  </select>
                </div>
                {activeFilterCount > 0 && (
                  <button
                    type="button"
                    className="ghost small"
                    style={{ width: '100%', marginTop: 4 }}
                    onClick={() => { setFilter(''); setPlatform(''); setSourceType(''); setFilterOpen(false) }}
                  >
                    重置筛选
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="segmented" role="group" aria-label="视图切换">
            <button
              type="button"
              className={'segmented-btn' + (view === 'grid' ? ' active' : '')}
              onClick={() => setView('grid')}
              title="卡片视图"
            >
              <Icon name="grid" size={14} />
            </button>
            <button
              type="button"
              className={'segmented-btn' + (view === 'list' ? ' active' : '')}
              onClick={() => setView('list')}
              title="列表视图"
            >
              <Icon name="list" size={14} />
            </button>
          </div>
        </div>
      </div>

      {initialLoading ? (
        <Spinner label="加载素材库…" />
      ) : isAllEmpty ? (
        <EmptyState
          icon="inbox"
          title={hasFilters ? '没有匹配的素材' : '素材库是空的'}
          hint={hasFilters
            ? '试试清空搜索关键词或重置筛选条件。'
            : '去首页输入 B站博主主页、粘贴视频链接，或点击右上角添加素材。'}
          action={hasFilters
            ? <button onClick={clearFilters}>重置筛选</button>
            : <button className="primary" onClick={() => setAddOpen(true)}>添加素材</button>}
        />
      ) : (
        <div className="stack" style={{ gap: 22 }}>
          {/* 文件夹区（顶层为博主与分组；进博主目录后若有合集/系列则展示子文件夹） */}
          {visibleFolders.length > 0 && (
            <section>
              <div className="finder-sec-label">
                {!folderId ? `文件夹 (${visibleFolders.length})` : `合集与系列 (${visibleFolders.length})`}
              </div>
              <div className="fcard-grid">
                {visibleFolders.map((f) => {
                  const seasonCount = (f.children || []).filter((k) => k.kind === 'season' || k.kind === 'series').length
                  return (
                    <button
                      key={f.id}
                      type="button"
                      className="fcard"
                      onClick={() => openFolder(f.id)}
                    >
                      <FolderThumbMosaic
                        covers={f.preview_covers}
                        icon={f.kind === 'group' || f.kind === 'series' ? 'layers' : 'folder'}
                      />
                      <div className="fcard-info">
                        <div className="fcard-name" title={f.name}>{f.name}</div>
                        <div className="fcard-meta tabular">
                          <span>{f.source_count} 条</span>
                          {f.document_count > 0 && <span>· {f.document_count} 笔记</span>}
                          {seasonCount > 0 && <span>· {seasonCount} 合集</span>}
                          {(f.failed_count || 0) > 0 && (
                            <span style={{ color: 'var(--err)' }}>· {f.failed_count} 失败</span>
                          )}
                        </div>
                      </div>
                      <span className="fcard-arrow"><Icon name="chevron-right" size={15} /></span>
                    </button>
                  )
                })}
              </div>
            </section>
          )}

          {/* 内容条目区（根目录显示散落的本地/网页文件；进文件夹或搜索时显示具体视频/文件） */}
          {items.length > 0 && (
            <section>
              {visibleFolders.length > 0 && (
                <div className="finder-sec-label">
                  {!folderId ? `其他文件 (${items.length})` : `全部内容 (${items.length})`}
                </div>
              )}
              {view === 'grid' ? (
                <div className="source-grid">
                  {items.map((s) => (
                    <SourceCard
                      key={s.id}
                      source={s}
                      selectable
                      selected={selected.has(s.id)}
                      onSelect={(v) => toggle(s.id, v)}
                      onDelete={() => openDelete(s)}
                    />
                  ))}
                </div>
              ) : (
                <div className="source-list">
                  {items.map((s) => (
                    <div key={s.id} className={'source-row' + (selected.has(s.id) ? ' selected' : '')}>
                      <input
                        type="checkbox"
                        checked={selected.has(s.id)}
                        onChange={(e) => toggle(s.id, e.target.checked)}
                        style={{ width: 'auto' }}
                      />
                      <div onClick={() => nav(`/source/${s.id}`)}>
                        <SourceThumb source={s} small />
                      </div>
                      <div className="grow" onClick={() => nav(`/source/${s.id}`)} style={{ cursor: 'pointer', minWidth: 0 }}>
                        <div className="source-title" style={{ minHeight: 'auto' }}>{s.title}</div>
                        <div className="source-meta" style={{ marginTop: 2 }}>
                          <span className={s.platform === 'bilibili' ? 'badge bili' : ''}>{platformLabel(s.platform)}</span>
                          <span className="meta-dot">{TYPE_LABEL[s.source_type] || s.source_type}</span>
                          {s.author && !folderId && <span className="meta-dot">{s.author}</span>}
                          {s.duration_ms ? <span className="meta-dot tabular">{fmtDuration(s.duration_ms)}</span> : null}
                          <span className="meta-dot">{fmtDate(s.collected_at)}</span>
                          <span className="meta-dot tabular">{s.segment_count} 段</span>
                          {s.folder?.group_name && s.folder.group_kind !== 'uncategorized' && !activeFolder?.parent && (
                            <span className="meta-dot">{s.folder.group_name}</span>
                          )}
                          {s.tags?.length > 0 && <span className="meta-dot">#{s.tags.join(' #')}</span>}
                        </div>
                      </div>
                      <span className={'badge ' + statusClass(s.status)}>{STATUS_LABEL[s.status] || s.status}</span>
                      <button className="ghost small" onClick={() => setEditTarget(s)} title="编辑标题/标签/备注">编辑</button>
                      <button className="icon-danger-btn" onClick={() => openDelete(s)} title="删除" aria-label={`删除 ${s.title}`}>
                        <Icon name="trash" size={14} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      )}

      {/* 勾选时底部悬浮胶囊条（不顶动页面布局） */}
      {selected.size > 0 && (
        <div className="floating-batch-bar fade-in" role="region" aria-label="批量操作">
          <span className="floating-batch-count tabular">已选 <strong>{selected.size}</strong> 项</span>
          <span className="floating-batch-sep" />
          <button className="ghost small" onClick={() => setSelected(new Set(items.map((i) => i.id)))}>全选</button>
          <button className="small" disabled={busy !== ''} onClick={parseSelected}>
            {busy === 'parse' && <span className="spinner" />} 解析
          </button>
          <button className="small primary" disabled={busy !== ''} onClick={distillSelected}>
            {busy === 'distill' && <span className="spinner" />} 生成笔记
          </button>
          <button className="small" onClick={openAddToCollection}>加入分组</button>
          <button className="small danger" onClick={() => openDelete('batch')}>删除</button>
          <button className="ghost small" onClick={() => setSelected(new Set())} aria-label="取消选择">
            <Icon name="close" size={14} />
          </button>
        </div>
      )}

      {addOpen && (
        <AddContentModal
          onClose={() => setAddOpen(false)}
          onDone={async (msg) => {
            toast(msg, 'ok'); setAddOpen(false)
            await Promise.all([load(), refreshCounts()])
          }}
        />
      )}

      {batchOpen && (
        <BatchImportModal
          onClose={() => setBatchOpen(false)}
          onDone={async (msg) => {
            toast(msg, 'ok'); setBatchOpen(false)
            await Promise.all([load(), refreshCounts()])
          }}
        />
      )}

      {editTarget && (
        <EditSourceModal
          source={editTarget}
          onClose={() => setEditTarget(null)}
          onSaved={async () => {
            setEditTarget(null)
            toast('已更新内容信息', 'ok')
            await load()
          }}
        />
      )}

      {collectOpen && (
        <AddToCollectionModal
          sourceIds={Array.from(selected)}
          collections={collections}
          onClose={() => setCollectOpen(false)}
          onDone={async (msg) => {
            setCollectOpen(false)
            setSelected(new Set())
            toast(msg, 'ok')
            await Promise.all([load(), refreshCounts()])
          }}
        />
      )}

      {deleteTarget && (
        <Confirm
          title={deleteTarget === 'batch' ? `批量删除 ${selected.size} 条内容` : '删除内容'}
          message={deleteTarget === 'batch'
            ? `确定删除选中的 ${selected.size} 条内容吗？`
            : `确定删除《${deleteTarget.title}》吗？`}
          danger
          busy={deleting}
          confirmText="确认删除"
          onCancel={() => { if (!deleting) setDeleteTarget(null) }}
          onConfirm={confirmDelete}
        >
          <div className="notice" style={{ marginTop: 10 }}>
            默认仅删除数据库记录，本地文件仍保留。如需一并清理文件，请勾选下方选项后点击「确认删除」。
          </div>
          <div style={{ marginTop: 12 }}>
            <Checkbox
              checked={deleteFiles}
              onChange={setDeleteFiles}
              label="同时删除关联的本地文件与知识文稿（不可恢复）"
            />
          </div>
        </Confirm>
      )}
    </div>
  )
}

function EditSourceModal({ source, onClose, onSaved }: {
  source: Source; onClose: () => void; onSaved: () => void
}) {
  const [title, setTitle] = useState(source.title)
  const [tagsText, setTagsText] = useState((source.tags || []).join(', '))
  const [note, setNote] = useState(source.note || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const save = async () => {
    if (!title.trim()) { setError('标题不能为空'); return }
    setBusy(true); setError('')
    try {
      const tags = tagsText.split(/[,，]/).map((s) => s.trim()).filter(Boolean)
      await api.patchSource(source.id, { title: title.trim(), tags, note })
      onSaved()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="编辑内容信息" onClose={onClose} width={520}>
      <div className="stack">
        <div>
          <label>标题</label>
          <input value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div>
          <label>标签（用逗号分隔）</label>
          <input value={tagsText} onChange={(e) => setTagsText(e.target.value)} placeholder="React, 性能优化" />
        </div>
        <div>
          <label>备注</label>
          <textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="添加阅读或处理备注…" />
        </div>
        {error && <ErrorBox message={error} />}
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <button onClick={onClose}>取消</button>
          <button className="primary" onClick={save} disabled={busy}>
            {busy && <span className="spinner" />} 保存
          </button>
        </div>
      </div>
    </Modal>
  )
}

function AddToCollectionModal({ sourceIds, collections, onClose, onDone }: {
  sourceIds: string[]; collections: Collection[]; onClose: () => void; onDone: (msg: string) => void
}) {
  const [cid, setCid] = useState(collections[0]?.id || '')
  const [newName, setNewName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async () => {
    setBusy(true); setError('')
    try {
      if (newName.trim()) {
        await api.createCollection(newName.trim(), sourceIds)
        onDone(`已新建分组「${newName.trim()}」并加入 ${sourceIds.length} 条素材`)
      } else if (cid) {
        const r = await api.addToCollection(cid, sourceIds)
        onDone(`已加入分组（新增 ${r.added} 条）`)
      } else {
        setError('请选择现有分组或输入新分组名称')
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={`将 ${sourceIds.length} 条内容加入分组`} onClose={onClose} width={460}>
      <div className="stack">
        {collections.length > 0 && (
          <div>
            <label>选择已有分组</label>
            <select value={cid} onChange={(e) => setCid(e.target.value)}>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>{c.display_name || c.name}（{c.source_ids.length}）</option>
              ))}
            </select>
          </div>
        )}
        <div>
          <label>或创建新分组</label>
          <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="留空则加入上方选中的分组" />
        </div>
        {error && <ErrorBox message={error} />}
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <button onClick={onClose}>取消</button>
          <button className="primary" onClick={submit} disabled={busy}>
            {busy && <span className="spinner" />} 确认加入
          </button>
        </div>
      </div>
    </Modal>
  )
}
