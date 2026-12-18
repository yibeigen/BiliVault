import React from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom'
import './styles/app.css'
import { ThemeProvider } from './lib/theme'
import { ToastProvider } from './lib/toast'
import { AppStateProvider } from './lib/appState'
import { AppShell } from './AppShell'
import { Dashboard } from './pages/Dashboard'
import { Inbox } from './pages/Inbox'
import { SourceDetailPage } from './pages/SourceDetail'
import { Jobs } from './pages/Jobs'
import { Library } from './pages/Library'
import { DocumentPage } from './pages/Document'
import { Topics } from './pages/Topics'
import { SettingsPage } from './pages/Settings'

const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    children: [
      { index: true, element: <Dashboard /> },
      { path: 'inbox', element: <Inbox /> },
      { path: 'source/:id', element: <SourceDetailPage /> },
      { path: 'jobs', element: <Jobs /> },
      { path: 'library', element: <Library /> },
      { path: 'document/:id', element: <DocumentPage /> },
      { path: 'topics', element: <Topics /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
])

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ThemeProvider>
      <ToastProvider>
        <AppStateProvider>
          <RouterProvider router={router} />
        </AppStateProvider>
      </ToastProvider>
    </ThemeProvider>
  </React.StrictMode>,
)
