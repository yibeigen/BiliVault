import React from 'react'

interface State {
  hasError: boolean
  message: string
}

export class ErrorBoundary extends React.Component<{ children: React.ReactNode }, State> {
  state: State = { hasError: false, message: '' }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error?.message || '页面渲染出现意外错误' }
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="card" style={{ margin: 24, borderColor: 'var(--err)', background: 'var(--err-soft)' }}>
          <h3 style={{ margin: '0 0 8px', color: 'var(--err)' }}>页面渲染遇到错误</h3>
          <p className="dim" style={{ margin: '0 0 14px', fontSize: 13 }}>{this.state.message}</p>
          <button className="primary" onClick={() => this.setState({ hasError: false, message: '' })}>
            尝试恢复
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
