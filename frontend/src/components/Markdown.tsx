import React, { useMemo, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api } from '../lib/api'
import { Icon, Lightbox } from './ui'

const TS_RE = /(⏱\s*\d{1,2}:\d{2}(?::\d{2})?|\[\d{1,2}:\d{2}(?::\d{2})?\])/g

export interface TocItem {
  id: string
  level: 2 | 3
  text: string
}

/** 从 Markdown 源码提取二级/三级目录大纲，与渲染器使用相同稳定 slug 索引。 */
export function extractToc(markdown: string): TocItem[] {
  const items: TocItem[] = []
  let idx = 0
  let inCode = false
  for (const raw of (markdown || '').split(/\r?\n/)) {
    const line = raw.trim()
    if (line.startsWith('```')) {
      inCode = !inCode
      continue
    }
    if (inCode) continue
    if (line.startsWith('## ')) {
      items.push({ id: `md-h-${idx++}`, level: 2, text: line.slice(3).trim() })
    } else if (line.startsWith('### ')) {
      items.push({ id: `md-h-${idx++}`, level: 3, text: line.slice(4).trim() })
    }
  }
  return items
}

function renderTextWithTimestamps(
  text: string,
  onTimestamp?: (label: string) => void,
): React.ReactNode {
  if (!onTimestamp) return text
  const parts = text.split(TS_RE)
  if (parts.length === 1) return text
  return parts.map((part, idx) => {
    const m = /^(?:⏱\s*|\[)(\d{1,2}:\d{2}(?::\d{2})?)\]?$/.exec(part)
    if (!m) return part
    const label = m[1]
    return (
      <button
        key={idx}
        type="button"
        className="ts-pill"
        style={{ margin: '0 2px', verticalAlign: 'baseline' }}
        onClick={() => onTimestamp(label)}
        title={`跳转到 ${label}`}
      >
        <Icon name="play" size={9} strokeWidth={2.5} />
        {label}
      </button>
    )
  })
}

function mapChildrenWithTs(
  children: React.ReactNode,
  onTimestamp?: (label: string) => void,
): React.ReactNode {
  if (!onTimestamp) return children
  return React.Children.map(children, (child) =>
    typeof child === 'string' ? renderTextWithTimestamps(child, onTimestamp) : child,
  )
}

export function Markdown({ content, onTimestamp }: {
  content: string
  onTimestamp?: (label: string) => void
}) {
  const [zoomImg, setZoomImg] = useState<{ src: string; alt: string } | null>(null)

  const headingCounter = { current: 0 }

  const components = useMemo(() => ({
    a: ({ href, children }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => {
      const safeHref = href && /^(https?:|\/kd-file\/|#)/i.test(href) ? href : undefined
      return (
        <a href={safeHref} target={safeHref?.startsWith('#') ? undefined : '_blank'} rel="noreferrer noopener">
          {children}
        </a>
      )
    },
    img: ({ src, alt }: React.ImgHTMLAttributes<HTMLImageElement>) => {
      const resolved = src?.startsWith('/kd-file/') ? api.fileUrl(src.slice('/kd-file/'.length)) : src
      return (
        <img
          src={resolved}
          alt={alt || ''}
          loading="lazy"
          title="点击查看大图"
          onClick={() => { if (resolved) setZoomImg({ src: resolved, alt: alt || '' }) }}
        />
      )
    },
    h2: ({ children }: { children?: React.ReactNode }) => {
      const id = `md-h-${headingCounter.current++}`
      return <h2 id={id}>{children}</h2>
    },
    h3: ({ children }: { children?: React.ReactNode }) => {
      const id = `md-h-${headingCounter.current++}`
      return <h3 id={id}>{children}</h3>
    },
    p: ({ children }: { children?: React.ReactNode }) => (
      <p>{mapChildrenWithTs(children, onTimestamp)}</p>
    ),
    li: ({ children }: { children?: React.ReactNode }) => (
      <li>{mapChildrenWithTs(children, onTimestamp)}</li>
    ),
    blockquote: ({ children }: { children?: React.ReactNode }) => (
      <blockquote>{mapChildrenWithTs(children, onTimestamp)}</blockquote>
    ),
    strong: ({ children }: { children?: React.ReactNode }) => (
      <strong>{mapChildrenWithTs(children, onTimestamp)}</strong>
    ),
  }), [onTimestamp, content])

  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {content || ''}
      </ReactMarkdown>
      {zoomImg && (
        <Lightbox
          src={zoomImg.src}
          caption={zoomImg.alt}
          onClose={() => setZoomImg(null)}
        />
      )}
    </div>
  )
}
