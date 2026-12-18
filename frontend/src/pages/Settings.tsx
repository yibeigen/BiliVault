import { useCallback, useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api, type BiliAccount, type Health, type LlmModelProfile, type LlmProfilesResponse } from '../lib/api'
import { useTheme } from '../lib/theme'
import { useToast } from '../lib/toast'
import { errorMessage, fmtBytes } from '../lib/utils'
import { BilibiliQrModal } from '../components/BilibiliQrModal'
import { CustomModelModal } from '../components/CustomModelModal'
import { Checkbox, Confirm, ErrorBox, Icon, type IconName, Spinner } from '../components/ui'

type SettingsMap = Record<string, string>
type TabKey = 'models' | 'media' | 'general' | 'advanced'

const ASR_PRESETS = [
  { label: '硅基流动 SenseVoiceSmall（极速中文）', base: 'https://api.siliconflow.cn/v1', model: 'FunAudioLLM/SenseVoiceSmall' },
  { label: 'Groq Whisper（极速）', base: 'https://api.groq.com/openai/v1', model: 'whisper-large-v3-turbo' },
  { label: 'OpenAI Whisper', base: 'https://api.openai.com/v1', model: 'whisper-1' },
]

const FORMAT_TAG: Record<string, string> = {
  openai: 'OpenAI Chat',
  openai_responses: 'OpenAI Responses',
  anthropic: 'Anthropic Messages',
}

const TABS: { key: TabKey; label: string; icon: IconName }[] = [
  { key: 'models', label: 'AI 总结模型', icon: 'sparkles' },
  { key: 'media', label: 'B站与媒体转写', icon: 'tv' },
  { key: 'general', label: '外观与存储', icon: 'sun' },
  { key: 'advanced', label: '高级与连接', icon: 'sliders' },
]

function tabFromHash(hash: string): TabKey {
  if (hash === '#sec-bilibili' || hash === '#sec-asr' || hash === '#sec-perf') return 'media'
  if (hash === '#sec-appearance' || hash === '#sec-storage') return 'general'
  if (hash === '#sec-dev') return 'advanced'
  return 'models'
}

export function SettingsPage() {
  const { hash } = useLocation()
  const { theme, setTheme } = useTheme()
  const { toast } = useToast()

  const [tab, setTab] = useState<TabKey>(() => tabFromHash(hash))
  const [values, setValues] = useState<SettingsMap | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [profiles, setProfiles] = useState<LlmProfilesResponse | null>(null)
  const [modelModalOpen, setModelModalOpen] = useState(false)
  const [editingProfile, setEditingProfile] = useState<LlmModelProfile | null>(null)
  const [delProfile, setDelProfile] = useState<LlmModelProfile | null>(null)

  const [biliAcct, setBiliAcct] = useState<BiliAccount | null>(null)
  const [checkingBili, setCheckingBili] = useState(false)
  const [storage, setStorage] = useState<{ root: string; used_bytes: number; free_bytes: number | null } | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [dirty, setDirty] = useState(false)

  const [editingCookie, setEditingCookie] = useState(false)
  const [newCookie, setNewCookie] = useState('')
  const [clearCookie, setClearCookie] = useState(false)

  const [editingAsrKey, setEditingAsrKey] = useState(false)
  const [newAsrKey, setNewAsrKey] = useState('')
  const [clearAsrKey, setClearAsrKey] = useState(false)

  const [qrOpen, setQrOpen] = useState(false)
  const [workerUrlDraft, setWorkerUrlDraft] = useState(() => localStorage.getItem('kd_api_base') || '')

  useEffect(() => {
    if (hash) setTab(tabFromHash(hash))
  }, [hash])

  const verifyBili = useCallback(async (showToast = false) => {
    setCheckingBili(true)
    try {
      const acct = await api.biliMe()
      setBiliAcct(acct)
      if (showToast) {
        if (acct.logged_in) toast(`B站登录有效：${acct.uname || acct.mid}`, 'ok')
        else toast(acct.error || '当前未登录或 Cookie 已过期', 'err')
      }
    } catch (e) {
      if (showToast) toast(errorMessage(e), 'err')
    } finally {
      setCheckingBili(false)
    }
  }, [toast])

  const load = useCallback(async () => {
    try {
      const [s, h, st, pm] = await Promise.all([
        api.getSettings(), api.health(), api.storageInfo(), api.listLlmModels(),
      ])
      setValues(s)
      setHealth(h)
      setStorage(st)
      setProfiles(pm)
      setEditingCookie(false); setNewCookie(''); setClearCookie(false)
      setEditingAsrKey(false); setNewAsrKey(''); setClearAsrKey(false)
      setDirty(false)
      setError('')
      if (s.bilibili_cookie) {
        api.biliMe().then(setBiliAcct).catch(() => {})
      } else {
        setBiliAcct(null)
      }
    } catch (e) {
      setError(errorMessage(e))
    }
  }, [])

  useEffect(() => { load() }, [load])

  const set = (key: string, value: string) => {
    setValues((v) => (v ? { ...v, [key]: value } : v))
    setDirty(true)
  }

  const activateModel = async (id: string) => {
    try {
      const next = await api.activateLlmModel(id)
      setProfiles(next)
      const h = await api.health()
      setHealth(h)
      toast(id === 'deterministic' ? '已切换为本地规则摘录模式' : '已切换当前 AI 总结模型', 'ok')
    } catch (e) {
      toast(errorMessage(e), 'err')
    }
  }

  const confirmDeleteProfile = async () => {
    if (!delProfile) return
    try {
      const next = await api.deleteLlmModel(delProfile.id)
      setProfiles(next)
      setDelProfile(null)
      toast('已删除自定义模型', 'ok')
      await load()
    } catch (e) {
      toast(errorMessage(e), 'err')
    }
  }

  const validate = (v: SettingsMap): string | null => {
    if (v.asr_engine === 'openai_compatible' && v.asr_api_base?.trim()) {
      try {
        const u = new URL(v.asr_api_base.trim())
        if (u.protocol !== 'http:' && u.protocol !== 'https:') {
          return '语音转写 API Base URL 必须以 http:// 或 https:// 开头'
        }
      } catch {
        return '语音转写 API Base URL 格式无效'
      }
    }
    return null
  }

  const save = async () => {
    if (!values) return
    const invalid = validate(values)
    if (invalid) {
      setError(invalid)
      return
    }
    setBusy(true); setError('')
    try {
      const payload: SettingsMap = { ...values }
      delete payload.llm_api_key
      delete payload.llm_profiles
      delete payload.bilibili_cookie
      delete payload.asr_api_key

      if (clearCookie) payload.bilibili_cookie = ''
      else if (editingCookie && newCookie.trim()) payload.bilibili_cookie = newCookie.trim()

      if (clearAsrKey) payload.asr_api_key = ''
      else if (editingAsrKey && newAsrKey.trim()) payload.asr_api_key = newAsrKey.trim()

      await api.saveSettings(payload)
      toast('设置已保存', 'ok')
      await load()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const cleanup = async () => {
    setBusy(true)
    try {
      const r = await api.cleanup()
      toast(`已清理缓存目录，删除 ${r.removed} 个临时文件`, 'ok')
      await load()
    } catch (e) {
      toast(errorMessage(e), 'err')
    } finally {
      setBusy(false)
    }
  }

  const applyWorkerUrl = () => {
    const clean = workerUrlDraft.trim().replace(/\/+$/, '')
    if (clean) {
      try {
        const u = new URL(clean)
        if (u.protocol !== 'http:' && u.protocol !== 'https:') {
          setError('Worker 地址必须为 http:// 或 https://')
          return
        }
      } catch {
        setError('Worker 地址格式无效')
        return
      }
      localStorage.setItem('kd_api_base', clean)
    } else {
      localStorage.removeItem('kd_api_base')
    }
    toast('已更新 Worker 地址，正在重新检测连接…', 'ok')
    load()
  }

  if (!values) return error ? <ErrorBox message={error} onRetry={load} /> : <Spinner label="加载设置…" />

  const cookieMask = values.bilibili_cookie
  const asrKeyMask = values.asr_api_key
  const activeId = profiles?.active_id || 'deterministic'

  return (
    <div className="fade-in settings-wrap">
      <div className="page-head">
        <div>
          <h1 className="page-title">设置</h1>
          <p className="page-sub">所有配置保存在本地 SQLite，API 密钥与 Cookie 不会写入日志或导出文件。</p>
        </div>
        {dirty && (
          <div className="row fade-in">
            <button onClick={load} disabled={busy}>放弃更改</button>
            <button className="primary" onClick={save} disabled={busy}>
              {busy && <span className="spinner" />} 保存设置
            </button>
          </div>
        )}
      </div>

      {error && <ErrorBox message={error} />}

      <div className="settings-tabs" role="tablist" aria-label="设置分类">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={tab === t.key}
            className={'settings-tab' + (tab === t.key ? ' active' : '')}
            onClick={() => setTab(t.key)}
          >
            <Icon name={t.icon} size={14} />
            {t.label}
          </button>
        ))}
      </div>

      {/* ================= Tab 1: AI 总结模型 ================= */}
      {tab === 'models' && (
        <div className="settings-grid fade-in">
          <section className="card settings-block">
            <div className="settings-block-head">
              <div>
                <h3 className="settings-block-title">
                  <span className="settings-block-icon"><Icon name="sparkles" size={15} /></span>
                  AI 总结文章模型
                </h3>
                <p className="settings-block-desc">
                  API 仅用于将文字总结/精修为高质量图文文稿（纠正语音错别字、剔除口水话、重构章节）；语音转写与截帧全本地免费完成，支持任意中转站、主流厂商与本机 Ollama。
                </p>
              </div>
              <button
                type="button"
                className="primary small"
                onClick={() => { setEditingProfile(null); setModelModalOpen(true) }}
              >
                <Icon name="plus" size={14} /> 添加自定义模型
              </button>
            </div>

            <div className="model-profile-list">
              {(profiles?.items || []).map((p) => {
                const isActive = activeId === p.id
                let hostLabel = p.api_base
                try { hostLabel = new URL(p.api_base).host } catch { /* keep raw */ }
                return (
                  <div
                    key={p.id}
                    className={'model-profile-row' + (isActive ? ' active' : '')}
                    onClick={() => activateModel(p.id)}
                  >
                    <div className="row grow" style={{ gap: 12, minWidth: 0 }}>
                      <span className="model-radio" />
                      <div className="grow" style={{ minWidth: 0 }}>
                        <div className="row wrap" style={{ gap: 6 }}>
                          <strong style={{ fontSize: 13.5 }}>{p.display_name || p.model}</strong>
                          {p.display_name && p.display_name !== p.model && (
                            <span className="mono dim" style={{ fontSize: 11.5 }}>{p.model}</span>
                          )}
                          <span className="badge">{FORMAT_TAG[p.api_format] || p.api_format}</span>
                          {p.full_url && <span className="badge busy">完整 URL</span>}
                          {isActive && <span className="badge ok">当前使用</span>}
                        </div>
                        <div className="muted mono" style={{ fontSize: 11.5, marginTop: 3, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {hostLabel}
                          {p.api_key_masked ? ` · 密钥 ${p.api_key_masked.replace('configured:', '')}` : ' · 免密钥'}
                        </div>
                      </div>
                    </div>
                    <div className="row" style={{ gap: 4 }} onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className="ghost small"
                        style={{ padding: '5px 8px' }}
                        title="编辑模型"
                        onClick={() => { setEditingProfile(p); setModelModalOpen(true) }}
                      >
                        <Icon name="pencil" size={14} />
                      </button>
                      <button
                        type="button"
                        className="icon-danger-btn"
                        title="删除模型"
                        onClick={() => setDelProfile(p)}
                      >
                        <Icon name="trash" size={14} />
                      </button>
                    </div>
                  </div>
                )
              })}

              <div
                className={'model-profile-row' + (activeId === 'deterministic' ? ' active' : '')}
                onClick={() => activateModel('deterministic')}
              >
                <div className="row grow" style={{ gap: 12, minWidth: 0 }}>
                  <span className="model-radio" />
                  <div className="grow" style={{ minWidth: 0 }}>
                    <div className="row wrap" style={{ gap: 6 }}>
                      <strong style={{ fontSize: 13.5 }}>本地规则摘录（免 API Key）</strong>
                      <span className="badge muted">内置兜底</span>
                      {activeId === 'deterministic' && <span className="badge ok">当前使用</span>}
                    </div>
                    <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                      离线抽取原句并按时间截帧，不改写内容、不纠正语音错字；如需高质量精修总结，点右上角「+ 添加自定义模型」。
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section className="card settings-block">
            <div className="settings-block-head" style={{ marginBottom: 12 }}>
              <div>
                <h3 className="settings-block-title">输出语言</h3>
                <p className="settings-block-desc">控制生成摘要、深度解析稿与学习资料的目标语言。</p>
              </div>
            </div>
            <div style={{ maxWidth: 320 }}>
              <select value={values.output_language} onChange={(e) => set('output_language', e.target.value)}>
                <option value="zh">简体中文</option>
                <option value="en">English</option>
                <option value="auto">跟随原内容语言</option>
              </select>
            </div>
          </section>
        </div>
      )}

      {/* ================= Tab 2: B站与媒体转写 ================= */}
      {tab === 'media' && (
        <div className="settings-grid fade-in">
          <section className="card settings-block">
            <div className="settings-block-head">
              <div>
                <h3 className="settings-block-title">
                  <span className="settings-block-icon bili"><Icon name="tv" size={15} /></span>
                  B站账号登录态
                </h3>
                <p className="settings-block-desc">
                  不登录也能处理单视频（本地 Whisper 转写）；扫码登录后可解锁：1 秒读官方 AI 字幕、稳定拉取 UP 主投稿清单、一键同步「稍后再看」与「我的收藏夹」。
                </p>
              </div>
              <button className="small bili-btn" onClick={() => setQrOpen(true)}>
                <Icon name="tv" size={14} /> 扫码登录 B站
              </button>
            </div>

            {!editingCookie && !clearCookie ? (
              <div className="row wrap">
                {biliAcct?.logged_in ? (
                  <span className="badge bili">
                    {biliAcct.uname || `UID ${biliAcct.mid}`}
                    {biliAcct.vip_label ? ` · ${biliAcct.vip_label}` : ''}
                  </span>
                ) : (
                  <span className={'badge ' + (cookieMask ? 'ok' : 'muted')}>
                    {cookieMask ? `已保存（${cookieMask.replace('configured:', '')}）` : '当前未登录'}
                  </span>
                )}
                {cookieMask && (
                  <button className="small" disabled={checkingBili} onClick={() => verifyBili(true)}>
                    {checkingBili ? <span className="spinner" /> : '校验登录态'}
                  </button>
                )}
                <button className="small" onClick={() => { setEditingCookie(true); setDirty(true) }}>
                  手动填写 Cookie
                </button>
                {cookieMask && (
                  <button className="small danger" onClick={() => { setClearCookie(true); setDirty(true) }}>
                    退出登录
                  </button>
                )}
              </div>
            ) : clearCookie ? (
              <div className="row">
                <span className="badge err">保存后将清除 B站登录态</span>
                <button className="small" onClick={() => setClearCookie(false)}>撤销</button>
              </div>
            ) : (
              <div className="row">
                <input
                  type="password"
                  value={newCookie}
                  placeholder="SESSDATA=...; bili_jct=..."
                  onChange={(e) => { setNewCookie(e.target.value); setDirty(true) }}
                />
                <button className="small" onClick={() => { setEditingCookie(false); setNewCookie('') }}>取消</button>
              </div>
            )}
          </section>

          <section className="card settings-block">
            <div className="settings-block-head">
              <div>
                <h3 className="settings-block-title">语音转写（ASR）</h3>
                <p className="settings-block-desc">
                  遇到无字幕视频时的自动兜底方案。默认使用本机离线 <code>faster-whisper</code>，不消耗任何总结 API 额度。
                </p>
              </div>
            </div>

            <div className="stack" style={{ gap: 14 }}>
              <div>
                <label>转写引擎</label>
                <select value={values.asr_engine} onChange={(e) => set('asr_engine', e.target.value)}>
                  <option value="faster_whisper">本地 faster-whisper（免费离线 · 默认推荐）</option>
                  <option value="openai_compatible">云端语音转写 API（Whisper / SenseVoice）</option>
                  <option value="none">关闭语音转写（仅读平台字幕或手动导入）</option>
                </select>
              </div>

              {values.asr_engine === 'faster_whisper' && (
                <div className="settings-cols-3">
                  <div>
                    <label>本地模型大小</label>
                    <select value={values.asr_model_size || 'small'} onChange={(e) => set('asr_model_size', e.target.value)}>
                      <option value="tiny">tiny（最快）</option>
                      <option value="base">base</option>
                      <option value="small">small（推荐均衡）</option>
                      <option value="medium">medium</option>
                      <option value="large-v3">large-v3（高精度）</option>
                    </select>
                  </div>
                  <div>
                    <label>运行设备</label>
                    <select value={values.asr_device || 'auto'} onChange={(e) => set('asr_device', e.target.value)}>
                      <option value="auto">自动</option>
                      <option value="cpu">CPU</option>
                      <option value="cuda">CUDA (NVIDIA GPU)</option>
                    </select>
                  </div>
                  <div>
                    <label>识别语言</label>
                    <select value={values.asr_language || 'zh'} onChange={(e) => set('asr_language', e.target.value)}>
                      <option value="zh">中文（zh）</option>
                      <option value="en">英文（en）</option>
                      <option value="auto">自动检测</option>
                    </select>
                  </div>
                </div>
              )}

              {values.asr_engine === 'openai_compatible' && (
                <div className="stack" style={{ gap: 12 }}>
                  <div className="row wrap" style={{ gap: 6 }}>
                    <span className="dim" style={{ fontSize: 12 }}>快捷预设：</span>
                    {ASR_PRESETS.map((p) => (
                      <button
                        key={p.label}
                        className="small"
                        onClick={() => {
                          setValues((v) => v ? { ...v, asr_api_base: p.base, asr_model: p.model } : v)
                          setDirty(true)
                        }}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                  <div className="settings-cols-2">
                    <div>
                      <label>ASR API Base URL</label>
                      <input
                        value={values.asr_api_base || ''}
                        onChange={(e) => set('asr_api_base', e.target.value)}
                        placeholder="留空则复用当前总结模型地址"
                      />
                    </div>
                    <div>
                      <label>ASR 模型名称</label>
                      <input
                        value={values.asr_model || ''}
                        onChange={(e) => set('asr_model', e.target.value)}
                        placeholder="FunAudioLLM/SenseVoiceSmall 或 whisper-1"
                      />
                    </div>
                  </div>
                  <div className="settings-cols-2">
                    <div>
                      <label>ASR API Key</label>
                      {!editingAsrKey && !clearAsrKey ? (
                        <div className="row wrap">
                          <span className={'badge ' + (asrKeyMask ? 'ok' : 'muted')}>
                            {asrKeyMask ? `已配置（${asrKeyMask.replace('configured:', '')}）` : '默认复用总结模型 Key'}
                          </span>
                          <button className="small" onClick={() => { setEditingAsrKey(true); setDirty(true) }}>单独填写</button>
                          {asrKeyMask && (
                            <button className="small danger" onClick={() => { setClearAsrKey(true); setDirty(true) }}>清除</button>
                          )}
                        </div>
                      ) : clearAsrKey ? (
                        <div className="row">
                          <span className="badge err">保存后清除独立 ASR Key</span>
                          <button className="small" onClick={() => setClearAsrKey(false)}>撤销</button>
                        </div>
                      ) : (
                        <div className="row">
                          <input
                            type="password"
                            value={newAsrKey}
                            placeholder="留空则复用总结模型 Key"
                            onChange={(e) => { setNewAsrKey(e.target.value); setDirty(true) }}
                          />
                          <button className="small" onClick={() => { setEditingAsrKey(false); setNewAsrKey('') }}>取消</button>
                        </div>
                      )}
                    </div>
                    <div>
                      <label>识别语言</label>
                      <select value={values.asr_language || 'zh'} onChange={(e) => set('asr_language', e.target.value)}>
                        <option value="zh">中文（zh）</option>
                        <option value="en">英文（en）</option>
                        <option value="auto">自动检测</option>
                      </select>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </section>

          <section className="card settings-block">
            <div className="settings-block-head" style={{ marginBottom: 14 }}>
              <div>
                <h3 className="settings-block-title">截帧与媒体工具</h3>
                <p className="settings-block-desc">控制 FFmpeg 路径、关键帧采样密度与图片 OCR。</p>
              </div>
            </div>
            <div className="settings-cols-2">
              <div>
                <label>FFmpeg 路径</label>
                <input
                  value={values.ffmpeg_path}
                  onChange={(e) => set('ffmpeg_path', e.target.value)}
                  placeholder="ffmpeg（留空自动使用内置 FFmpeg）"
                />
              </div>
              <div>
                <label>本地视频关键帧密度</label>
                <select value={values.keyframe_density} onChange={(e) => set('keyframe_density', e.target.value)}>
                  <option value="low">低（每 30 秒）</option>
                  <option value="standard">标准（每 12 秒）</option>
                  <option value="high">高（每 5 秒）</option>
                </select>
              </div>
            </div>
            <div style={{ marginTop: 12 }}>
              <Checkbox
                checked={values.ocr_enabled === 'true'}
                onChange={(v) => set('ocr_enabled', String(v))}
                label="启用图片与关键帧 OCR 文字识别（需本机安装 Tesseract）"
              />
            </div>
            <div className="status-row-grid">
              <div className="status-tile">
                <span className="dim">FFmpeg</span>
                <span className={'badge ' + (health?.ffmpeg ? 'ok' : 'err')}>
                  {health?.ffmpeg ? '已就绪' : '未检测到'}
                </span>
              </div>
              <div className="status-tile">
                <span className="dim">Tesseract OCR</span>
                <span className={'badge ' + (health?.tesseract ? 'ok' : 'muted')}>
                  {health?.tesseract ? '已就绪' : '未安装（可选）'}
                </span>
              </div>
            </div>
          </section>
        </div>
      )}

      {/* ================= Tab 3: 外观与存储 ================= */}
      {tab === 'general' && (
        <div className="settings-grid fade-in">
          <section className="card settings-block">
            <div className="settings-block-head" style={{ marginBottom: 14 }}>
              <div>
                <h3 className="settings-block-title">界面主题</h3>
                <p className="settings-block-desc">切换后立即全站生效，无需手动保存。</p>
              </div>
            </div>
            <div className="theme-cards">
              <button
                type="button"
                className={'theme-card' + (theme === 'light' ? ' active' : '')}
                onClick={() => setTheme('light')}
              >
                <div className="theme-preview light">
                  <div className="theme-preview-bar" />
                  <div className="theme-preview-line" />
                  <div className="theme-preview-line" style={{ width: '58%' }} />
                </div>
                <div className="row spread">
                  <span className="row" style={{ fontSize: 13, fontWeight: 600 }}>
                    <Icon name="sun" size={14} /> 浅色纸感
                  </span>
                  {theme === 'light' && <span className="badge ok">使用中</span>}
                </div>
              </button>
              <button
                type="button"
                className={'theme-card' + (theme === 'dark' ? ' active' : '')}
                onClick={() => setTheme('dark')}
              >
                <div className="theme-preview dark">
                  <div className="theme-preview-bar" />
                  <div className="theme-preview-line" />
                  <div className="theme-preview-line" style={{ width: '58%' }} />
                </div>
                <div className="row spread">
                  <span className="row" style={{ fontSize: 13, fontWeight: 600 }}>
                    <Icon name="moon" size={14} /> 深色沉浸
                  </span>
                  {theme === 'dark' && <span className="badge ok">使用中</span>}
                </div>
              </button>
            </div>
          </section>

          <section className="card settings-block">
            <div className="settings-block-head" style={{ marginBottom: 12 }}>
              <div>
                <h3 className="settings-block-title">本地数据与缓存</h3>
                <p className="settings-block-desc">备份整个数据目录即可完整迁移你的知识库与设置。</p>
              </div>
              <button className="small" onClick={cleanup} disabled={busy}>
                <Icon name="trash" size={13} /> 清理临时缓存
              </button>
            </div>
            <div className="status-row-grid" style={{ marginTop: 0 }}>
              <div className="status-tile">
                <span className="dim">数据占用</span>
                <strong className="tabular">{fmtBytes(storage?.used_bytes)}</strong>
              </div>
              <div className="status-tile">
                <span className="dim">磁盘剩余</span>
                <strong className="tabular">{storage?.free_bytes != null ? fmtBytes(storage.free_bytes) : '未知'}</strong>
              </div>
            </div>
            <div className="muted mono" style={{ fontSize: 12, marginTop: 10, wordBreak: 'break-all' }}>
              数据目录：{storage?.root || health?.data_dir || '未知'}
            </div>
          </section>
        </div>
      )}

      {/* ================= Tab 4: 高级与连接 ================= */}
      {tab === 'advanced' && (
        <div className="settings-grid fade-in">
          <section className="card settings-block">
            <div className="settings-block-head" style={{ marginBottom: 14 }}>
              <div>
                <h3 className="settings-block-title">任务并发控制</h3>
                <p className="settings-block-desc">建议保持保守并发以降低平台风控与本机 CPU 压力（LLM 并发修改后重启生效）。</p>
              </div>
            </div>
            <div className="settings-cols-3">
              <div>
                <label>下载并发（1-4）</label>
                <input type="number" min="1" max="4" value={values.concurrency_download}
                       onChange={(e) => set('concurrency_download', e.target.value)} />
              </div>
              <div>
                <label>媒体处理并发（1-4）</label>
                <input type="number" min="1" max="4" value={values.concurrency_media}
                       onChange={(e) => set('concurrency_media', e.target.value)} />
              </div>
              <div>
                <label>LLM 并发（1-4）</label>
                <input type="number" min="1" max="4" value={values.concurrency_llm}
                       onChange={(e) => set('concurrency_llm', e.target.value)} />
              </div>
            </div>
          </section>

          <section className="card settings-block">
            <div className="settings-block-head" style={{ marginBottom: 14 }}>
              <div>
                <h3 className="settings-block-title">本地 Worker 连接</h3>
                <p className="settings-block-desc">默认同源直连；仅在分离部署或桌面壳开发调试时需修改。</p>
              </div>
              <span className={'badge ' + (health ? 'ok' : 'err')}>
                {health ? `v${health.version} · 已连接` : '未连接'}
              </span>
            </div>
            <div className="row">
              <input
                placeholder="留空 = 同源，例如 http://127.0.0.1:8765"
                value={workerUrlDraft}
                onChange={(e) => setWorkerUrlDraft(e.target.value)}
              />
              <button className="small" onClick={applyWorkerUrl}>应用</button>
            </div>
          </section>
        </div>
      )}

      {dirty && (
        <div className="sticky-save-bar fade-in">
          <span style={{ fontSize: 13, fontWeight: 550 }}>你有未保存的设置更改</span>
          <button className="small" onClick={load} disabled={busy}>放弃</button>
          <button className="small primary" onClick={save} disabled={busy}>
            {busy && <span className="spinner" />} 保存设置
          </button>
        </div>
      )}

      {modelModalOpen && (
        <CustomModelModal
          initial={editingProfile}
          onClose={() => { setModelModalOpen(false); setEditingProfile(null) }}
          onSaved={async () => {
            setModelModalOpen(false)
            setEditingProfile(null)
            await load()
          }}
        />
      )}

      {delProfile && (
        <Confirm
          title="删除自定义模型"
          message={`确定删除「${delProfile.display_name || delProfile.model}」吗？`}
          danger
          confirmText="确认删除"
          onCancel={() => setDelProfile(null)}
          onConfirm={confirmDeleteProfile}
        />
      )}

      {qrOpen && (
        <BilibiliQrModal
          onClose={() => setQrOpen(false)}
          onSuccess={async () => {
            setQrOpen(false)
            toast('B站扫码登录成功，已保存登录态', 'ok')
            await load()
          }}
        />
      )}
    </div>
  )
}
