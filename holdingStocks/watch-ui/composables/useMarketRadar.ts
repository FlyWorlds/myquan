import type { MarketRadar } from '~/types/marketRadar'

export function useMarketRadar() {
  const data = useState<MarketRadar | null>('market-radar', () => null)
  const loading = ref(false)
  const error = ref('')
  let timer: ReturnType<typeof setTimeout> | undefined
  let stopped = false
  async function refresh(force = false) {
    if (loading.value) return
    loading.value = true
    try {
      const response = await fetch(`/api/market-radar${force ? '?refresh=1' : ''}`, { cache: 'no-store', signal: AbortSignal.timeout(12000) })
      if (!response.ok) throw new Error(`数据服务响应异常（${response.status}）`)
      const contentType = response.headers.get('content-type') || ''
      if (!contentType.includes('application/json')) {
        // 服务正在初始化或重启，静默重试，避免将 HTML 语法错误抛给用户
        return
      }
      const json = await response.json()
      if (json && !json.error) {
        data.value = json
        error.value = ''
      } else if (json?.error) {
        error.value = json.error
      }
    } catch (e) {
      if (!data.value) {
        error.value = e instanceof Error ? e.message : '数据读取中…'
      }
    }
    finally {
      loading.value = false
      if (!stopped) {
        if (timer) clearTimeout(timer)
        timer = setTimeout(() => refresh(), data.value?.refreshing ? 2000 : 15000)
      }
    }
  }
  onMounted(() => { void refresh() })
  onBeforeUnmount(() => { stopped = true; if (timer) clearTimeout(timer) })
  return { data, loading, error, refresh }
}
