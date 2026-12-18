import { useState } from 'react'
import { api, type CollectionResolve, type ParseResult } from '../lib/api'
import { errorMessage, fmtDate, fmtDuration } from '../lib/utils'
import { ErrorBox, Modal } from './ui'

export function BatchImportModal({ onClose, onDone }: {
  onClose: () => void
  onDone: (msg: string) => void
}) {
  const [tab, setTab] = useState<'paste' | 'file' | 'collection'>('paste')
  const [text, setText] = useState('')
  const [result, setResult] = useState<ParseResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const [collUrl, setCollUrl] = useState('')
  const [collItems, setCollItems] = useState<CollectionResolve['items']>([])
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [loadingColl, setLoadingColl] = useState(false)

  const runPaste = async () => {
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.parseUrls(text))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const runFile = async (files: FileList | null) => {
    if (!files || !files.length) return
    const f = files[0]
    const content = await f.text()
    setText(content)
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.parseUrls(content))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const loadCollection = async () => {
    setLoadingColl(true); setError(''); setCollItems([])
    try {
      const r = await api.resolveCollection(collUrl.trim())
      setCollItems(r.items)
      setPicked(new Set(r.items.filter((i) => !i.collected).map((i) => i.url)))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoadingColl(false)
    }
  }

  const importPicked = async () => {
    const urls = collItems.filter((i) => picked.has(i.url) && !i.collected).map((i) => i.url)
    if (!urls.length) { setError('请至少勾选一条未采集的视频'); return }
    setBusy(true); setError('')
    try {
      const r = await api.parseUrls(urls.join('\n'))
      setResult(r)
      onDone(`已从清单添加 ${r.created.length} 条视频。`)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const closeSafely = () => {
    if (result && result.created.length > 0) {
      onDone(`已导入 ${result.created.length} 条。`)
    } else {
      onClose()
    }
  }

  return (
    <Modal title="批量导入" onClose={closeSafely} width={720}>
      <div className="tabs">
        <button className={'tab' + (tab === 'paste' ? ' active' : '')} onClick={() => setTab('paste')}>多链接 / BV号</button>
        <button className={'tab' + (tab === 'file' ? ' active' : '')} onClick={() => setTab('file')}>TXT / CSV</button>
        <button className={'tab' + (tab === 'collection' ? ' active' : '')} onClick={() => setTab('collection')}>B站合集 / 分P / 收藏夹</button>
      </div>

      {tab !== 'collection' ? (
        <div className="stack">
          {tab === 'paste' ? (
            <textarea
              style={{ minHeight: 160 }}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="每行一个链接或裸 BV 号（如 BV1iVKY6NEFh），也可以直接粘贴包含链接的整段文字（最多 100 条）。"
            />
          ) : (
            <div>
              <div className="notice" style={{ marginBottom: 10 }}>
                选择导出的 TXT 或 CSV 文件（可包含 URL 列标题或 BV 号），会自动识别其中的链接。
              </div>
              <input type="file" accept=".txt,.csv" onChange={(e) => runFile(e.target.files)} />
              {text && (
                <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
                  已读取 {text.split('\n').length} 行
                </div>
              )}
            </div>
          )}
          {error && <ErrorBox message={error} />}
          {result && (
            <div className="card" style={{ background: 'var(--bg-soft)' }}>
              <div className="row wrap">
                <span className="badge ok">新增 {result.created.length}</span>
                <span className="badge">重复 {result.duplicates.length}</span>
                <span className="badge err">失败 {result.failed.length}</span>
                <span className="badge">共 {result.total}</span>
              </div>
              {result.failed.map((f) => (
                <div key={f.url} className="job-err">{f.url}<br />{f.error}</div>
              ))}
            </div>
          )}
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button onClick={closeSafely}>{result && result.created.length > 0 ? '关闭并刷新' : '关闭'}</button>
            {tab === 'paste' && (
              <button className={result ? '' : 'primary'} onClick={runPaste} disabled={busy || !text.trim()}>
                {busy && <span className="spinner" />} {result ? '重新导入' : '开始导入'}
              </button>
            )}
            {result && result.created.length > 0 && (
              <button className="primary" onClick={() => onDone(`已导入 ${result.created.length} 条。`)}>完成</button>
            )}
          </div>
        </div>
      ) : (
        <div className="stack">
          <div className="row">
            <input
              value={collUrl}
              onChange={(e) => setCollUrl(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && collUrl.trim()) loadCollection() }}
              placeholder="合集链接 / 多P视频链接(或BV号) / 收藏夹链接(favlist?fid=...)"
            />
            <button className="primary" onClick={loadCollection} disabled={loadingColl || !collUrl.trim()}>
              {loadingColl ? <span className="spinner" /> : '读取清单'}
            </button>
          </div>
          {error && <ErrorBox message={error} />}
          {collItems.length > 0 && (
            <>
              <div className="row wrap spread">
                <span className="dim tabular">共 {collItems.length} 条，已选 {picked.size} 条</span>
                <div className="row">
                  <button className="small" onClick={() =>
                    setPicked(new Set(collItems.filter((i) => !i.collected).map((i) => i.url)))}>
                    全选未采集
                  </button>
                  <button className="small" onClick={() => setPicked(new Set())}>取消全选</button>
                </div>
              </div>
              <div className="stack" style={{ maxHeight: 340, overflow: 'auto', gap: 6 }}>
                {collItems.map((i) => (
                  <label key={i.url} className={'pick-row' + (picked.has(i.url) ? ' selected' : '')}>
                    <input
                      type="checkbox"
                      style={{ width: 'auto', marginTop: 2 }}
                      disabled={i.collected}
                      checked={picked.has(i.url)}
                      onChange={(e) => {
                        const next = new Set(picked)
                        e.target.checked ? next.add(i.url) : next.delete(i.url)
                        setPicked(next)
                      }}
                    />
                    <div className="grow">
                      <div style={{ fontSize: 13, fontWeight: 550 }}>{i.title}</div>
                      <div className="source-meta" style={{ marginTop: 2 }}>
                        {i.duration_ms ? <span className="tabular">{fmtDuration(i.duration_ms)}</span> : null}
                        {i.published_at && <span className="meta-dot">{fmtDate(i.published_at)}</span>}
                        {i.collected && <span className="badge ok">已采集</span>}
                      </div>
                    </div>
                  </label>
                ))}
              </div>
              <div className="row" style={{ justifyContent: 'flex-end' }}>
                <button onClick={onClose}>关闭</button>
                <button className="primary" onClick={importPicked} disabled={busy || picked.size === 0}>
                  {busy && <span className="spinner" />} 导入所选（{picked.size}）
                </button>
              </div>
            </>
          )}
          {collItems.length === 0 && !loadingColl && (
            <div className="notice">
              支持 B站合集（<code>sid=...</code>）、单视频多 P 分集、以及公开收藏夹（<code>fid=...</code>）。
              想直接浏览自己账号的「稍后再看 / 收藏夹」，也可回到「工作台」一键同步。
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}
