import { useEffect, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { api, type SearchHit } from './lib/api'
import { useAppState } from './lib/appState'
import { useTheme } from './lib/theme'
import { DOC_LABEL } from './lib/utils'
import { ErrorBoundary } from './components/ErrorBoundary'
import { SnippetText } from './components/SnippetText'
import { Icon, Modal, Spinner, ThemeToggle } from './components/ui'

const NAV = [
  { to: '/', label: '首页', icon: 'home' as const, exact: true },
  { to: '/inbox', label: '素材库', icon: 'inbox' as const },
  { to: '/jobs', label: '任务进度', icon: 'tasks' as const },
  { to: '/library', label: '我的笔记', icon: 'library' as const },
  { to: '/topics', label: '合并总结', icon: 'layers' as const },
  { to: '/settings', label: '设置', icon: 'settings' as const },
]

export function AppShell() {
  const { theme, setTheme } = useTheme()
  const { inboxCount, activeJobsCount, workerDown } = useAppState()
  const [cmdOpen, setCmdOpen] = useState(false)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setCmdOpen((v) => !v)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-logo" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 5h16l-6.5 7.5V19l-3-1.5v-5L4 5z" />
              <circle cx="18.5" cy="17.5" r="2" fill="currentColor" stroke="none" />
            </svg>
          </div>
          <div>
            <div className="brand-name">BiliVault</div>
            <div className="brand-sub">B站知识库 · AI 图文笔记</div>
          </div>
        </div>

        <button
          type="button"
          className="quick-search-trigger"
          onClick={() => setCmdOpen(true)}
          title="全局全文检索 (Ctrl+K)"
        >
          <span className="row" style={{ gap: 7 }}>
            <Icon name="search" size={14} />
            <span className="quick-search-label">全局检索…</span>
          </span>
          <span className="kbd">Ctrl K</span>
        </button>

        <nav className="nav">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.exact}
              title={item.label}
              className={({ isActive }) => 'nav-item' + (isActive ? ' active' : '')}
            >
              <Icon name={item.icon} />
              <span>{item.label}</span>
              {item.to === '/inbox' && inboxCount > 0 && <em className="nav-count">{inboxCount}</em>}
              {item.to === '/jobs' && activeJobsCount > 0 && <em className="nav-count">{activeJobsCount}</em>}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="row spread">
            <ThemeToggle theme={theme} setTheme={setTheme} />
            <span className="status-pill" title={workerDown ? 'Worker 未连接' : 'Worker 已连接'}>
              <i className={'status-dot ' + (workerDown ? 'err' : 'ok')} />
              <span className="status-pill-text">{workerDown ? '离线' : '在线'}</span>
            </span>
          </div>
        </div>
      </aside>
      <main className="main">
        {workerDown && (
          <div className="card fade-in" style={{
            borderColor: 'var(--err)', background: 'var(--err-soft)', marginBottom: 16,
          }}>
            <strong style={{ color: 'var(--err)' }}>本地 Worker 未连接</strong>
            <div className="dim" style={{ fontSize: 13, marginTop: 4 }}>
              请先启动后端：在项目根目录运行 <code>scripts\start-dev.bat</code>，
              或手动执行 <code>py -3 -m app</code>（worker 目录下）。
            </div>
          </div>
        )}
        <ErrorBoundary>
          <Outlet />
        </ErrorBoundary>
      </main>
      {cmdOpen && <GlobalSearchModal onClose={() => setCmdOpen(false)} />}
    </div>
  )
}

function GlobalSearchModal({ onClose }: { onClose: () => void }) {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<SearchHit[]>([])
  const [searching, setSearching] = useState(false)
  const [searched, setSearched] = useState(false)

  useEffect(() => {
    const trimmed = q.trim()
    if (!trimmed) {
      setHits([])
      setSearched(false)
      return
    }
    let alive = true
    const t = window.setTimeout(async () => {
      setSearching(true)
      try {
        const r = await api.search(trimmed)
        if (alive) {
          setHits(r.items)
          setSearched(true)
        }
      } catch {
        if (alive) setHits([])
      } finally {
        if (alive) setSearching(false)
      }
    }, 240)
    return () => { alive = false; window.clearTimeout(t) }
  }, [q])

  const openHit = (h: SearchHit) => {
    const to = h.kind === 'document' ? `/document/${h.id}`
      : h.kind === 'source' ? `/source/${h.id}` : `/source/${h.source_id}`
    onClose()
    nav(to)
  }

  return (
    <Modal title="全局知识检索" onClose={onClose} width={640}>
      <div className="stack">
        <div className="row">
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="输入关键词检索所有视频标题、字幕段落与知识文稿…"
          />
        </div>
        {searching && <Spinner label="检索中…" />}
        {!searching && searched && hits.length === 0 && (
          <div className="notice center">未命中与「{q.trim()}」相关的内容，试试更短的关键词。</div>
        )}
        {hits.length > 0 && (
          <div className="stack" style={{ maxHeight: 400, overflowY: 'auto', gap: 8 }}>
            {hits.slice(0, 20).map((h, idx) => (
              <div
                key={`${h.kind}-${h.id || h.source_id || 'x'}-${idx}`}
                className="pick-row"
                onClick={() => openHit(h)}
              >
                <div className="grow" style={{ minWidth: 0 }}>
                  <div className="row spread" style={{ gap: 8 }}>
                    <strong style={{ fontSize: 13.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {h.title}
                    </strong>
                    <span className="badge">
                      {h.kind === 'document' ? (DOC_LABEL[h.document_type || ''] || '文稿')
                        : h.kind === 'source' ? '内容' : '原段落'}
                    </span>
                  </div>
                  <div className="dim" style={{ fontSize: 12.5, marginTop: 4 }}>
                    <SnippetText snippet={h.snippet} />
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
        {!q.trim() && (
          <div className="muted" style={{ fontSize: 12 }}>
            提示：随时按 <span className="kbd">Ctrl K</span> 唤起全局检索，支持中文关键词定位到具体文稿或视频原文段落。
          </div>
        )}
      </div>
    </Modal>
  )
}
