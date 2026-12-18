import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { errorMessage } from '../lib/utils'
import { ErrorBox, Modal, Spinner } from './ui'

export function BilibiliQrModal({
  onClose,
  onSuccess,
}: {
  onClose: () => void
  onSuccess: () => void | Promise<void>
}) {
  const [qrImg, setQrImg] = useState('')
  const [qrUrl, setQrUrl] = useState('')
  const [statusText, setStatusText] = useState('正在生成登录二维码…')
  const [statusKind, setStatusKind] = useState<'waiting' | 'scanned' | 'expired' | 'confirmed'>('waiting')
  const [error, setError] = useState('')
  const timerRef = useRef<number | null>(null)
  const aliveRef = useRef(true)
  const runIdRef = useRef(0)
  const onSuccessRef = useRef(onSuccess)
  onSuccessRef.current = onSuccess

  const start = useCallback(async () => {
    const runId = ++runIdRef.current
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current)
      timerRef.current = null
    }
    setError('')
    setStatusKind('waiting')
    setStatusText('正在生成登录二维码…')
    try {
      const r = await api.biliQrStart()
      if (!aliveRef.current || runIdRef.current !== runId) return
      setQrImg(r.qr_image)
      setQrUrl(r.url)
      setStatusText('请使用手机 B站 App 扫描下方二维码')

      const poll = async () => {
        if (!aliveRef.current || runIdRef.current !== runId) return
        try {
          const p = await api.biliQrPoll(r.qrcode_key)
          if (!aliveRef.current || runIdRef.current !== runId) return
          setStatusKind(p.status)
          setStatusText(p.message)
          if (p.status === 'confirmed') {
            await onSuccessRef.current()
            return
          }
          if (p.status === 'expired') {
            return
          }
          timerRef.current = window.setTimeout(poll, 2000)
        } catch (e) {
          if (!aliveRef.current || runIdRef.current !== runId) return
          setError(errorMessage(e))
        }
      }
      timerRef.current = window.setTimeout(poll, 2000)
    } catch (e) {
      if (!aliveRef.current || runIdRef.current !== runId) return
      setError(errorMessage(e))
    }
  }, [])

  useEffect(() => {
    aliveRef.current = true
    start()
    return () => {
      aliveRef.current = false
      runIdRef.current += 1
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current)
        timerRef.current = null
      }
    }
  }, [start])

  return (
    <Modal title="B站扫码登录" onClose={onClose} width={420}>
      <div className="stack center" style={{ alignItems: 'center' }}>
        <p className="dim" style={{ margin: 0, fontSize: 13 }}>
          登录态仅保存在本地 SQLite，用于读取官方 AI 字幕、UP 主投稿清单、稍后再看与个人收藏夹。
        </p>
        <div className="row" style={{ gap: 6, fontSize: 11.5 }}>
          <span className={'badge ' + (statusKind === 'waiting' ? 'bili' : 'ok')}>1. 手机扫码</span>
          <span className="muted">→</span>
          <span className={'badge ' + (statusKind === 'scanned' ? 'warn' : statusKind === 'confirmed' ? 'ok' : 'muted')}>2. App 确认</span>
          <span className="muted">→</span>
          <span className={'badge ' + (statusKind === 'confirmed' ? 'ok' : 'muted')}>3. 自动保存</span>
        </div>
        {qrImg ? (
          <div style={{ background: '#fff', padding: 14, borderRadius: 14, boxShadow: 'var(--shadow-sm)' }}>
            <img src={qrImg} alt="B站登录二维码" style={{ width: 204, height: 204, display: 'block' }} />
          </div>
        ) : qrUrl ? (
          <div className="notice mono" style={{ wordBreak: 'break-all' }}>{qrUrl}</div>
        ) : (
          <Spinner label="生成中…" />
        )}
        <div className={'badge ' + (statusKind === 'scanned' ? 'warn' : statusKind === 'expired' ? 'err' : statusKind === 'confirmed' ? 'ok' : 'busy')}>
          {statusText}
        </div>
        {error && <ErrorBox message={error} />}
        <div className="row">
          {statusKind === 'expired' && (
            <button className="primary small" onClick={start}>刷新二维码</button>
          )}
          <button className="small" onClick={onClose}>关闭</button>
        </div>
      </div>
    </Modal>
  )
}
