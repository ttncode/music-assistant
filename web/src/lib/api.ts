import { getDevice, clearDevice } from './device'

function headers(): HeadersInit {
  const device = getDevice()
  const h: Record<string, string> = { 'Content-Type': 'application/json' }
  if (device) h['X-Device-ID'] = device.id
  return h
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: headers(),
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401 && getDevice()) {
    // The server no longer knows this device: drop it so the app reopens on the access-code screen.
    clearDevice()
    window.location.reload()
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Request failed')
  }
  return res.json()
}

export interface SongResponse {
  id: string
  title: string
  url: string
  platform: 'youtube' | 'soundcloud' | 'tiktok' | 'other'
  playlist: string
  thumbnail: string
  added_at: string
  downloaded: boolean
  prepared: boolean
}

export interface SongsListResponse {
  songs: SongResponse[]
  playlists: string[]
  playlist_sources: Record<string, string>
}

export interface ProviderStatusItem {
  configured: boolean
  reachable: boolean
  error: string | null
}

export interface ProvidersStatusResponse {
  youtube: ProviderStatusItem
  soundcloud: ProviderStatusItem
}

export const api = {
  auth: {
    verify: (code: string) => req<{ ok: boolean; ticket: string }>('POST', '/api/auth/verify', { code }),
  },
  devices: {
    register: (name: string, ticket: string) => req<{ id: string; name: string }>('POST', '/api/devices/register', { name, ticket }),
    rename: (deviceId: string, name: string) => req<{ id: string; name: string }>('PATCH', `/api/devices/${deviceId}`, { name }),
    clearHistory: (deviceId: string) => req<{ ok: boolean }>('DELETE', `/api/devices/${deviceId}/history`),
    unregister: (deviceId: string) => req<{ ok: boolean }>('DELETE', `/api/devices/${deviceId}`),
  },
  songs: {
    list: () => req<SongsListResponse>('GET', '/api/songs'),
    add: (url: string, playlist?: string) => req<SongResponse>('POST', '/api/songs', { url, playlist }),
    delete: (id: string) => req<{ ok: boolean }>('DELETE', `/api/songs/${id}`),
    markDownloaded: (id: string) => req<{ ok: boolean }>('POST', `/api/songs/${id}/mark-downloaded`),
  },
  sync: {
    trigger: () => req<{ message: string }>('POST', '/api/sync'),
    status: () => req<{ running: boolean; added: number; total: number; error: string | null }>('GET', '/api/sync/status'),
  },
  download: {
    prepare: (songId: string) => req<{ status: 'downloading' | 'ready' }>('POST', `/api/download/${songId}/prepare`),
    url: (songId: string) => {
      const device = getDevice()
      return `/api/download/${songId}?device_id=${device?.id ?? ''}`
    },
    file: (songId: string): void => {
      // Synchronous anchor click: preserves browser user-gesture context and avoids
      // iOS Safari blob-URL revocation issues. Download errors surface as native
      // browser dialogs; the prepare() call above already validates file accessibility.
      const device = getDevice()
      const url = `/api/download/${songId}?device_id=${device?.id ?? ''}`
      const a = document.createElement('a')
      a.href = url
      a.download = '' // let server Content-Disposition set filename
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
    },
  },
  providers: {
    status: () => req<ProvidersStatusResponse>('GET', '/api/status/providers'),
  },
}
