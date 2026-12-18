import { Link } from 'react-router-dom'
import { api, type Source } from '../lib/api'
import { DOC_SHORT, STATUS_LABEL, TYPE_LABEL, fmtDuration, platformLabel, statusClass } from '../lib/utils'
import { Icon } from './ui'

const ICON_BY_TYPE: Record<string, 'play' | 'file' | 'link' | 'layers'> = {
  video: 'play',
  audio: 'play',
  article: 'link',
  document: 'file',
  image: 'file',
}

export function SourceThumb({ source, small = false }: { source: Source; small?: boolean }) {
  const url = api.fileUrl(source.cover_relpath)
  const dur = fmtDuration(source.duration_ms)
  const typeText = TYPE_LABEL[source.source_type] || source.source_type
  const kindCls = `kind-${source.source_type || 'article'}`

  if (small) {
    return (
      <div style={{ width: 78, height: 46, flexShrink: 0, borderRadius: 7, overflow: 'hidden', border: '1px solid var(--border)' }}>
        <div className={`source-thumb ${kindCls}`} style={{ height: '100%', aspectRatio: 'auto', borderBottom: 'none' }}>
          {url
            ? <img src={url} alt="" loading="lazy"
                   onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = 'none' }} />
            : <Icon name={ICON_BY_TYPE[source.source_type] || 'file'} size={18} />}
        </div>
      </div>
    )
  }

  return (
    <div className={`source-thumb ${kindCls}`}>
      {url
        ? <img src={url} alt={source.title} loading="lazy"
               onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = 'none' }} />
        : <Icon name={ICON_BY_TYPE[source.source_type] || 'file'} size={30} />}
      <span className="thumb-type">{dur ? `${typeText} · ${dur}` : typeText}</span>
    </div>
  )
}

export function SourceCard({ source, selected, onSelect, selectable, onDelete }: {
  source: Source
  selected?: boolean
  onSelect?: (v: boolean) => void
  selectable?: boolean
  onDelete?: () => void
}) {
  const dur = fmtDuration(source.duration_ms)
  const failed = source.status === 'parse_failed' || Boolean(source.parse_error)

  return (
    <article className={'source-card' + (selected ? ' selected' : '')}>
      {selectable && (
        <button
          type="button"
          className={'card-check-btn' + (selected ? ' checked' : '')}
          aria-label={`选择 ${source.title}`}
          aria-pressed={!!selected}
          onClick={(e) => { e.preventDefault(); e.stopPropagation(); onSelect?.(!selected) }}
        >
          {selected && <Icon name="check" size={14} strokeWidth={2.5} />}
        </button>
      )}
      {onDelete && (
        <button
          type="button"
          className="small card-overlay-btn"
          title="删除"
          aria-label={`删除 ${source.title}`}
          onClick={(e) => { e.preventDefault(); e.stopPropagation(); onDelete() }}
        >
          <Icon name="trash" size={14} />
        </button>
      )}
      <Link to={`/source/${source.id}`}>
        <SourceThumb source={source} />
      </Link>
      <div className="source-body">
        <Link to={`/source/${source.id}`} className="source-title" title={source.title}>
          {source.title}
        </Link>
        <div className="source-meta">
          <span className={source.platform === 'bilibili' ? 'badge bili' : ''}>
            {platformLabel(source.platform)}
          </span>
          {source.author && <span className="meta-dot">{source.author}</span>}
          {dur && <span className="meta-dot tabular">{dur}</span>}
        </div>
        <div className="row wrap" style={{ gap: 6 }}>
          <span className={'badge ' + statusClass(source.status)}>
            {STATUS_LABEL[source.status] || source.status}
          </span>
          <span className="badge tabular">{source.segment_count} 段</span>
          {source.folder?.creator_name && (
            <span
              className="badge folder-mini-badge"
              title={`${source.folder.creator_name} / ${source.folder.group_name}`}
            >
              <Icon name="folder" size={11} />
              {source.folder.creator_name} / {source.folder.group_name}
            </span>
          )}
        </div>
        {source.parse_error && (
          <div className="source-error-line" title={source.parse_error}>
            {source.parse_error}
          </div>
        )}
      </div>
      <Link to={`/source/${source.id}`} className="source-card-foot">
        <div className="source-doc-pills">
          {source.documents.length > 0 ? (
            source.documents.map((d) => (
              <span key={d.id} className="doc-mini-pill" title={d.title}>
                {DOC_SHORT[d.document_type] || d.document_type}
              </span>
            ))
          ) : (
            <span className="muted" style={{ fontSize: 11.5 }}>
              {failed ? '需处理解析错误' : '尚未生成文稿'}
            </span>
          )}
        </div>
        <span className="source-action-hint">
          {failed ? '去处理' : '查看'} <Icon name="arrow-right" size={13} />
        </span>
      </Link>
    </article>
  )
}
