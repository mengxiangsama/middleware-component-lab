import { shallowRef } from '@vue/reactivity'

// One controller per visible wallet. Authentication belongs to the HTTP adapter.
export function walletClient(origin) {
  const empty = (phase, tab) => ({ phase, tab, items: [], totals: null, cursor: null })
  const state = shallowRef(empty('closed', null))
  let active
  let refreshed = false

  async function request(tab, previous = null) {
    const old = active
    const controller = new AbortController()
    active = controller
    old?.abort()
    state.value = previous ? { ...previous, phase: 'loading' } : empty('loading', tab)
    if (active !== controller) return 'obsolete'
    try {
      const path = '/wallet/' + tab + (previous ? '/next' : '')
      const response = await fetch(new URL(path, origin), {
        signal: controller.signal,
        headers: previous ? { 'Wallet-Cursor': previous.cursor } : {}
      })
      const data = await response.json()
      if (active !== controller) return 'obsolete'
      if (previous && response.status === 409 && data.error === 'REFRESH_REQUIRED') {
        if (!refreshed) {
          refreshed = true
          return request(tab)
        }
        state.value = empty('paused', tab)
        return 'paused'
      }
      if (response.status !== 200 || !Array.isArray(data.items)) throw Error('wallet unavailable')
      state.value = {
        phase: 'ready', tab, totals: [data.available, data.history],
        cursor: data.cursor, items: [...(previous?.items ?? []), ...data.items]
      }
      return 'ready'
    } catch {
      if (active !== controller) return 'obsolete'
      state.value = empty('error', tab)
      return 'error'
    } finally {
      if (active === controller) active = null
    }
  }

  return {
    state,
    open(tab) {
      if (!['available', 'history'].includes(tab)) throw Error('unknown tab')
      refreshed = false
      return request(tab)
    },
    more() {
      const page = state.value
      if (page.phase !== 'ready' || !page.cursor) return 'ignored'
      return request(page.tab, page)
    },
    close() {
      const old = active
      active = null
      old?.abort()
      state.value = empty('closed', null)
    }
  }
}
