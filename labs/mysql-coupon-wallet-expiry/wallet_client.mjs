import { computed, shallowRef } from '@vue/reactivity'

// WalletAPI items are [issue_id, display_status]. Only the first column
// is an identifier. Preserve numeric tokens before Number loses precision.
function parseWallet(text) {
  return JSON.parse(text, function (key, value, context) {
    if (Array.isArray(this) && key === '0' && typeof value === 'number') {
      if (!context?.source) throw Error('require string IDs or JSON source support')
      return context.source
    }
    return value
  })
}

function checkItem(row) {
  if (!Array.isArray(row) || row.length !== 2 || typeof row[0] !== 'string' ||
      !/^[1-9][0-9]{0,18}$/.test(row[0]) || BigInt(row[0]) > 9223372036854775807n) {
    throw Error('invalid positive BIGINT issue_id')
  }
  return row
}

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
      const data = parseWallet(await response.text())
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
        cursor: data.cursor, items: [...(previous?.items ?? []), ...data.items.map(checkItem)]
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

// Keep the view binding, but give callbacks a capability for only one login.
export function walletSessions(origin) {
  const current = shallowRef(null)
  const state = computed(() => current.value?.state.value ??
    { phase: 'closed', tab: null, items: [], totals: null, cursor: null })

  function begin() {
    const old = current.value
    const client = walletClient(origin)
    current.value = client
    old?.close()

    async function invoke(action) {
      if (current.value !== client) return 'obsolete'
      const result = await action()
      return current.value === client ? result : 'obsolete'
    }

    return {
      open: tab => invoke(() => client.open(tab)),
      more: () => invoke(() => client.more()),
      end() {
        if (current.value !== client) return 'obsolete'
        current.value = null
        client.close()
        return 'closed'
      }
    }
  }

  return { state, begin }
}
