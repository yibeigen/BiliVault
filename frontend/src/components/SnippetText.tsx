/**
 * 安全渲染带 <mark>...</mark> 标记的检索片段，绝不使用 dangerouslySetInnerHTML。
 */
export function SnippetText({ snippet }: { snippet: string }) {
  const parts = (snippet || '').split(/(<mark>.*?<\/mark>)/gi)
  return (
    <span>
      {parts.map((part, idx) => {
        if (part.toLowerCase().startsWith('<mark>') && part.toLowerCase().endsWith('</mark>')) {
          return <mark key={idx}>{part.slice(6, -7)}</mark>
        }
        return <span key={idx}>{part}</span>
      })}
    </span>
  )
}
