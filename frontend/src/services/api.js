const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
let accessToken = null

export function setAccessToken(token) {
  accessToken = token || null
}

export function clearAccessToken() {
  accessToken = null
}

async function request(path, options = {}) {
  let response
  try {
    const headers = new Headers(options.headers || {})
    if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
    response = await fetch(`${API_BASE}${path}`, { ...options, headers })
  } catch {
    throw new Error(`Cannot reach the IntentIQ API at ${API_BASE}. Start the backend and check its URL.`)
  }

  if (response.status === 401 && accessToken) {
    clearAccessToken()
    window.dispatchEvent(new Event('intentiq:session-expired'))
  }
  if (response.status === 204) return null
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    const message = typeof detail === 'string'
      ? detail
      : Array.isArray(detail)
        ? detail.map((issue) => issue?.msg).filter((value) => typeof value === 'string').join(' ')
        : detail?.message
    throw new Error(message || `Request failed (${response.status}).`)
  }
  return payload
}

function json(method, body) {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

function upload(file) {
  const body = new FormData()
  body.append('file', file)
  return { method: 'POST', body }
}

export const api = {
  health: () => request('/health'),
  register: (body) => request('/auth/register', json('POST', body)),
  login: (body) => request('/auth/login', json('POST', body)),
  currentUser: () => request('/auth/me'),
  logout: () => request('/auth/logout', { method: 'POST' }),
  listAccounts: () => request('/accounts'),
  createAccount: (body) => request('/accounts', json('POST', body)),
  updateAccount: (id, body) => request(`/accounts/${id}`, json('PUT', body)),
  deleteAccount: (id) => request(`/accounts/${id}`, { method: 'DELETE' }),
  listDatasets: () => request('/datasets?limit=100&offset=0'),
  getDataset: (id) => request(`/datasets/${id}`),
  getRecords: (id, limit = 25, offset = 0) => request(`/datasets/${id}/records?limit=${limit}&offset=${offset}`),
  getAnalytics: (id) => request(`/datasets/${id}/analytics?limit=10`),
  inspectCsv: (file) => request('/datasets/upload', upload(file)),
  cleanCsv: (file) => request('/datasets/clean', upload(file)),
  importCsv: (file) => request('/datasets', upload(file)),
  deleteDataset: (id) => request(`/datasets/${id}`, { method: 'DELETE' }),
  seedDemo: () => request('/demo/seed', { method: 'POST' }),
  listModels: () => request('/ml/models'),
  trainModel: (body) => request('/ml/train', json('POST', body)),
  predictDataset: (modelId, datasetId) => request(`/ml/models/${modelId}/predict/dataset/${datasetId}`, { method: 'POST' }),
  predictAccounts: (modelId) => request(`/ml/models/${modelId}/predict/accounts`, { method: 'POST' }),
  deleteModel: (modelId) => request(`/ml/models/${modelId}`, { method: 'DELETE' }),
}

