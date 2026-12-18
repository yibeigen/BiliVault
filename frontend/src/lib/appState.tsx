import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api } from './api'

interface AppStateContextValue {
  inboxCount: number
  activeJobsCount: number
  workerDown: boolean
  refreshCounts: () => Promise<void>
}

const AppStateContext = createContext<AppStateContextValue>({
  inboxCount: 0,
  activeJobsCount: 0,
  workerDown: false,
  refreshCounts: async () => {},
})

export function AppStateProvider({ children }: { children: React.ReactNode }) {
  const [inboxCount, setInboxCount] = useState(0)
  const [activeJobsCount, setActiveJobsCount] = useState(0)
  const [workerDown, setWorkerDown] = useState(false)

  const refreshCounts = useCallback(async () => {
    try {
      const s = await api.stats()
      setInboxCount(s.total_sources)
      setActiveJobsCount(s.active_jobs)
      setWorkerDown(false)
    } catch {
      setWorkerDown(true)
    }
  }, [])

  useEffect(() => {
    refreshCounts()
    const intervalMs = activeJobsCount > 0 || workerDown ? 3500 : 12000
    const id = window.setInterval(refreshCounts, intervalMs)
    return () => window.clearInterval(id)
  }, [refreshCounts, activeJobsCount, workerDown])

  return (
    <AppStateContext.Provider value={{ inboxCount, activeJobsCount, workerDown, refreshCounts }}>
      {children}
    </AppStateContext.Provider>
  )
}

export function useAppState() {
  return useContext(AppStateContext)
}
