import { useEffect } from 'react'
import {
  AlertCircle, ArrowRight, Bookmark, BookOpen, Check, CheckCircle2, ChevronDown, ChevronRight,
  Clock, Columns2, Copy, Download, ExternalLink, Eye, EyeOff, FileText, Folder, Home, Inbox,
  Info, Layers, LayoutGrid, Link2, List, ListChecks, Maximize2, Moon, Pause, Pencil, Play,
  Plus, Printer, RefreshCw, Search, Settings, SlidersHorizontal, Sparkles, Star,
  Sun, Trash2, Tv, Upload, User, X,
} from 'lucide-react'
import type { Theme } from '../lib/theme'

const ICONS = {
  home: Home,
  inbox: Inbox,
  tasks: ListChecks,
  library: BookOpen,
  layers: Layers,
  settings: Settings,
  plus: Plus,
  link: Link2,
  search: Search,
  close: X,
  download: Download,
  refresh: RefreshCw,
  trash: Trash2,
  play: Play,
  pause: Pause,
  check: Check,
  sun: Sun,
  moon: Moon,
  file: FileText,
  'arrow-right': ArrowRight,
  folder: Folder,
  grid: LayoutGrid,
  list: List,
  copy: Copy,
  bookmark: Bookmark,
  clock: Clock,
  external: ExternalLink,
  sparkles: Sparkles,
  printer: Printer,
  maximize: Maximize2,
  tv: Tv,
  'chevron-right': ChevronRight,
  'chevron-down': ChevronDown,
  upload: Upload,
  sliders: SlidersHorizontal,
  user: User,
  star: Star,
  'check-circle': CheckCircle2,
  alert: AlertCircle,
  columns: Columns2,
  eye: Eye,
  'eye-off': EyeOff,
  info: Info,
  pencil: Pencil,
} as const

export type IconName = keyof typeof ICONS

export function Icon({ name, size = 16, strokeWidth = 1.75 }: {
  name: IconName; size?: number; strokeWidth?: number
}) {
  const Cmp = ICONS[name]
  return <Cmp size={size} strokeWidth={strokeWidth} aria-hidden="true" />
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="row" style={{ color: 'var(--text-mute)' }}>
      <span className="spinner" />
      {label && <span className="dim">{label}</span>}
    </span>
  )
}

export function EmptyState({ title, hint, action, icon }: {
  title: string; hint?: string; action?: React.ReactNode; icon?: IconName
}) {
  return (
    <div className="card center empty-state" style={{ padding: '40px 28px' }}>
      {icon && (
        <div className="empty-icon">
          <Icon name={icon} size={22} />
        </div>
      )}
      <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 4 }}>{title}</div>
      {hint && <div className="dim" style={{ fontSize: 13, maxWidth: 420, margin: '0 auto' }}>{hint}</div>}
      {action && <div style={{ marginTop: 16 }}>{action}</div>}
    </div>
  )
}

export function ErrorBox({ title = '操作失败', message, onRetry }: {
  title?: string; message: string; onRetry?: () => void
}) {
  return (
    <div className="card" style={{ borderColor: 'color-mix(in srgb, var(--err) 48%, transparent)', background: 'var(--err-soft)', marginBottom: 14 }}>
      <div className="row spread" style={{ alignItems: 'flex-start' }}>
        <div className="row grow" style={{ alignItems: 'flex-start', gap: 10 }}>
          <span style={{ color: 'var(--err)', marginTop: 2, flexShrink: 0 }}>
            <Icon name="alert" size={16} />
          </span>
          <div className="grow">
            <div style={{ color: 'var(--err)', fontWeight: 600 }}>{title}</div>
            <div style={{ fontSize: 13, marginTop: 4, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
              {message}
            </div>
          </div>
        </div>
        {onRetry && <button className="small" onClick={onRetry}>重试</button>}
      </div>
    </div>
  )
}

export function Modal({ title, onClose, children, width = 560 }: {
  title: string; onClose: () => void; children: React.ReactNode; width?: number
}) {
  useEffect(() => {
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = prevOverflow
      window.removeEventListener('keydown', onKey)
    }
  }, [onClose])

  return (
    <div className="modal-backdrop fade-in" onMouseDown={(e) => {
      if (e.target === e.currentTarget) onClose()
    }}>
      <div className="modal" style={{ maxWidth: width }} role="dialog" aria-modal="true" aria-label={title}>
        <div className="row spread" style={{ marginBottom: 14 }}>
          <h3 style={{ margin: 0, fontSize: 16, fontWeight: 650 }}>{title}</h3>
          <button className="ghost small" onClick={onClose} aria-label="关闭"><Icon name="close" /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

export function Lightbox({
  src,
  caption,
  action,
  onClose,
}: {
  src: string
  caption?: string
  action?: React.ReactNode
  onClose: () => void
}) {
  useEffect(() => {
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = prevOverflow
      window.removeEventListener('keydown', onKey)
    }
  }, [onClose])

  return (
    <div className="lightbox-backdrop fade-in" onMouseDown={(e) => {
      if (e.target === e.currentTarget) onClose()
    }}>
      <div className="lightbox-card">
        <button type="button" className="lightbox-close" onClick={onClose} aria-label="关闭预览">
          <Icon name="close" size={18} />
        </button>
        <img src={src} alt={caption || ''} className="lightbox-img" />
        {(caption || action) && (
          <div className="lightbox-foot">
            <div className="lightbox-cap">{caption}</div>
            {action}
          </div>
        )}
      </div>
    </div>
  )
}

export function Checkbox({ checked, onChange, label, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; label?: React.ReactNode; disabled?: boolean
}) {
  return (
    <label className="row" style={{ margin: 0, cursor: disabled ? 'not-allowed' : 'pointer', fontSize: 13 }}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        style={{ width: 'auto' }}
      />
      {label}
    </label>
  )
}

export function Confirm({ title, message, confirmText = '确认', danger = false,
  busy = false, onConfirm, onCancel, children }: {
  title: string; message?: string; confirmText?: string; danger?: boolean; busy?: boolean
  onConfirm: () => void; onCancel: () => void; children?: React.ReactNode
}) {
  return (
    <Modal title={title} onClose={onCancel} width={440}>
      {message && <p className="dim" style={{ marginTop: 0 }}>{message}</p>}
      {children}
      <div className="row" style={{ justifyContent: 'flex-end', marginTop: 18 }}>
        <button onClick={onCancel} disabled={busy}>取消</button>
        <button className={danger ? 'danger' : 'primary'} onClick={onConfirm} disabled={busy}>
          {busy && <span className="spinner" />} {confirmText}
        </button>
      </div>
    </Modal>
  )
}

/** 时间戳展示：可点击时返回 onSeek。 */
export function Timestamp({ ms, onSeek }: { ms: number; onSeek?: (ms: number) => void }) {
  const s = Math.floor(ms / 1000)
  const label = s >= 3600
    ? `${String(Math.floor(s / 3600)).padStart(2, '0')}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
    : `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
  return (
    <button
      type="button"
      className={onSeek ? 'ts-pill' : 'badge mono'}
      onClick={() => onSeek?.(ms)}
      title="点击定位到该时间点"
    >
      <Icon name="play" size={10} strokeWidth={2.4} />
      {label}
    </button>
  )
}

/** 主题切换按钮。 */
export function ThemeToggle({ theme, setTheme }: { theme: Theme; setTheme: (t: Theme) => void }) {
  return (
    <button
      className="ghost small"
      title={theme === 'dark' ? '切换浅色主题' : '切换深色主题'}
      aria-label={theme === 'dark' ? '切换浅色主题' : '切换深色主题'}
      onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
    >
      <Icon name={theme === 'dark' ? 'sun' : 'moon'} />
    </button>
  )
}
