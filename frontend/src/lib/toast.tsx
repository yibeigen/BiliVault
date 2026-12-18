import { createContext, useCallback, useContext, useState } from 'react'
import { CheckCircle2, AlertCircle, Info, X } from 'lucide-react'

type ToastKind = 'ok' | 'err' | 'info'

interface ToastItem {
  id: number
  kind: ToastKind
  message: string
}

interface ToastContextValue {
  toast: (message: string, kind?: ToastKind) => void
}

const ToastContext = createContext<ToastContextValue>({ toast: () => {} })

let nextToastId = 1

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((x) => x.id !== id))
  }, [])

  const toast = useCallback((message: string, kind: ToastKind = 'info') => {
    const id = nextToastId++
    setItems((prev) => [...prev.slice(-3), { id, kind, message }])
    window.setTimeout(() => dismiss(id), 3800)
  }, [dismiss])

  return (
    <ToastContext.Provider value={{ toast }}>
      {children}
      {items.length > 0 && (
        <div className="toast-stack" role="status" aria-live="polite">
          {items.map((t) => (
            <div key={t.id} className={`toast fade-in ${t.kind}`}>
              {t.kind === 'ok' && <CheckCircle2 size={16} color="var(--ok)" />}
              {t.kind === 'err' && <AlertCircle size={16} color="var(--err)" />}
              {t.kind === 'info' && <Info size={16} color="var(--accent)" />}
              <span className="grow">{t.message}</span>
              <button className="ghost small" style={{ padding: 2 }} onClick={() => dismiss(t.id)} aria-label="关闭">
                <X size={14} />
              </button>
            </div>
          ))}
        </div>
      )}
    </ToastContext.Provider>
  )
}

export function useToast() {
  return useContext(ToastContext)
}
