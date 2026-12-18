import { useMemo, useState } from 'react'
import { api, type LlmModelProfile } from '../lib/api'
import { useToast } from '../lib/toast'
import { errorMessage } from '../lib/utils'
import { ErrorBox, Icon, Modal } from './ui'

interface Preset {
  label: string
  format: 'openai' | 'openai_responses' | 'anthropic'
  base: string
  model: string
  display: string
}

const QUICK_PRESETS: Preset[] = [
  { label: 'DeepSeek', format: 'openai', base: 'https://api.deepseek.com/v1', model: 'deepseek-chat', display: 'DeepSeek Chat' },
  { label: '硅基流动', format: 'openai', base: 'https://api.siliconflow.cn/v1', model: 'Qwen/Qwen2.5-72B-Instruct', display: '硅基流动 Qwen2.5-72B' },
  { label: '阿里云百炼', format: 'openai', base: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus', display: '通义千问 Qwen-Plus' },
  { label: '火山方舟', format: 'openai', base: 'https://ark.cn-beijing.volces.com/api/v3', model: 'doubao-1-5-pro-32k-250115', display: '豆包 1.5 Pro' },
  { label: '智谱 GLM', format: 'openai', base: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4-flash', display: '智谱 GLM-4-Flash' },
  { label: 'OpenRouter', format: 'openai', base: 'https://openrouter.ai/api/v1', model: 'openai/gpt-4o-mini', display: 'OpenRouter GPT-4o-mini' },
  { label: 'Claude 原生', format: 'anthropic', base: 'https://api.anthropic.com', model: 'claude-3-5-sonnet-latest', display: 'Claude 3.5 Sonnet' },
  { label: '本机 Ollama', format: 'openai', base: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:7b', display: '本机 Ollama Qwen2.5' },
]

const FORMAT_META: Record<string, { label: string; suffix: string; placeholder: string; fullPlaceholder: string }> = {
  openai: {
    label: 'OpenAI Chat Completions 格式',
    suffix: '/chat/completions',
    placeholder: '例如 https://api.openai.com/v1',
    fullPlaceholder: '例如 https://your-relay.com/v1/chat/completions',
  },
  openai_responses: {
    label: 'OpenAI Responses 格式',
    suffix: '/responses',
    placeholder: '例如 https://api.openai.com/v1',
    fullPlaceholder: '例如 https://your-relay.com/v1/responses',
  },
  anthropic: {
    label: 'Anthropic Messages 格式',
    suffix: '/v1/messages',
    placeholder: '例如 https://api.anthropic.com',
    fullPlaceholder: '例如 https://your-relay.com/v1/messages',
  },
}

function previewResolvedUrl(base: string, format: string, fullUrl: boolean): string {
  const raw = (base || '').trim()
  if (!raw) return ''
  if (fullUrl) return raw
  const clean = raw.replace(/\/+$/, '')
  try {
    const u = new URL(clean)
    const path = u.pathname.replace(/\/+$/, '')
    if (format === 'anthropic') {
      if (path.endsWith('/messages')) return clean
      return !path || path === '/' ? `${clean}/v1/messages` : `${clean}/messages`
    }
    if (format === 'openai_responses') {
      if (path.endsWith('/responses')) return clean
      return !path || path === '/' ? `${clean}/v1/responses` : `${clean}/responses`
    }
    if (path.endsWith('/chat/completions')) return clean
    return !path || path === '/' ? `${clean}/v1/chat/completions` : `${clean}/chat/completions`
  } catch {
    return ''
  }
}

function isLocalBase(base: string): boolean {
  try {
    const h = new URL((base || '').trim()).hostname.toLowerCase()
    return h === '127.0.0.1' || h === 'localhost' || h === '::1' || h === '0.0.0.0'
  } catch {
    return false
  }
}

export function CustomModelModal({
  initial,
  onClose,
  onSaved,
}: {
  initial?: LlmModelProfile | null
  onClose: () => void
  onSaved: () => void | Promise<void>
}) {
  const { toast } = useToast()
  const isEdit = Boolean(initial?.id)

  const [apiFormat, setApiFormat] = useState(initial?.api_format || 'openai')
  const [apiBase, setApiBase] = useState(initial?.api_base || '')
  const [fullUrl, setFullUrl] = useState(Boolean(initial?.full_url))
  const [apiKey, setApiKey] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [modelId, setModelId] = useState(initial?.model || '')
  const [displayName, setDisplayName] = useState(initial?.display_name || '')
  const [temperature, setTemperature] = useState(initial?.temperature || '0.3')
  const [maxTokens, setMaxTokens] = useState(initial?.max_tokens || '4096')
  const [advOpen, setAdvOpen] = useState(false)

  const [remoteModels, setRemoteModels] = useState<string[]>([])
  const [modelFilter, setModelFilter] = useState('')
  const [fetchingModels, setFetchingModels] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testOk, setTestOk] = useState<{ model: string; latency?: number } | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const fmt = FORMAT_META[apiFormat] || FORMAT_META.openai
  const resolved = previewResolvedUrl(apiBase, apiFormat, fullUrl)
  const localSvc = isLocalBase(apiBase)
  const hasSavedKey = Boolean(initial?.api_key_masked)

  const filteredModels = useMemo(() => {
    const kw = modelFilter.trim().toLowerCase()
    const list = kw ? remoteModels.filter((m) => m.toLowerCase().includes(kw)) : remoteModels
    return list.slice(0, 36)
  }, [remoteModels, modelFilter])

  const resetForm = () => {
    setApiFormat(initial?.api_format || 'openai')
    setApiBase(initial?.api_base || '')
    setFullUrl(Boolean(initial?.full_url))
    setApiKey('')
    setModelId(initial?.model || '')
    setDisplayName(initial?.display_name || '')
    setTemperature(initial?.temperature || '0.3')
    setMaxTokens(initial?.max_tokens || '4096')
    setError('')
    setTestOk(null)
    setRemoteModels([])
  }

  const validate = (): string | null => {
    if (!apiBase.trim()) return '请填写自定义请求地址'
    try {
      const u = new URL(apiBase.trim())
      if (u.protocol !== 'http:' && u.protocol !== 'https:') return '请求地址必须以 http:// 或 https:// 开头'
    } catch {
      return '请求地址格式无效'
    }
    if (!apiKey.trim() && !hasSavedKey && !localSvc) {
      return '请填写 API 密钥（本机 Ollama 可留空）'
    }
    if (!modelId.trim()) return '请填写模型 ID'
    return null
  }

  const handleFetchModels = async () => {
    if (!apiBase.trim()) {
      setError('请先填写请求地址再拉取可用模型')
      return
    }
    setFetchingModels(true); setError('')
    try {
      const r = await api.fetchModels({
        llm_api_base: apiBase.trim(),
        llm_api_key: apiKey.trim() || undefined,
        llm_api_format: apiFormat,
        profile_id: initial?.id,
      })
      setRemoteModels(r.models)
      setModelFilter('')
      if (r.models.length === 0) toast('该接口未返回模型列表，请手动填写模型 ID', 'info')
      else toast(`已拉取 ${r.models.length} 个模型`, 'ok')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setFetchingModels(false)
    }
  }

  const handleTest = async () => {
    const inv = validate()
    if (inv) { setError(inv); return }
    setTesting(true); setError(''); setTestOk(null)
    try {
      const r = await api.testLlm({
        llm_provider: 'openai_compatible',
        llm_api_format: apiFormat,
        llm_api_base: apiBase.trim(),
        llm_full_url: String(fullUrl),
        llm_api_key: apiKey.trim(),
        llm_model: modelId.trim(),
        llm_temperature: temperature,
        llm_max_tokens: maxTokens,
        ...(initial?.id ? { profile_id: initial.id } : {}),
      })
      setTestOk({ model: r.model, latency: r.latency_ms })
      toast(`连通测试通过（${r.latency_ms ?? 0}ms）`, 'ok')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setTesting(false)
    }
  }

  const handleSubmit = async () => {
    const inv = validate()
    if (inv) { setError(inv); return }
    setSaving(true); setError('')
    try {
      await api.saveLlmModel({
        id: initial?.id,
        display_name: displayName.trim(),
        api_format: apiFormat,
        api_base: apiBase.trim(),
        full_url: fullUrl,
        api_key: apiKey.trim() || undefined,
        model: modelId.trim(),
        temperature,
        max_tokens: maxTokens,
        activate: true,
      })
      toast(isEdit ? '模型配置已更新并启用' : '已添加自定义模型并设为当前总结引擎', 'ok')
      await onSaved()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title={isEdit ? '编辑自定义模型' : '自定义模型'} onClose={onClose} width={580}>
      <div className="stack" style={{ gap: 16 }}>
        {/* 1. API 格式 */}
        <div className="cform-group">
          <div className="cform-label-row">
            <label className="cform-label"><span className="cform-req">*</span> API 格式</label>
          </div>
          <select
            value={apiFormat}
            onChange={(e) => { setApiFormat(e.target.value); setTestOk(null) }}
            style={{ background: 'var(--bg-soft)' }}
          >
            <option value="openai">OpenAI Chat Completions 格式</option>
            <option value="openai_responses">OpenAI Responses 格式</option>
            <option value="anthropic">Anthropic Messages 格式</option>
          </select>
        </div>

        {/* 2. 自定义请求地址 + 完整 URL 开关 */}
        <div className="cform-group">
          <div className="cform-label-row">
            <label className="cform-label"><span className="cform-req">*</span> 自定义请求地址</label>
            <label className="switch-inline" onClick={() => { setFullUrl((v) => !v); setTestOk(null) }}>
              <Icon name="link" size={13} />
              <span>完整 URL</span>
              <button
                type="button"
                role="switch"
                aria-checked={fullUrl}
                className={'switch-track' + (fullUrl ? ' on' : '')}
                onClick={(e) => { e.stopPropagation(); setFullUrl((v) => !v); setTestOk(null) }}
              >
                <span className="switch-thumb" />
              </button>
            </label>
          </div>
          <div className="cform-help">
            {fullUrl
              ? '已开启完整 URL 模式：将完全按你填写的完整地址原样发起请求，不再自动拼接路径。'
              : `请填写兼容 ${fmt.label.replace(' 格式', '')} 的服务端点地址，不要以斜杠结尾。${fmt.suffix} 将会被补充到你填写的地址末尾。`}
          </div>
          <input
            value={apiBase}
            onChange={(e) => { setApiBase(e.target.value); setTestOk(null) }}
            placeholder={fullUrl ? fmt.fullPlaceholder : fmt.placeholder}
            style={{ background: 'var(--bg-soft)' }}
          />
          {resolved && (
            <div className="muted mono" style={{ fontSize: 11.5, wordBreak: 'break-all' }}>
              实际请求：{resolved}
            </div>
          )}
        </div>

        {/* 3. API 密钥 */}
        <div className="cform-group">
          <div className="cform-label-row">
            <label className="cform-label">
              {!localSvc && <span className="cform-req">*</span>} API 密钥
            </label>
            {hasSavedKey && (
              <span className="badge ok">
                已保存（{initial!.api_key_masked.replace('configured:', '')}）
              </span>
            )}
            {!hasSavedKey && localSvc && (
              <span className="badge busy">本机服务可留空</span>
            )}
          </div>
          <div className="input-affix">
            <input
              type={showKey ? 'text' : 'password'}
              value={apiKey}
              onChange={(e) => { setApiKey(e.target.value); setTestOk(null) }}
              placeholder={hasSavedKey ? '留空保持已保存密钥不变，输入新 Key 将覆盖' : '请输入 API Key'}
            />
            <button
              type="button"
              className="input-suffix-btn"
              onClick={() => setShowKey((v) => !v)}
              title={showKey ? '隐藏密钥' : '显示密钥'}
              aria-label={showKey ? '隐藏密钥' : '显示密钥'}
            >
              <Icon name={showKey ? 'eye' : 'eye-off'} size={16} />
            </button>
          </div>
        </div>

        {/* 4. 模型 ID + 一键拉取模型 */}
        <div className="cform-group">
          <div className="cform-label-row">
            <label className="cform-label"><span className="cform-req">*</span> 模型 ID</label>
            <button
              type="button"
              className="ghost small"
              style={{ padding: '2px 8px', fontSize: 12, color: 'var(--accent)' }}
              onClick={handleFetchModels}
              disabled={fetchingModels}
            >
              {fetchingModels ? <span className="spinner" /> : <Icon name="refresh" size={12} />}
              {' '}从接口拉取模型列表
            </button>
          </div>
          <input
            value={modelId}
            onChange={(e) => { setModelId(e.target.value); setTestOk(null) }}
            placeholder="输入模型 ID，例如 deepseek-chat / gpt-4o-mini"
            style={{ background: 'var(--bg-soft)' }}
          />
          {remoteModels.length > 0 && (
            <div className="card" style={{ padding: 10, background: 'var(--bg-soft)' }}>
              <div className="row wrap spread" style={{ marginBottom: 8 }}>
                <span className="dim" style={{ fontSize: 12 }}>点击选择模型（共 {remoteModels.length} 个）：</span>
                <input
                  style={{ width: 165, padding: '3px 8px', fontSize: 12 }}
                  placeholder="筛选模型 ID…"
                  value={modelFilter}
                  onChange={(e) => setModelFilter(e.target.value)}
                />
              </div>
              <div className="row wrap" style={{ gap: 5, maxHeight: 112, overflowY: 'auto' }}>
                {filteredModels.map((m) => (
                  <button
                    key={m}
                    type="button"
                    className={'chip' + (modelId === m ? ' active' : '')}
                    style={{ fontSize: 11.5, padding: '2px 9px' }}
                    onClick={() => setModelId(m)}
                  >
                    {m}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* 5. 模型展示名称 */}
        <div className="cform-group">
          <label className="cform-label">模型展示名称</label>
          <div className="cform-help">在模型列表中展示的名称，未设置时默认显示 Model ID。</div>
          <div className="input-affix">
            <input
              maxLength={64}
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="请输入模型展示名称"
              style={{ paddingRight: 52 }}
            />
            <span className="input-counter">{displayName.length}/64</span>
          </div>
        </div>

        {/* 6. 高级配置（含常用厂商快捷预设 + 温度/最大长度） */}
        <div>
          <button
            type="button"
            className="cform-adv-toggle"
            onClick={() => setAdvOpen((v) => !v)}
          >
            <span>高级配置</span>
            <Icon name={advOpen ? 'chevron-down' : 'chevron-right'} size={15} />
          </button>
          {advOpen && (
            <div className="card fade-in" style={{ marginTop: 8, padding: 14, background: 'var(--bg-soft)' }}>
              <div className="cform-help" style={{ marginBottom: 8 }}>常用厂商快捷填入（点选后补充你的 API Key 即可）：</div>
              <div className="row wrap" style={{ gap: 6, marginBottom: 14 }}>
                {QUICK_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className="small"
                    onClick={() => {
                      setApiFormat(p.format)
                      setApiBase(p.base)
                      setFullUrl(false)
                      setModelId(p.model)
                      setDisplayName(p.display)
                      setTestOk(null)
                    }}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <div className="row wrap" style={{ gap: 12 }}>
                <div className="grow">
                  <label>温度（0 - 1.5）</label>
                  <input
                    type="number"
                    min="0"
                    max="1.5"
                    step="0.1"
                    value={temperature}
                    onChange={(e) => setTemperature(e.target.value)}
                  />
                </div>
                <div className="grow">
                  <label>最大输出长度（Tokens）</label>
                  <input
                    type="number"
                    min="256"
                    step="256"
                    value={maxTokens}
                    onChange={(e) => setMaxTokens(e.target.value)}
                  />
                </div>
              </div>
            </div>
          )}
        </div>

        {error && <ErrorBox message={error} />}

        {testOk && (
          <div className="notice" style={{ borderColor: 'var(--ok)', background: 'var(--ok-soft)', color: 'var(--ok)' }}>
            连通测试通过：模型 <code>{testOk.model}</code>
            {testOk.latency !== undefined ? ` · 耗时 ${testOk.latency}ms` : ''}
          </div>
        )}

        {/* 7. 底部操作栏 */}
        <div className="cform-foot">
          <span className="cform-foot-tip">
            <Icon name="info" size={14} />
            连通性测试会发起一次真实请求，会消耗少量模型 Token
          </span>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="small" onClick={handleTest} disabled={testing || saving}>
              {testing ? <span className="spinner" /> : '测试连通性'}
            </button>
            <button type="button" className="small" onClick={resetForm} disabled={saving}>
              重置
            </button>
            <button type="button" className="primary small" onClick={handleSubmit} disabled={saving}>
              {saving && <span className="spinner" />} {isEdit ? '保存模型' : '添加模型'}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}
