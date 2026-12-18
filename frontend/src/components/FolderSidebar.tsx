import { useEffect, useState } from 'react'
import type { FolderNode, FolderTreeResponse } from '../lib/api'
import { Icon } from './ui'

export interface ActiveFolderInfo {
  id: string
  node: FolderNode
  parent?: FolderNode
  pathLabel: string
  fullDiskPath: string | null
}

export function findActiveFolder(
  tree: FolderTreeResponse | null,
  activeId: string,
): ActiveFolderInfo | null {
  if (!tree || !activeId || activeId === '__ungrouped__') return null
  const sep = tree.knowledge_creators_root.includes('\\') ? '\\' : '/'
  const toFullPath = (rel: string | null): string | null => {
    if (!rel) return null
    const tail = rel.replace(/^knowledge\/creators\/?/, '')
    if (!tail) return tree.knowledge_creators_root
    return `${tree.knowledge_creators_root}${sep}${tail.replace(/\//g, sep)}`
  }
  for (const c of tree.creators) {
    if (c.id === activeId) {
      return { id: c.id, node: c, pathLabel: c.name, fullDiskPath: toFullPath(c.disk_relpath) }
    }
    for (const child of c.children || []) {
      if (child.id === activeId) {
        return {
          id: child.id,
          node: child,
          parent: c,
          pathLabel: `${c.name} / ${child.name}`,
          fullDiskPath: toFullPath(child.disk_relpath),
        }
      }
    }
  }
  for (const g of tree.custom_groups) {
    if (g.id === activeId) {
      return { id: g.id, node: g, pathLabel: g.name, fullDiskPath: null }
    }
  }
  return null
}

export function FolderSidebar({
  tree,
  activeId,
  mode,
  onSelect,
}: {
  tree: FolderTreeResponse | null
  activeId: string
  mode: 'sources' | 'documents'
  onSelect: (folderId: string) => void
}) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())

  // 若当前选中的是某个子文件夹，确保其父博主节点自动展开
  useEffect(() => {
    if (!tree || !activeId) return
    for (const c of tree.creators) {
      if ((c.children || []).some((ch) => ch.id === activeId)) {
        setCollapsed((prev) => {
          if (!prev.has(c.id)) return prev
          const next = new Set(prev)
          next.delete(c.id)
          return next
        })
      }
    }
  }, [tree, activeId])

  if (!tree) return null

  const hasFolders = tree.creators.length > 0 || tree.custom_groups.length > 0
  if (!hasFolders) return null

  const toggleExpand = (id: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const countOf = (n: FolderNode) => (mode === 'sources' ? n.source_count : n.document_count)
  const totalCount = mode === 'sources' ? tree.total_sources : tree.total_documents
  const ungroupedCount = mode === 'sources' ? tree.ungrouped_source_count : tree.ungrouped_document_count

  return (
    <aside className="card folder-sidebar" aria-label="文件夹目录">
      <div className="folder-sidebar-head">
        <span className="folder-sidebar-title">目录导航</span>
      </div>

      <div className="folder-tree-list">
        <button
          type="button"
          className={'folder-tree-item' + (activeId === '' ? ' active' : '')}
          onClick={() => onSelect('')}
        >
          <Icon name={mode === 'sources' ? 'inbox' : 'library'} size={14} />
          <span className="folder-tree-name">{mode === 'sources' ? '全部素材' : '全部笔记'}</span>
          <span className="folder-tree-count tabular">{totalCount}</span>
        </button>

        {ungroupedCount > 0 && (
          <button
            type="button"
            className={'folder-tree-item' + (activeId === '__ungrouped__' ? ' active' : '')}
            onClick={() => onSelect('__ungrouped__')}
          >
            <Icon name="file" size={14} />
            <span className="folder-tree-name">未分组</span>
            <span className="folder-tree-count tabular">{ungroupedCount}</span>
          </button>
        )}

        {tree.creators.length > 0 && (
          <>
            <div className="folder-tree-section">博主文件夹 ({tree.creators.length})</div>
            {tree.creators.map((c) => {
              const isCollapsed = collapsed.has(c.id)
              const kids = c.children || []
              return (
                <div key={c.id} className="folder-tree-branch">
                  <div className={'folder-tree-row' + (activeId === c.id ? ' active' : '')}>
                    <button
                      type="button"
                      className="folder-expand-btn"
                      aria-label={isCollapsed ? `展开 ${c.name}` : `收起 ${c.name}`}
                      onClick={() => toggleExpand(c.id)}
                    >
                      <Icon name={isCollapsed ? 'chevron-right' : 'chevron-down'} size={13} />
                    </button>
                    <button
                      type="button"
                      className="folder-tree-main-btn"
                      onClick={() => onSelect(c.id)}
                      title={c.name}
                    >
                      <Icon name="folder" size={14} />
                      <span className="folder-tree-name">{c.name}</span>
                      <span className="folder-tree-count tabular">{countOf(c)}</span>
                    </button>
                  </div>

                  {!isCollapsed && kids.length > 0 && (
                    <div className="folder-tree-children">
                      {kids.map((ch) => (
                        <button
                          key={ch.id}
                          type="button"
                          className={'folder-tree-item is-child' + (activeId === ch.id ? ' active' : '')}
                          onClick={() => onSelect(ch.id)}
                          title={`${c.name} / ${ch.name}`}
                        >
                          <Icon
                            name={ch.kind === 'series' ? 'layers' : ch.kind === 'uncategorized' ? 'file' : 'folder'}
                            size={13}
                          />
                          <span className="folder-tree-name">{ch.name}</span>
                          <span className="folder-tree-count tabular">{countOf(ch)}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
          </>
        )}

        {tree.custom_groups.length > 0 && (
          <>
            <div className="folder-tree-section">自定义分组 ({tree.custom_groups.length})</div>
            {tree.custom_groups.map((g) => (
              <button
                key={g.id}
                type="button"
                className={'folder-tree-item' + (activeId === g.id ? ' active' : '')}
                onClick={() => onSelect(g.id)}
                title={g.name}
              >
                <Icon name="layers" size={14} />
                <span className="folder-tree-name">{g.name}</span>
                <span className="folder-tree-count tabular">{countOf(g)}</span>
              </button>
            ))}
          </>
        )}
      </div>
    </aside>
  )
}
