import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, type Doc, type FolderNode, type FolderTreeResponse, type SearchHit } from '../lib/api'
import { useToast } from '../lib/toast'
import { DOC_LABEL, downloadHtml, errorMessage, fmtDate } from '../lib/utils'
import { findActiveFolder } from '../components/FolderSidebar'
import { SnippetText } from '../components/SnippetText'
import { Confirm, EmptyState, ErrorBox, Icon, Spinner } from '../components/ui'

const DOC_TYPES = [
  { key: '', label: '全部类型' },
  { key: 'summary', label: '精华摘要' },
  { key: 'deep_dive', label: '深度解析' },
  { key: 'transcript', label: '完整转写' },
  { key: 'learning_guide', label: '学习资料' },
  { key: 'synthesis', label: '合并综述' },
]

function docBadgeTone(docType: string): string {
  if (docType === 'deep_dive') return 'busy'
  if (docType === 'summary') return 'ok'
  if (docType === 'synthesis') return 'bili'
  if (docType === 'learning_guide') return 'warn'
  return ''
}

export function Library() {
  const { toast } = useToast()
  const nav = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [docs, setDocs] = useState<Doc[]>([])
  const [folderTree, setFolderTree] = useState<FolderTreeResponse | null>(null)
  const [folderId, setFolderId] = useState<string>(() => {
    const raw = searchParams.get('folder') || ''
    return raw === '__ungrouped__' ? '' : raw
  })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [type, setType] = useState('')
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<SearchHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [delDoc, setDelDoc] = useState<Doc | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [exportingZip, setExportingZip] = useState(false)

  useEffect(() => {
    const qf = searchParams.get('folder') || ''
    const norm = qf === '__ungrouped__' ? '' : qf
    if (norm !== folderId) setFolderId(norm)
  }, [searchParams]) // eslint-disable-line react-hooks/exhaustive-deps

  const openFolder = (nextId: string) => {
    setFolderId(nextId)
    setHits(null)
    const nextParams = new URLSearchParams(searchParams)
    if (nextId) nextParams.set('folder', nextId)
    else nextParams.delete('folder')
    setSearchParams(nextParams, { replace: true })
  }

  const load = useCallback(async () => {
    setLoading(true)
    try {
      // 根目录且未按类型筛选时：各博主笔记收在文件夹里，下方只展示未归属博主的散篇/多来源笔记
      const colQuery = folderId ? folderId : (type ? undefined : '__ungrouped__')
      const [r, tree] = await Promise.all([
        api.listDocuments({ type: type || undefined, collection_id: colQuery }),
        api.folderTree().catch(() => null),
      ])
      setDocs(r.items)
      if (tree) setFolderTree(tree)
      setError('')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [type, folderId])

  useEffect(() => { load() }, [load])

  const activeFolder = useMemo(() => findActiveFolder(folderTree, folderId), [folderTree, folderId])

  const visibleFolders: FolderNode[] = useMemo(() => {
    if (!folderTree || type) return []
    if (!folderId) {
      return [...folderTree.creators, ...folderTree.custom_groups].filter((f) => f.document_count > 0)
    }
    if (activeFolder?.node.kind === 'creator') {
      const kids = (activeFolder.node.children || []).filter((k) => k.document_count > 0)
      const hasRealCollections = kids.some((k) => k.kind === 'season' || k.kind === 'series')
      return hasRealCollections ? kids : []
    }
    return []
  }, [folderTree, folderId, activeFolder, type])

  const search = async () => {
    if (!q.trim()) { setHits(null); return }
    setSearching(true)
    try {
      const r = await api.search(q.trim())
      setHits(r.items)
      setError('')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSearching(false)
    }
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
    setExportingZip(true)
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
      setExportingZip(false)
    }
  }

  const confirmDelete = async () => {
    if (!delDoc) return
    setDeleting(true)
    try {
      await api.deleteDocument(delDoc.id)
      setDelDoc(null)
      toast('已删除文稿', 'ok')
      await load()
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setDeleting(false)
    }
  }

  const quickCopy = async (d: Doc) => {
    try {
      await navigator.clipboard.writeText(d.markdown || '')
      toast('已复制 Markdown 到剪贴板', 'ok')
    } catch {
      toast('复制失败', 'err')
    }
  }

  const quickExportHtml = async (d: Doc) => {
    try {
      const res = await api.exportDocument(d.id, 'html')
      if (res.content) downloadHtml(d.title, res.content)
      toast('已导出离线图文 HTML', 'ok')
    } catch (e) {
      toast(errorMessage(e), 'err')
    }
  }

  const totalCount = folderId
    ? docs.length
    : (type ? docs.length : (folderTree?.total_documents ?? docs.length))

  return (
    <div className="fade-in">
      <div className="page-head">
        <div>
          <h1 className="page-title">我的笔记</h1>
          <p className="page-sub">按博主与合集自动沉淀在本地，支持全文检索与 Markdown / HTML 导出。</p>
        </div>
        <Link to="/topics" className="btn primary"><Icon name="layers" size={15} /> 多篇合并总结</Link>
      </div>
      {error && <ErrorBox message={error} onRetry={load} />}

      {/* 唯一一行统一操作栏：面包屑 + 类型下拉 + 全文检索 */}
      <div className="finder-bar">
        <nav className="finder-crumb" aria-label="笔记文件夹路径">
          <button
            type="button"
            className={'crumb-btn' + (!folderId && hits === null ? ' current' : '')}
            onClick={() => openFolder('')}
          >
            全部笔记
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
          <span className="crumb-count tabular">{hits !== null ? hits.length : totalCount}</span>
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
              {docs.length > 0 && (
                <button
                  type="button"
                  className="ghost small"
                  disabled={exportingZip}
                  onClick={() => exportFolderZip(activeFolder.id)}
                >
                  <Icon name="download" size={13} /> 导出 ZIP
                </button>
              )}
              {activeFolder.node.source_count >= 2 && (
                <Link to={`/topics?folder=${activeFolder.id}`} className="btn ghost small">
                  <Icon name="layers" size={13} /> 合并总结
                </Link>
              )}
            </div>
          )}

          <select
            value={type}
            onChange={(e) => { setHits(null); setType(e.target.value) }}
            className="toolbar-select"
            aria-label="按笔记类型筛选"
          >
            {DOC_TYPES.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
          </select>

          <div className="search-box finder-search" style={{ maxWidth: 260 }}>
            <Icon name="search" size={14} />
            <input
              placeholder="全文检索（按 Enter）…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') search() }}
            />
            {searching && <span className="spinner" />}
            {(hits !== null || q) && !searching && (
              <button
                type="button"
                className="ghost small"
                style={{ padding: 2 }}
                onClick={() => { setHits(null); setQ('') }}
                aria-label="清空搜索"
              >
                <Icon name="close" size={12} />
              </button>
            )}
          </div>
        </div>
      </div>

      {hits !== null ? (
        <div>
          {hits.length === 0 ? (
            <EmptyState icon="search" title="没有命中结果" hint="试试更短的关键词或换一个说法。" />
          ) : (
            <div className="stack">
              {hits.map((h, idx) => {
                const to = h.kind === 'document' ? `/document/${h.id}`
                  : h.kind === 'source' ? `/source/${h.id}` : `/source/${h.source_id}`
                const hitKey = `${h.kind}-${h.id || h.source_id || 'x'}-${idx}`
                return (
                  <div key={hitKey} className="source-row" style={{ alignItems: 'flex-start', flexDirection: 'column', gap: 6 }} onClick={() => nav(to)}>
                    <div className="row wrap spread" style={{ width: '100%' }}>
                      <strong>{h.title}</strong>
                      <span className="badge">
                        {h.kind === 'document' ? (DOC_LABEL[h.document_type || ''] || '文稿')
                          : h.kind === 'source' ? '内容' : '段落'}
                      </span>
                    </div>
                    <div className="dim" style={{ fontSize: 13 }}>
                      <SnippetText snippet={h.snippet} />
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      ) : loading ? (
        <Spinner label="加载文稿…" />
      ) : visibleFolders.length === 0 && docs.length === 0 ? (
        <EmptyState
          icon="library"
          title={folderId ? '当前文件夹下还没有笔记' : '还没有知识文稿'}
          hint={folderId ? '可前往素材库对该文件夹内的视频生成笔记。' : '在首页或素材库选择内容并生成笔记。'}
        />
      ) : (
        <div className="stack" style={{ gap: 22 }}>
          {visibleFolders.length > 0 && (
            <section>
              <div className="finder-sec-label">
                {!folderId ? `笔记文件夹 (${visibleFolders.length})` : `合集与系列 (${visibleFolders.length})`}
              </div>
              <div className="fcard-grid">
                {visibleFolders.map((f) => {
                  const covers = (f.preview_covers || []).filter(Boolean).slice(0, 4)
                  return (
                    <button
                      key={f.id}
                      type="button"
                      className="fcard"
                      onClick={() => openFolder(f.id)}
                    >
                      {covers.length === 0 ? (
                        <div className="fcard-cover empty"><Icon name="folder" size={22} /></div>
                      ) : covers.length === 1 ? (
                        <div className="fcard-cover single"><img src={api.fileUrl(covers[0])} alt="" loading="lazy" /></div>
                      ) : (
                        <div className={'fcard-cover mosaic' + (covers.length === 2 ? ' two' : '')}>
                          {covers.map((rel, i) => <img key={`${rel}-${i}`} src={api.fileUrl(rel)} alt="" loading="lazy" />)}
                        </div>
                      )}
                      <div className="fcard-info">
                        <div className="fcard-name" title={f.name}>{f.name}</div>
                        <div className="fcard-meta tabular">
                          <span>{f.document_count} 篇笔记</span>
                          <span>· {f.source_count} 条素材</span>
                        </div>
                      </div>
                      <span className="fcard-arrow"><Icon name="chevron-right" size={15} /></span>
                    </button>
                  )
                })}
              </div>
            </section>
          )}

          {docs.length > 0 && (
            <section>
              {visibleFolders.length > 0 && (
                <div className="finder-sec-label">
                  {!folderId ? `其他笔记与综述 (${docs.length})` : `全部笔记 (${docs.length})`}
                </div>
              )}
              <div className="source-grid">
                {docs.map((d) => {
                  const md = d.markdown || ''
                  const imgCount = (md.match(/!\[[^\]]*\]\([^)]+\)/g) || []).length
                  return (
                    <article key={d.id} className="source-card">
                      <Link to={`/document/${d.id}`} className="source-body" style={{ padding: 18 }}>
                        <div className="row spread" style={{ marginBottom: 4 }}>
                          <div className="row" style={{ gap: 6 }}>
                            <span className={'badge ' + docBadgeTone(d.document_type)}>
                              {DOC_LABEL[d.document_type] || d.document_type}
                            </span>
                            {imgCount > 0 && <span className="badge ok tabular">{imgCount} 图</span>}
                          </div>
                          <span className="muted" style={{ fontSize: 12 }}>{fmtDate(d.created_at)}</span>
                        </div>
                        <div className="source-title" style={{ fontSize: 15 }}>{d.title}</div>
                        <div className="source-meta">
                          <span>{d.source_title || '多来源专题'}</span>
                        </div>
                        {d.structured_json?.summary && (
                          <p className="dim" style={{
                            fontSize: 13, margin: '4px 0 0',
                            display: '-webkit-box', WebkitLineClamp: 3, WebkitBoxOrient: 'vertical', overflow: 'hidden',
                          }}>
                            {d.structured_json.summary}
                          </p>
                        )}
                      </Link>
                      <div className="source-card-foot">
                        <span className="muted tabular" style={{ fontSize: 12 }}>
                          v{d.version} · {md.length} 字
                        </span>
                        <div className="row" style={{ gap: 4 }}>
                          <button
                            type="button"
                            className="ghost small"
                            style={{ padding: '4px 6px' }}
                            title="复制 Markdown"
                            onClick={() => quickCopy(d)}
                          >
                            <Icon name="copy" size={13} />
                          </button>
                          <button
                            type="button"
                            className="ghost small"
                            style={{ padding: '4px 6px' }}
                            title="导出离线图文 HTML"
                            onClick={() => quickExportHtml(d)}
                          >
                            <Icon name="download" size={13} />
                          </button>
                          <button
                            type="button"
                            className="icon-danger-btn"
                            title="删除文稿"
                            aria-label={`删除 ${d.title}`}
                            onClick={() => setDelDoc(d)}
                          >
                            <Icon name="trash" size={13} />
                          </button>
                          <Link to={`/document/${d.id}`} className="source-action-hint" style={{ marginLeft: 4 }}>
                            阅读 <Icon name="arrow-right" size={13} />
                          </Link>
                        </div>
                      </div>
                    </article>
                  )
                })}
              </div>
            </section>
          )}
        </div>
      )}

      {delDoc && (
        <Confirm
          title="删除知识文稿"
          message={`确定删除文稿《${delDoc.title}》及其 Markdown 文件吗？`}
          danger
          busy={deleting}
          confirmText="确认删除"
          onCancel={() => setDelDoc(null)}
          onConfirm={confirmDelete}
        />
      )}
    </div>
  )
}
