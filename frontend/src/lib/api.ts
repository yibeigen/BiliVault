/**
 * API 客户端。默认走同源（Vite 代理或 Worker 静态服务）。
 * Tauri 或独立部署场景下可通过 localStorage.kd_api_base 指向 Worker 地址。
 */

export class ApiError extends Error {
  code: string
  status: number
  constructor(code: string, message: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

function base(): string {
  return localStorage.getItem('kd_api_base') || ''
}

export function fileUrl(relpath: string | null | undefined): string {
  if (!relpath) return ''
  return `${base()}/kd-file/${relpath}`
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  opts?: { signal?: AbortSignal },
): Promise<T> {
  const init: RequestInit = {
    method,
    signal: opts?.signal,
    headers: body !== undefined && !(body instanceof FormData)
      ? { 'Content-Type': 'application/json' }
      : undefined,
    body: body === undefined ? undefined
      : body instanceof FormData ? body : JSON.stringify(body),
  }
  let resp: Response
  try {
    resp = await fetch(`${base()}${path}`, init)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err
    }
    throw new ApiError(
      'NETWORK_ERROR',
      '无法连接到本地 Worker。请确认 Worker 已启动（scripts/start-dev.bat）。',
      0,
    )
  }
  const text = await resp.text()
  let data: Record<string, unknown> | null = null
  if (text) {
    try { data = JSON.parse(text) as Record<string, unknown> } catch { data = { raw: text } }
  }
  if (!resp.ok) {
    const code = typeof data?.error === 'string' ? data.error : `HTTP_${resp.status}`
    const msg = typeof data?.message === 'string' ? data.message : `请求失败（${resp.status}）`
    throw new ApiError(code, msg, resp.status)
  }
  return data as T
}

export const api = {
  fileUrl,

  // ---- 采集 ----
  parseUrls: (text: string, preview = true) =>
    request<ParseResult>('POST', '/api/parse-urls', { text, preview }),
  previewUrl: (url: string) => request<Preview>('POST', '/api/preview-url', { url }),
  resolveCollection: (url: string) =>
    request<CollectionResolve>('POST', '/api/collections/resolve', { url }),
  creatorOverview: (body: { url: string; page?: number }) =>
    request<CreatorOverview>('POST', '/api/creator/overview', body),
  creatorGroupVideos: (body: {
    mid: string
    kind: 'season' | 'series'
    group_id: string
    page?: number
    page_size?: number
    fetch_all?: boolean
    author?: string
    group_name?: string
  }) => request<CreatorGroupVideos>('POST', '/api/creator/group-videos', body),
  creatorUploads: (body: {
    url: string
    max_videos?: number
    keyword?: string
    min_duration_s?: number
    page?: number
  }) => request<CreatorUploads>('POST', '/api/creator/uploads', body),
  creatorBatchDistill: (body: {
    urls?: string[]
    items?: CreatorBatchItem[]
    groups?: { kind: 'season' | 'series'; id: string; name: string; total?: number }[]
    creator?: CreatorInfo
    mode?: 'distill' | 'collect_only'
    outputs?: string[]
    topic?: string
    synthesize?: boolean
    download_video?: boolean
  }) => request<{ job_id: string; videos: number; mode?: string }>('POST', '/api/creator/batch-distill', body),
  creatorCrawlAll: (body: {
    url: string
    mode: 'collect_only' | 'distill'
    outputs?: string[]
    topic?: string
    synthesize?: boolean
    download_video?: boolean
    creator?: CreatorInfo
  }) => request<{ job_id: string; mode: string }>('POST', '/api/creator/crawl-all', body),
  folderTree: () => request<FolderTreeResponse>('GET', '/api/folders/tree'),
  exportFolderZip: (cid: string) =>
    request<{ download_url: string; relpath: string; documents: number }>(
      'POST', `/api/folders/${encodeURIComponent(cid)}/export-zip`, {}),
  biliQrStart: () =>
    request<{ qrcode_key: string; url: string; qr_image: string }>('POST', '/api/bilibili/qr/start', {}),
  biliQrPoll: (qrcode_key: string) =>
    request<{ status: 'waiting' | 'scanned' | 'expired' | 'confirmed'; message: string; bilibili_cookie?: string }>(
      'GET', `/api/bilibili/qr/poll?qrcode_key=${encodeURIComponent(qrcode_key)}`),
  biliMe: () => request<BiliAccount>('GET', '/api/bilibili/me'),
  biliWatchLater: () => request<BiliVideoList>('GET', '/api/bilibili/watch-later'),
  biliFavorites: () => request<{ folders: BiliFavFolder[] }>('GET', '/api/bilibili/favorites'),
  biliFavoriteVideos: (mediaId: string, page = 1) =>
    request<BiliFavVideos>('GET', `/api/bilibili/favorites/${encodeURIComponent(mediaId)}?page=${page}`),
  createText: (title: string, text: string) =>
    request<{ id: string }>('POST', '/api/sources/text', { title, text }),
  uploadFiles: (files: FileList | File[]) => {
    const fd = new FormData()
    Array.from(files).forEach((f) => fd.append('files', f))
    return request<{ created: UploadResult[] }>('POST', '/api/sources/upload', fd)
  },
  importSubtitle: (sourceId: string, file: File, language = 'zh') => {
    const fd = new FormData()
    fd.append('source_id', sourceId)
    fd.append('language', language)
    fd.append('files', file)
    return request<{ ok: boolean; segments: number }>('POST', '/api/subtitles/import', fd)
  },

  // ---- 内容 ----
  listSources: (params: Record<string, string | undefined> = {}, signal?: AbortSignal) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => v && qs.set(k, v))
    return request<{ items: Source[]; total: number }>('GET', `/api/sources?${qs}`, undefined, { signal })
  },
  getSource: (id: string) => request<SourceDetail>('GET', `/api/sources/${id}`),
  patchSource: (id: string, body: { title?: string; tags?: string[]; note?: string }) =>
    request<{ ok: boolean }>('PATCH', `/api/sources/${id}`, body),
  deleteSource: (id: string, deleteFiles = false) =>
    request<{ ok: boolean; files_removed: number }>(
      'DELETE', `/api/sources/${id}?delete_files=${deleteFiles}`),
  batchDeleteSources: (source_ids: string[], delete_files = false) =>
    request<{ ok: boolean; deleted: number; files_removed: number }>(
      'POST', '/api/sources/batch-delete', { source_ids, delete_files }),
  transcript: (id: string) =>
    request<{ markdown: string; relpath: string; download_url: string }>(
      'GET', `/api/sources/${id}/transcript`),

  // ---- 解析 / 蒸馏 ----
  parseSource: (id: string, options: { download_video?: boolean; force?: boolean } = {}) =>
    request<{ ok: boolean; segments?: number; source?: string; downloaded_video?: boolean }>(
      'POST', `/api/sources/${id}/parse`, options),
  distill: (id: string, outputs: string[]) =>
    request<{ job_id: string }>('POST', `/api/sources/${id}/distill`, { outputs }),
  synthesize: (body: {
    source_ids: string[]
    topic: string
    audience?: string
    questions?: string
    outputs?: string[]
  }) => request<{ job_id: string }>('POST', '/api/distill/synthesize', body),

  // ---- 任务 ----
  listJobs: () => request<{ items: Job[] }>('GET', '/api/jobs'),
  getJob: (id: string) => request<Job>('GET', `/api/jobs/${id}`),
  cancelJob: (id: string) => request<{ ok: boolean }>('POST', `/api/jobs/${id}/cancel`, {}),
  pauseJob: (id: string) => request<{ ok: boolean }>('POST', `/api/jobs/${id}/pause`, {}),
  resumeJob: (id: string) => request<{ ok: boolean }>('POST', `/api/jobs/${id}/resume`, {}),
  retryJob: (id: string) => request<{ ok: boolean }>('POST', `/api/jobs/${id}/retry`, {}),
  deleteJob: (id: string) => request<{ ok: boolean }>('DELETE', `/api/jobs/${id}`),
  clearFinishedJobs: () => request<{ ok: boolean; removed: number }>('POST', '/api/jobs/clear-finished', {}),

  // ---- 知识库 ----
  listDocuments: (params: Record<string, string | undefined> = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => v && qs.set(k, v))
    return request<{ items: Doc[] }>('GET', `/api/documents?${qs}`)
  },
  getDocument: (id: string) => request<DocDetail>('GET', `/api/documents/${id}`),
  exportDocument: (id: string, format: 'md' | 'html' = 'md') =>
    request<{ download_url: string; relpath: string; format?: string; content?: string }>(
      'POST', `/api/documents/${id}/export`, { format },
    ),
  deleteDocument: (id: string) => request<{ ok: boolean }>('DELETE', `/api/documents/${id}`),
  search: (q: string) => request<{ items: SearchHit[] }>('GET', `/api/search?q=${encodeURIComponent(q)}`),

  // ---- 统计 / 设置 ----
  stats: () => request<Stats>('GET', '/api/stats'),
  health: () => request<Health>('GET', '/api/health'),
  getSettings: () => request<Record<string, string>>('GET', '/api/settings'),
  saveSettings: (items: Record<string, string>) =>
    request<Record<string, string>>('POST', '/api/settings', items),
  testLlm: (draft?: Record<string, string>) =>
    request<{ ok: boolean; provider: string; model: string; endpoint?: string; latency_ms?: number }>(
      'POST', '/api/settings/test-llm', draft || {}),
  fetchModels: (draft: { llm_api_base?: string; llm_api_key?: string; llm_api_format?: string; profile_id?: string }) =>
    request<{ models: string[]; endpoint: string }>('POST', '/api/settings/fetch-models', draft),
  listLlmModels: () => request<LlmProfilesResponse>('GET', '/api/llm/models'),
  saveLlmModel: (body: {
    id?: string
    display_name?: string
    api_format: string
    api_base: string
    full_url: boolean
    api_key?: string
    model: string
    temperature?: string
    max_tokens?: string
    activate?: boolean
  }) => request<LlmProfilesResponse>('POST', '/api/llm/models', body),
  activateLlmModel: (id: string) =>
    request<LlmProfilesResponse>('POST', `/api/llm/models/${encodeURIComponent(id)}/activate`, {}),
  deleteLlmModel: (id: string) =>
    request<LlmProfilesResponse>('DELETE', `/api/llm/models/${encodeURIComponent(id)}`),
  storageInfo: () =>
    request<{ root: string; used_bytes: number; free_bytes: number | null }>(
      'GET', '/api/settings/storage'),
  cleanup: () => request<{ removed: number }>('POST', '/api/settings/cleanup', {}),

  // ---- 专题 ----
  listCollections: () => request<{ items: Collection[] }>('GET', '/api/collections'),
  createCollection: (name: string, source_ids: string[], description = '') =>
    request<{ id: string }>('POST', '/api/collections', { name, source_ids, description }),
  addToCollection: (cid: string, source_ids: string[]) =>
    request<{ added: number }>('POST', `/api/collections/${cid}/sources`, { source_ids }),
  updateCollection: (cid: string, body: { name?: string; description?: string; source_ids?: string[] }) =>
    request<{ ok: boolean }>('PATCH', `/api/collections/${cid}`, body),
  deleteCollection: (id: string) => request<{ ok: boolean }>('DELETE', `/api/collections/${id}`),
}

// ================= 类型 =================
export interface SourceFolderInfo {
  creator_id: string | null
  creator_name: string | null
  group_id: string
  group_name: string
  group_kind: string
  collection_ids: string[]
}

export interface Source {
  id: string
  source_type: string
  platform: string
  original_url: string | null
  canonical_url: string | null
  title: string
  author: string | null
  description: string | null
  cover_relpath: string | null
  duration_ms: number | null
  published_at: string | null
  collected_at: string
  updated_at: string
  tags: string[]
  note: string | null
  status: string
  parse_error: string | null
  extra: Record<string, unknown>
  segment_count: number
  documents: { id: string; document_type: string; title: string }[]
  folder?: SourceFolderInfo | null
}

export interface Segment {
  id: string
  source_id: string
  sequence: number
  start_ms: number | null
  end_ms: number | null
  text: string
  page_number?: number | null
  section_title?: string | null
  source_locator?: string | null
}

export interface Keyframe {
  id: string
  timestamp_ms: number | null
  file_relpath: string | null
  ocr_text?: string | null
  visual_description?: string | null
}

export interface SourceDetail extends Source {
  segments: Segment[]
  assets: { asset_type: string; origin: string; file_relpath: string | null }[]
  keyframes: Keyframe[]
  documents: Doc[]
  jobs: Job[]
}

export interface StructuredDistillResult {
  title?: string
  summary?: string
  model?: string
  provider?: string
  common_conclusions?: { statement: string; source_ids?: string[] }[]
  conflicts?: { topic: string; note?: string; positions?: { source_id: string; view: string }[] }[]
  open_questions?: string[]
  ai_supplements?: string[]
}

export interface Doc {
  id: string
  source_id: string | null
  job_id: string | null
  document_type: string
  title: string
  markdown_relpath: string | null
  structured_json: StructuredDistillResult | null
  version: number
  created_at: string
  updated_at: string
  markdown?: string
  source_title?: string
  folder?: SourceFolderInfo | null
}

export interface EvidenceItem {
  id: string
  knowledge_block_id: string | null
  source_id: string
  segment_id: string | null
  evidence_type: string
  quote: string | null
}

export interface DocDetail extends Doc {
  evidence: EvidenceItem[]
  source: Source | null
}

export interface CreatorBatchSummary {
  mode?: 'distill' | 'collect_only'
  crawl_all?: boolean
  succeeded?: number
  created?: number
  existing?: number
  skipped_distilled?: number
  source_ids?: string[]
  synthesis_document_id?: string | null
  creator_folder_id?: string | null
  creator_name?: string | null
  folder_count?: number
  uploads_blocked_reason?: string | null
  failed?: { url?: string; title?: string; stage?: string; error?: string }[]
}

export interface Job {
  id: string
  mode: string
  job_type: string
  status: string
  priority: number
  input_source_ids: string[]
  source_titles: string[]
  topic: string | null
  selected_outputs: string[]
  stage: string | null
  progress_note: string | null
  started_at: string | null
  completed_at: string | null
  error_message: string | null
  created_at: string
  audience?: string | null
  meta?: { urls?: string[]; synthesize?: boolean; summary?: CreatorBatchSummary } | null
  result_documents?: { id: string; document_type: string; title: string }[]
}

export interface ParseResult {
  created: { id: string; title: string; status: string; error: string | null }[]
  duplicates: { id: string; title: string }[]
  failed: { url: string; error: string }[]
  total: number
}

export interface Preview {
  title: string
  author: string | null
  description: string | null
  cover_url: string | null
  duration_ms: number | null
  published_at: string | null
  canonical_url: string
  platform: string
  source_type: string
  duplicate: boolean
  capabilities: { notes?: string }
}

export interface CreatorInfo {
  mid: string
  name: string
  face?: string | null
  sign?: string
  space_url?: string
}

export interface CreatorGroup {
  kind: 'season' | 'series'
  id: string
  name: string
  raw_name?: string
  description: string
  cover_url: string | null
  total: number
  updated_at: string | null
}

export interface CreatorVideo {
  bvid: string
  title: string
  url: string
  author: string | null
  duration_ms: number | null
  published_at: string | null
  cover_url: string | null
  description: string
  play: number | null
  collected: boolean
  source_id: string | null
  status: string | null
  group_kind?: 'season' | 'series' | 'uncategorized'
  group_id?: string | null
  group_name?: string | null
}

export interface CreatorBatchItem {
  url: string
  bvid?: string
  title?: string
  author?: string | null
  duration_ms?: number | null
  published_at?: string | null
  cover_url?: string | null
  description?: string
  play?: number | null
  group_kind?: 'season' | 'series' | 'uncategorized'
  group_id?: string | null
  group_name?: string | null
}

export interface CreatorOverview {
  mid: string
  author: string | null
  face: string | null
  sign: string
  archive_count: number
  fans: number | null
  space_url: string
  selected_kind: 'season' | 'series' | null
  selected_id: string | null
  folder_id: string | null
  seasons: CreatorGroup[]
  series: CreatorGroup[]
  collections_error: string | null
  uploads: {
    total: number
    page: number
    has_more: boolean
    items: CreatorVideo[]
    partial: boolean
    blocked: boolean
    blocked_reason: string | null
  }
}

export interface CreatorGroupVideos {
  mid: string
  kind: 'season' | 'series'
  group_id: string
  group_name: string
  description: string
  cover_url: string | null
  total: number
  page: number
  has_more: boolean
  items: CreatorVideo[]
}

export interface CreatorUploads {
  mid: string
  author: string | null
  space_url: string
  total: number
  items: CreatorVideo[]
  page?: number
  has_more?: boolean
  partial: boolean
  blocked_reason: string | null
}

export interface FolderNode {
  id: string
  parent_id: string | null
  name: string
  kind: 'creator' | 'season' | 'series' | 'uncategorized' | 'group' | string
  external_key: string | null
  description: string
  meta: Record<string, unknown> | null
  source_count: number
  document_count: number
  failed_count?: number
  preview_covers?: string[]
  disk_relpath: string | null
  created_at: string
  children?: FolderNode[]
}

export interface FolderTreeResponse {
  creators: FolderNode[]
  custom_groups: FolderNode[]
  ungrouped_source_count: number
  ungrouped_document_count: number
  ungrouped_preview_covers?: string[]
  total_sources: number
  total_documents: number
  knowledge_creators_root: string
}

export interface CollectionResolve {
  items: {
    title: string
    url: string
    duration_ms: number | null
    published_at: string | null
    cover_url: string | null
    author: string | null
    collected: boolean
  }[]
  total: number
}

export interface UploadResult {
  filename: string
  id?: string
  status?: string
  error?: string
}

export interface Stats {
  total_sources: number
  total_documents: number
  total_segments: number
  sources_by_status: Record<string, number>
  active_jobs: number
  failed_jobs: number
  collections: number
  recent_sources: Source[]
  recent_documents: { id: string; title: string; document_type: string; created_at: string }[]
  recent_collections?: { id: string; name: string; count: number; created_at: string }[]
  active_job_list: {
    id: string
    job_type: string
    status: string
    stage: string | null
    progress_note: string | null
    topic: string | null
  }[]
}

export interface Health {
  ok: boolean
  version: string
  data_dir: string
  ffmpeg: string | null
  tesseract?: string | null
  asr?: string
  llm: string
  llm_model?: string
  bilibili_logged_in?: boolean
  disk_free: number | null
}

export interface LlmModelProfile {
  id: string
  display_name: string
  api_format: 'openai' | 'openai_responses' | 'anthropic' | string
  api_base: string
  full_url: boolean
  model: string
  api_key_masked: string
  temperature: string
  max_tokens: string
  active: boolean
}

export interface LlmProfilesResponse {
  provider: string
  active_id: string
  items: LlmModelProfile[]
}

export interface BiliAccount {
  logged_in: boolean
  mid: string | null
  uname: string | null
  face: string | null
  vip_label: string | null
  error?: string
}

export interface BiliVideoList {
  total: number
  items: CreatorVideo[]
}

export interface BiliFavFolder {
  id: string
  title: string
  media_count: number
}

export interface BiliFavVideos {
  media_id: string
  folder_title: string
  total: number
  page: number
  has_more: boolean
  items: CreatorVideo[]
}

export interface SearchHit {
  kind: string
  id?: string
  source_id?: string
  title: string
  platform?: string
  status?: string
  snippet: string
  document_type?: string
}

export interface Collection {
  id: string
  name: string
  display_name?: string
  parent_id?: string | null
  kind?: string
  description: string
  source_ids: string[]
  titles: string[]
  created_at: string
}
