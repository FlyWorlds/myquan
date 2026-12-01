<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { baiduStockUrl } from '~/utils/stockLink'

interface WatchStockItem {
  symbol: string
  code: string
  name: string
  last_price?: number
  prev_close?: number
  open?: number
  high?: number
  low?: number
  change_pct?: number
  turnover_pct?: number | null
  amount_yi?: number
}

interface ScreenedSignalHit {
  period: string
  period_label: string
  signal_type: string
  signal_label: string
  signal_date: string
  days_ago?: number | null
  signal_price?: number
  desc?: string
}

interface ScreenedStockItem {
  symbol: string
  code: string
  name: string
  universes: string[]
  last_price: number
  prev_close?: number
  open?: number
  high?: number
  low?: number
  amount_yi?: number
  change_pct: number
  turnover_pct: number
  vol_ratio: number
  volatility_pct: number
  amplitude_pct?: number
  matched_signals: ScreenedSignalHit[]
  primary_period: string
  primary_period_label: string
  signal_type: string
  signal_label: string
  signal_date: string
  target1?: number
  stop_loss?: number
  risk_reward?: number
  desc?: string
}

const STOCK_POOL_STORAGE_KEY = 'user_chan_stock_pool'
const SCREEN_PARAMS_STORAGE_KEY = 'chan_stock_screen_params_v2'

const DEFAULT_STOCK_POOL: WatchStockItem[] = [
  { symbol: 'sh600519', code: '600519', name: '贵州茅台' },
  { symbol: 'sz300750', code: '300750', name: '宁德时代' },
  { symbol: 'sz002594', code: '002594', name: '比亚迪' },
  { symbol: 'sh688012', code: '688012', name: '中微公司' },
  { symbol: 'sh600036', code: '600036', name: '招商银行' },
  { symbol: 'sz002371', code: '002371', name: '北方华创' },
  { symbol: 'sh601899', code: '601899', name: '紫金矿业' },
  { symbol: 'sz002475', code: '002475', name: '立讯精密' },
]

const UNIVERSE_OPTIONS = [
  { key: 'hs300', label: '沪深300' },
  { key: 'zz500', label: '中证500' },
  { key: 'zz1000', label: '中证1000' },
  { key: 'zz2000', label: '中证2000' },
] as const

const PERIOD_OPTIONS = [
  { key: 'intraday', label: '5分钟' },
  { key: '30m', label: '30分钟' },
  { key: 'daily', label: '日K' },
] as const

const BUY_OPTIONS = [
  { key: 'buy1', label: '1买' },
  { key: 'buy2', label: '2买' },
  { key: 'buy3', label: '3买' },
] as const

// 内部 Tab：自选 | 缠论筛选
const innerTab = ref<'watchlist' | 'screened'>('watchlist')

// 自选股池与选中标的
const watchlist = ref<WatchStockItem[]>([])
const selectedSymbol = ref<string>('sh600519')
const selectedName = ref<string>('贵州茅台')
const showAddInput = ref(false)
const addQuery = ref('')
const addLoading = ref(false)
const addError = ref('')

// 选股筛选条件（默认：中证1000 / 30分钟 / 2买）
const selectedUniverses = ref<string[]>(['zz1000'])
const selectedPeriods = ref<string[]>(['30m'])
const selectedBuyTypes = ref<string[]>(['buy2'])

// 滑动区间状态（放量较前一日 1x-5x、换手率、波动率）
const volRatioEnabled = ref(true)
const volRatioMin = ref(1.0)
const volRatioMax = ref(5.0)

const turnoverEnabled = ref(true)
const turnoverMin = ref(1.0)
const turnoverMax = ref(15.0)

const volatilityEnabled = ref(true)
const volatilityMin = ref(15)
const volatilityMax = ref(80)

const signalDaysEnabled = ref(true)
const signalDays = ref(5)

// 筛选任务状态与结果
const screenRunning = ref(false)
const screenPercent = ref(0)
const screenStage = ref('点击「开始缠论选股」按指数范围与量价区间筛选买点标的')
const screenError = ref('')
const screenStats = ref<{
  total_universe?: number
  after_turnover?: number
  after_vol_filters?: number
  matched_count?: number
  elapsed_sec?: number
  updated_at?: string
}>({})
const screenedResults = ref<ScreenedStockItem[]>([])
const chartSectionEl = ref<HTMLElement | null>(null)
let pollTimer: ReturnType<typeof setInterval> | null = null

// 自选与筛选列表搜索 & 排序（对齐 ETF 列表页）
const watchSearchQuery = ref('')
const watchSortField = ref<'default' | 'code' | 'change_pct' | 'turnover_pct' | 'amount_yi'>('default')
const watchSortOrder = ref<'desc' | 'asc'>('desc')

const screenSearchQuery = ref('')
const screenSortField = ref<'default' | 'code' | 'change_pct' | 'vol_ratio' | 'turnover_pct' | 'volatility_pct' | 'amount_yi'>('default')
const screenSortOrder = ref<'desc' | 'asc'>('desc')

const watchlistSymbols = computed(() => new Set(watchlist.value.map((s) => s.symbol)))

function marketBadge(symbol: string): { label: string; cls: string } {
  const s = String(symbol || '').toLowerCase()
  if (s.startsWith('sh')) return { label: '沪', cls: 'bg-red-500/15 text-red-400' }
  if (s.startsWith('bj')) return { label: '北', cls: 'bg-amber-500/15 text-amber-300' }
  return { label: '深', cls: 'bg-blue-500/15 text-blue-400' }
}

function toggleWatchSort(field: 'code' | 'change_pct' | 'turnover_pct' | 'amount_yi') {
  if (watchSortField.value === field) {
    watchSortOrder.value = watchSortOrder.value === 'desc' ? 'asc' : 'desc'
  } else {
    watchSortField.value = field
    watchSortOrder.value = field === 'code' ? 'asc' : 'desc'
  }
}

function toggleScreenSort(field: 'code' | 'change_pct' | 'vol_ratio' | 'turnover_pct' | 'volatility_pct' | 'amount_yi') {
  if (screenSortField.value === field) {
    screenSortOrder.value = screenSortOrder.value === 'desc' ? 'asc' : 'desc'
  } else {
    screenSortField.value = field
    screenSortOrder.value = field === 'code' ? 'asc' : 'desc'
  }
}

const filteredWatchlist = computed(() => {
  let list = watchlist.value
  const q = watchSearchQuery.value.trim().toLowerCase()
  if (q) {
    list = list.filter((it) => it.code.toLowerCase().includes(q) || it.name.toLowerCase().includes(q))
  }
  if (watchSortField.value === 'default') return list
  const f = watchSortField.value
  return list.slice().sort((a, b) => {
    if (f === 'code') {
      return watchSortOrder.value === 'asc'
        ? a.code.localeCompare(b.code)
        : b.code.localeCompare(a.code)
    }
    const va = Number(a[f] ?? -999999)
    const vb = Number(b[f] ?? -999999)
    return watchSortOrder.value === 'desc' ? vb - va : va - vb
  })
})

const filteredScreenedResults = computed(() => {
  let list = screenedResults.value
  const q = screenSearchQuery.value.trim().toLowerCase()
  if (q) {
    list = list.filter(
      (it) =>
        it.code.toLowerCase().includes(q) ||
        it.name.toLowerCase().includes(q) ||
        it.universes.some((u) => u.toLowerCase().includes(q)),
    )
  }
  if (screenSortField.value === 'default') return list
  const f = screenSortField.value
  return list.slice().sort((a, b) => {
    if (f === 'code') {
      return screenSortOrder.value === 'asc'
        ? a.code.localeCompare(b.code)
        : b.code.localeCompare(a.code)
    }
    const va = Number(a[f] ?? -999999)
    const vb = Number(b[f] ?? -999999)
    return screenSortOrder.value === 'desc' ? vb - va : va - vb
  })
})

function fmtOptPx(v?: number | null): string {
  return v != null && Number(v) > 0 ? Number(v).toFixed(2) : '—'
}

async function resetDefaultWatchlist() {
  watchlist.value = [...DEFAULT_STOCK_POOL]
  selectStock(watchlist.value[0].symbol, watchlist.value[0].name)
  await syncWatchlistToBackend()
  void refreshWatchlistQuotes()
}

function clampRangeField(field: 'volRatio' | 'turnover' | 'volatility') {
  const specs = {
    volRatio: { minRef: volRatioMin, maxRef: volRatioMax, step: 0.1 },
    turnover: { minRef: turnoverMin, maxRef: turnoverMax, step: 0.5 },
    volatility: { minRef: volatilityMin, maxRef: volatilityMax, step: 1 },
  } as const
  const { minRef, maxRef, step } = specs[field]
  if (minRef.value > maxRef.value) {
    const tmp = minRef.value
    minRef.value = maxRef.value
    maxRef.value = tmp
  }
  const factor = Math.round(1 / step)
  minRef.value = Math.round(minRef.value * factor) / factor
  maxRef.value = Math.round(maxRef.value * factor) / factor
}

function trackStyle(minVal: number, maxVal: number, boundMin: number, boundMax: number) {
  const span = Math.max(boundMax - boundMin, 1e-6)
  const left = Math.max(0, Math.min(100, ((Math.min(minVal, maxVal) - boundMin) / span) * 100))
  const right = Math.max(0, Math.min(100, ((Math.max(minVal, maxVal) - boundMin) / span) * 100))
  return {
    left: `${left}%`,
    width: `${Math.max(right - left, 1)}%`,
  }
}

function toggleSelection(field: 'universes' | 'periods' | 'buy_types', key: string) {
  const map = {
    universes: selectedUniverses,
    periods: selectedPeriods,
    buy_types: selectedBuyTypes,
  } as const
  const target = map[field]
  if (target.value.includes(key)) {
    if (target.value.length <= 1) return
    target.value = target.value.filter((k) => k !== key)
  } else {
    target.value = [...target.value, key]
  }
}

function selectStock(symbol: string, name?: string, scrollToChart = false) {
  selectedSymbol.value = symbol
  if (name) {
    selectedName.value = name
  } else {
    const found = watchlist.value.find((s) => s.symbol === symbol) || screenedResults.value.find((s) => s.symbol === symbol)
    if (found?.name) selectedName.value = found.name
  }
  if (scrollToChart && chartSectionEl.value) {
    chartSectionEl.value.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
}

async function initWatchlist() {
  if (!import.meta.client) return
  try {
    const raw = localStorage.getItem(STOCK_POOL_STORAGE_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed) && parsed.length > 0) {
        watchlist.value = parsed
      }
    }
  } catch {
    /* ignore */
  }
  if (!watchlist.value.length) {
    watchlist.value = [...DEFAULT_STOCK_POOL]
  }
  selectedSymbol.value = watchlist.value[0].symbol
  selectedName.value = watchlist.value[0].name

  try {
    const resp = await fetch('/api/strategy2/chan-stock/pool')
    const data = await resp.json()
    if (data?.status === 'ok' && Array.isArray(data.pool)) {
      if (data.from_default) {
        await syncWatchlistToBackend()
      } else if (data.pool.length > 0) {
        watchlist.value = data.pool
        localStorage.setItem(STOCK_POOL_STORAGE_KEY, JSON.stringify(data.pool))
        if (!watchlist.value.some((s) => s.symbol === selectedSymbol.value)) {
          selectedSymbol.value = watchlist.value[0].symbol
          selectedName.value = watchlist.value[0].name
        }
      }
    }
  } catch {
    /* ignore */
  }
  void refreshWatchlistQuotes()
}

async function syncWatchlistToBackend() {
  if (!import.meta.client) return
  try {
    localStorage.setItem(STOCK_POOL_STORAGE_KEY, JSON.stringify(watchlist.value))
    await fetch('/api/strategy2/chan-stock/pool', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        pool: watchlist.value.map((s) => ({ symbol: s.symbol, code: s.code, name: s.name })),
      }),
    })
  } catch {
    /* ignore */
  }
}

async function refreshWatchlistQuotes() {
  await Promise.all(
    watchlist.value.map(async (item) => {
      try {
        const resp = await fetch(`/api/strategy2/stock-quote?query=${encodeURIComponent(item.symbol)}`)
        const res = await resp.json()
        if (res?.status === 'ok') {
          item.name = res.name || item.name
          item.last_price = res.last_price
          item.prev_close = res.prev_close
          item.open = res.open
          item.high = res.high
          item.low = res.low
          item.change_pct = res.change_pct
          item.turnover_pct = res.turnover_pct ?? item.turnover_pct
          item.amount_yi = res.amount_yi ?? item.amount_yi
        }
      } catch {
        /* ignore */
      }
    }),
  )
}

async function handleAddWatchStock() {
  const q = addQuery.value.trim()
  if (!q) {
    showAddInput.value = false
    return
  }
  addLoading.value = true
  addError.value = ''
  try {
    const resp = await fetch(`/api/strategy2/stock-quote?query=${encodeURIComponent(q)}`)
    const data = await resp.json()
    if (data?.status === 'ok' && data.symbol) {
      const sym = String(data.symbol).toLowerCase()
      const exists = watchlist.value.find((s) => s.symbol === sym)
      if (!exists) {
        watchlist.value.unshift({
          symbol: sym,
          code: data.code || sym.replace(/^[a-z]+/, ''),
          name: data.name || data.code || sym,
          last_price: data.last_price,
          prev_close: data.prev_close,
          open: data.open,
          high: data.high,
          low: data.low,
          change_pct: data.change_pct,
          turnover_pct: data.turnover_pct ?? null,
          amount_yi: data.amount_yi,
        })
        await syncWatchlistToBackend()
      }
      selectStock(sym, data.name || exists?.name)
      addQuery.value = ''
      showAddInput.value = false
    } else {
      addError.value = data?.error || '未找到该股票，请输入6位股票代码（如 600519）'
    }
  } catch (e: any) {
    addError.value = `查询失败: ${e?.message || e}`
  } finally {
    addLoading.value = false
  }
}

function handleRemoveWatchStock(symbol: string, ev: Event) {
  ev.stopPropagation()
  if (watchlist.value.length <= 1) {
    alert('至少保留 1 只自选个股')
    return
  }
  watchlist.value = watchlist.value.filter((s) => s.symbol !== symbol)
  void syncWatchlistToBackend()
  if (selectedSymbol.value === symbol) {
    selectStock(watchlist.value[0].symbol, watchlist.value[0].name)
  }
}

async function addScreenedToWatchlist(item: ScreenedStockItem, ev?: Event) {
  ev?.stopPropagation()
  if (watchlistSymbols.value.has(item.symbol)) return
  watchlist.value.unshift({
    symbol: item.symbol,
    code: item.code,
    name: item.name,
    last_price: item.last_price,
    prev_close: item.prev_close,
    open: item.open,
    high: item.high,
    low: item.low,
    change_pct: item.change_pct,
    turnover_pct: item.turnover_pct,
    amount_yi: item.amount_yi,
  })
  await syncWatchlistToBackend()
}

function saveScreenParamsLocally() {
  if (!import.meta.client) return
  try {
    localStorage.setItem(
      SCREEN_PARAMS_STORAGE_KEY,
      JSON.stringify({
        universes: selectedUniverses.value,
        periods: selectedPeriods.value,
        buy_types: selectedBuyTypes.value,
        volRatioEnabled: volRatioEnabled.value,
        volRatioMin: volRatioMin.value,
        volRatioMax: volRatioMax.value,
        turnoverEnabled: turnoverEnabled.value,
        turnoverMin: turnoverMin.value,
        turnoverMax: turnoverMax.value,
        volatilityEnabled: volatilityEnabled.value,
        volatilityMin: volatilityMin.value,
        volatilityMax: volatilityMax.value,
        signalDaysEnabled: signalDaysEnabled.value,
        signalDays: signalDays.value,
      }),
    )
  } catch {
    /* ignore */
  }
}

function loadScreenParamsLocally() {
  if (!import.meta.client) return
  try {
    const raw = localStorage.getItem(SCREEN_PARAMS_STORAGE_KEY)
    if (!raw) return
    const p = JSON.parse(raw)
    if (Array.isArray(p.universes) && p.universes.length) selectedUniverses.value = p.universes
    if (Array.isArray(p.periods) && p.periods.length) selectedPeriods.value = p.periods
    if (Array.isArray(p.buy_types) && p.buy_types.length) selectedBuyTypes.value = p.buy_types
    if (typeof p.volRatioEnabled === 'boolean') volRatioEnabled.value = p.volRatioEnabled
    if (typeof p.volRatioMin === 'number') volRatioMin.value = p.volRatioMin
    if (typeof p.volRatioMax === 'number') volRatioMax.value = p.volRatioMax
    if (typeof p.turnoverEnabled === 'boolean') turnoverEnabled.value = p.turnoverEnabled
    if (typeof p.turnoverMin === 'number') turnoverMin.value = p.turnoverMin
    if (typeof p.turnoverMax === 'number') turnoverMax.value = p.turnoverMax
    if (typeof p.volatilityEnabled === 'boolean') volatilityEnabled.value = p.volatilityEnabled
    if (typeof p.volatilityMin === 'number') volatilityMin.value = p.volatilityMin
    if (typeof p.volatilityMax === 'number') volatilityMax.value = p.volatilityMax
    if (typeof p.signalDaysEnabled === 'boolean') signalDaysEnabled.value = p.signalDaysEnabled
    if (typeof p.signalDays === 'number') signalDays.value = p.signalDays
  } catch {
    /* ignore */
  }
}

function applyScreenStatusResponse(data: any) {
  if (!data || data.status !== 'ok') return
  screenRunning.value = Boolean(data.running)
  screenPercent.value = Number(data.percent || 0)
  if (data.stage) screenStage.value = String(data.stage)
  screenError.value = String(data.error || '')

  const payload = data.payload
  if (payload && Array.isArray(payload.results)) {
    screenedResults.value = payload.results
    screenStats.value = {
      total_universe: data.total_universe ?? payload.total_universe,
      after_turnover: data.after_turnover ?? payload.after_turnover,
      after_vol_filters: data.after_vol_filters ?? payload.after_vol_filters,
      matched_count: payload.matched_count ?? payload.results.length,
      elapsed_sec: payload.elapsed_sec,
      updated_at: payload.updated_at,
    }
  } else {
    screenStats.value = {
      total_universe: data.total_universe,
      after_turnover: data.after_turnover,
      after_vol_filters: data.after_vol_filters,
    }
  }

  if (!screenRunning.value && pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

async function fetchScreenStatus() {
  try {
    const resp = await fetch('/api/strategy2/chan-stock/screen')
    const data = await resp.json()
    applyScreenStatusResponse(data)
    if (data?.running && !pollTimer) {
      pollTimer = setInterval(() => {
        void fetchScreenStatus()
      }, 1000)
    }
  } catch {
    /* ignore */
  }
}

async function startScreening() {
  saveScreenParamsLocally()
  innerTab.value = 'screened'
  screenError.value = ''
  screenRunning.value = true
  screenPercent.value = 2
  screenStage.value = '正在提交缠论选股筛选任务…'
  try {
    const resp = await fetch('/api/strategy2/chan-stock/screen', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        universes: selectedUniverses.value,
        periods: selectedPeriods.value,
        buy_types: selectedBuyTypes.value,
        vol_ratio_min: volRatioEnabled.value ? Math.min(volRatioMin.value, volRatioMax.value) : null,
        vol_ratio_max: volRatioEnabled.value ? Math.max(volRatioMin.value, volRatioMax.value) : null,
        turnover_min: turnoverEnabled.value ? Math.min(turnoverMin.value, turnoverMax.value) : null,
        turnover_max: turnoverEnabled.value ? Math.max(turnoverMin.value, turnoverMax.value) : null,
        volatility_min: volatilityEnabled.value ? Math.min(volatilityMin.value, volatilityMax.value) : null,
        volatility_max: volatilityEnabled.value ? Math.max(volatilityMin.value, volatilityMax.value) : null,
        signal_days: signalDaysEnabled.value ? Math.max(1, Math.round(signalDays.value || 5)) : null,
      }),
    })
    const data = await resp.json()
    applyScreenStatusResponse(data)
    if (pollTimer) clearInterval(pollTimer)
    pollTimer = setInterval(() => {
      void fetchScreenStatus()
    }, 1000)
  } catch (e: any) {
    screenRunning.value = false
    screenError.value = `启动选股失败: ${e?.message || e}`
  }
}

onMounted(() => {
  loadScreenParamsLocally()
  void initWatchlist()
  void fetchScreenStatus()
})

onBeforeUnmount(() => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
})
</script>

<template>
  <div class="space-y-4">
    <!-- 顶部内部模块 Tab 切换：自选 vs 缠论筛选 -->
    <div class="card rounded-xl border border-ui-hairline bg-ui-surface p-3 sm:p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-ui-hairline pb-3">
        <div class="flex items-center gap-2">
          <div class="inline-flex rounded-lg border border-ui-hairline bg-ui-surface-2 p-0.5">
            <button
              type="button"
              class="rounded-md px-3 py-1.5 text-xs font-semibold transition-all"
              :class="innerTab === 'watchlist' ? 'bg-accent text-white shadow-sm' : 'text-ui-text-2 hover:text-ui-text'"
              @click="innerTab = 'watchlist'"
            >
              自选个股 ({{ watchlist.length }})
            </button>
            <button
              type="button"
              class="rounded-md px-3 py-1.5 text-xs font-semibold transition-all"
              :class="innerTab === 'screened' ? 'bg-emerald-600 text-white shadow-sm' : 'text-ui-text-2 hover:text-ui-text'"
              @click="innerTab = 'screened'"
            >
              缠论筛选 ({{ screenedResults.length }})
            </button>
          </div>
          <span class="text-xs text-ui-text-3 hidden sm:inline">
            支持沪深300 / 中证500 / 中证1000 / 中证2000 成分股多因子 + 缠论买卖点筛选
          </span>
        </div>

        <div class="flex items-center gap-2 text-xs">
          <span class="text-ui-text-3">当前看图:</span>
          <span class="font-bold text-ui-text">{{ selectedName }}</span>
          <span class="font-mono text-ui-text-3">{{ selectedSymbol.replace(/^[a-z]+/, '') }}</span>
          <button
            v-if="!watchlistSymbols.has(selectedSymbol)"
            type="button"
            class="rounded-md border border-emerald-500/50 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/25"
            @click="
              watchlist.unshift({ symbol: selectedSymbol, code: selectedSymbol.replace(/^[a-z]+/, ''), name: selectedName });
              syncWatchlistToBackend()
            "
          >
            + 加入自选
          </button>
        </div>
      </div>

      <!-- Tab 1: 自选个股列表（对齐 ETF 列表页表格风格，点击任意行查看下方最近 K 线图） -->
      <div v-if="innerTab === 'watchlist'" class="space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <div class="relative w-52">
              <input
                v-model="watchSearchQuery"
                type="text"
                placeholder="搜索代码或名称..."
                class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-1 text-xs text-ui-text placeholder:text-ui-text-3 outline-none focus:border-accent"
              >
              <button
                v-if="watchSearchQuery"
                type="button"
                class="absolute right-2 top-1 text-xs text-ui-text-3 hover:text-ui-text"
                @click="watchSearchQuery = ''"
              >
                ✕
              </button>
            </div>
            <span class="text-[11px] text-ui-text-3">点击列表任意行即切换下方最近 K 线图与缠论结构</span>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <div v-if="!showAddInput">
              <button
                type="button"
                class="flex items-center gap-1 rounded-lg border border-dashed border-ui-hairline px-2.5 py-1 text-xs text-ui-text-2 hover:border-accent hover:text-accent transition-all cursor-pointer"
                @click="showAddInput = true"
              >
                + 添加自选股
              </button>
            </div>
            <div v-else class="flex items-center gap-1.5">
              <input
                v-model="addQuery"
                type="text"
                placeholder="输入6位代码 如 600519"
                class="w-40 rounded-md border border-accent bg-ui-surface-2 px-2 py-1 text-xs text-ui-text outline-none focus:ring-1 focus:ring-accent"
                @keydown.enter="handleAddWatchStock"
                @keydown.esc="showAddInput = false"
              />
              <button
                type="button"
                class="rounded-md bg-accent px-2.5 py-1 text-xs text-white font-medium hover:opacity-90 disabled:opacity-50"
                :disabled="addLoading"
                @click="handleAddWatchStock"
              >
                {{ addLoading ? '添加中...' : '确定' }}
              </button>
              <button
                type="button"
                class="text-xs text-ui-text-3 hover:text-ui-text"
                @click="showAddInput = false"
              >
                取消
              </button>
            </div>

            <button
              type="button"
              class="rounded-lg border border-ui-hairline bg-ui-surface-2 px-2.5 py-1 text-xs text-ui-text-2 hover:border-accent hover:text-accent transition-colors cursor-pointer"
              @click="refreshWatchlistQuotes"
            >
              ↻ 刷新报价
            </button>
            <button
              v-if="watchlist.length < 3"
              type="button"
              class="rounded-lg border border-ui-hairline bg-ui-surface-2 px-2.5 py-1 text-xs text-ui-text-3 hover:border-amber-400/50 hover:text-amber-300 transition-colors cursor-pointer"
              title="恢复内置8只核心行业龙头股默认列表"
              @click="resetDefaultWatchlist"
            >
              恢复默认股池
            </button>
          </div>
        </div>
        <div v-if="addError" class="text-xs text-ui-danger">{{ addError }}</div>

        <div class="card rounded-xl border border-ui-hairline bg-ui-surface overflow-hidden">
          <div class="overflow-x-auto">
            <table class="w-full text-left text-xs whitespace-nowrap">
              <thead class="border-b border-ui-hairline bg-ui-surface-2/60 text-ui-text-3">
                <tr>
                  <th class="py-3 px-3 font-semibold cursor-pointer hover:text-ui-text" @click="toggleWatchSort('code')">
                    代码 / 标的 {{ watchSortField === 'code' ? (watchSortOrder === 'desc' ? '↓' : '↑') : '' }}
                  </th>
                  <th class="px-3 py-3 font-semibold text-right">最新价</th>
                  <th class="px-3 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleWatchSort('change_pct')">
                    涨跌幅 {{ watchSortField === 'change_pct' ? (watchSortOrder === 'desc' ? '↓' : '↑') : '' }}
                  </th>
                  <th class="px-3 py-3 font-semibold text-right">今开</th>
                  <th class="px-3 py-3 font-semibold text-right">最高</th>
                  <th class="px-3 py-3 font-semibold text-right">最低</th>
                  <th class="px-3 py-3 font-semibold text-right">昨收</th>
                  <th class="px-3 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleWatchSort('turnover_pct')">
                    换手率 {{ watchSortField === 'turnover_pct' ? (watchSortOrder === 'desc' ? '↓' : '↑') : '' }}
                  </th>
                  <th class="px-3 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleWatchSort('amount_yi')">
                    成交额 {{ watchSortField === 'amount_yi' ? (watchSortOrder === 'desc' ? '↓' : '↑') : '' }}
                  </th>
                  <th class="py-3 pl-3 pr-4 font-semibold text-center">专项操作</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-ui-hairline font-mono">
                <tr
                  v-for="stk in filteredWatchlist"
                  :key="stk.symbol"
                  class="cursor-pointer transition-all"
                  :class="
                    selectedSymbol === stk.symbol
                      ? 'bg-amber-500/15 shadow-[inset_4px_0_0_0_#f59e0b]'
                      : 'hover:bg-ui-surface-2/80'
                  "
                  @click="selectStock(stk.symbol, stk.name, true)"
                >
                  <td class="py-2.5 px-3 font-sans">
                    <div class="flex items-center gap-2">
                      <span
                        class="rounded px-1.5 py-0.5 text-[10px] font-bold"
                        :class="marketBadge(stk.symbol).cls"
                      >
                        {{ marketBadge(stk.symbol).label }}
                      </span>
                      <div>
                        <div class="font-bold text-sm flex items-center gap-1.5" :class="selectedSymbol === stk.symbol ? 'text-amber-300' : 'text-ui-text'">
                          <span>{{ stk.name }}</span>
                          <span
                            v-if="selectedSymbol === stk.symbol"
                            class="rounded border border-amber-400/50 bg-amber-500/20 px-1.5 py-0 text-[10px] font-semibold text-amber-300"
                          >
                            已选中
                          </span>
                        </div>
                        <div class="font-mono text-xs text-ui-text-3">{{ stk.code }}</div>
                      </div>
                    </div>
                  </td>
                  <td
                    class="px-3 py-2.5 text-right font-bold text-sm tabular-nums"
                    :class="(stk.change_pct ?? 0) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
                  >
                    {{ stk.last_price != null && stk.last_price > 0 ? `¥${Number(stk.last_price).toFixed(2)}` : '—' }}
                  </td>
                  <td
                    class="px-3 py-2.5 text-right font-bold tabular-nums"
                    :class="(stk.change_pct ?? 0) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
                  >
                    {{ stk.change_pct != null ? `${stk.change_pct >= 0 ? '+' : ''}${Number(stk.change_pct).toFixed(2)}%` : '—' }}
                  </td>
                  <td class="px-3 py-2.5 text-right text-ui-text-2 tabular-nums">{{ fmtOptPx(stk.open) }}</td>
                  <td class="px-3 py-2.5 text-right text-ui-text-2 tabular-nums">{{ fmtOptPx(stk.high) }}</td>
                  <td class="px-3 py-2.5 text-right text-ui-text-2 tabular-nums">{{ fmtOptPx(stk.low) }}</td>
                  <td class="px-3 py-2.5 text-right text-ui-text-3 tabular-nums">{{ fmtOptPx(stk.prev_close) }}</td>
                  <td class="px-3 py-2.5 text-right text-amber-300 tabular-nums">
                    {{ stk.turnover_pct != null ? `${Number(stk.turnover_pct).toFixed(2)}%` : '—' }}
                  </td>
                  <td class="px-3 py-2.5 text-right text-ui-text font-medium tabular-nums font-sans">
                    {{ stk.amount_yi != null && stk.amount_yi > 0 ? `${Number(stk.amount_yi).toFixed(2)} 亿` : '—' }}
                  </td>
                  <td class="py-2.5 pl-3 pr-4 text-center font-sans" @click.stop>
                    <div class="flex items-center justify-center gap-2">
                      <button
                        type="button"
                        class="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/20 transition-all flex items-center gap-1 cursor-pointer"
                        @click="selectStock(stk.symbol, stk.name, true)"
                      >
                        <span>📊</span>
                        <span>最近K线</span>
                      </button>
                      <a
                        :href="baiduStockUrl(stk.code, stk.name)"
                        target="_blank"
                        rel="noopener noreferrer"
                        class="text-ui-text-3 hover:text-accent text-xs p-1"
                        title="在百度股市通中查看行情"
                      >
                        ↗
                      </a>
                      <button
                        type="button"
                        class="text-ui-text-3 hover:text-ui-danger text-xs px-1"
                        title="从自选移出"
                        @click="handleRemoveWatchStock(stk.symbol, $event)"
                      >
                        ✕
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="!filteredWatchlist.length" class="p-8 text-center text-xs text-ui-text-3">
            没有找到匹配的自选个股。
          </div>
        </div>
      </div>

      <!-- Tab 2: 缠论筛选条件与结果 -->
      <div v-else class="space-y-4">
        <!-- 第一排：选股范围 & 缠论周期/买点 -->
        <div class="grid gap-3 md:grid-cols-3">
          <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/70 p-2.5 space-y-1.5">
            <div class="text-[11px] font-semibold text-ui-text-3">选股范围（可多选）</div>
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="u in UNIVERSE_OPTIONS"
                :key="u.key"
                type="button"
                class="cursor-pointer rounded-md border px-2.5 py-1 text-xs font-medium transition-colors"
                :class="
                  selectedUniverses.includes(u.key)
                    ? 'border-accent bg-accent/20 text-accent'
                    : 'border-ui-hairline bg-ui-surface text-ui-text-2 hover:text-ui-text'
                "
                @click="toggleSelection('universes', u.key)"
              >
                {{ u.label }}
              </button>
            </div>
          </div>

          <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/70 p-2.5 space-y-1.5">
            <div class="text-[11px] font-semibold text-ui-text-3">缠论周期（可多选）</div>
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="p in PERIOD_OPTIONS"
                :key="p.key"
                type="button"
                class="cursor-pointer rounded-md border px-2.5 py-1 text-xs font-medium transition-colors"
                :class="
                  selectedPeriods.includes(p.key)
                    ? 'border-emerald-500/60 bg-emerald-500/20 text-emerald-300'
                    : 'border-ui-hairline bg-ui-surface text-ui-text-2 hover:text-ui-text'
                "
                @click="toggleSelection('periods', p.key)"
              >
                {{ p.label }}
              </button>
            </div>
          </div>

          <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/70 p-2.5 space-y-1.5">
            <div class="text-[11px] font-semibold text-ui-text-3">缠论买点类型（可多选）</div>
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="b in BUY_OPTIONS"
                :key="b.key"
                type="button"
                class="cursor-pointer rounded-md border px-2.5 py-1 text-xs font-medium transition-colors"
                :class="
                  selectedBuyTypes.includes(b.key)
                    ? 'border-emerald-500/60 bg-emerald-500/20 text-emerald-300'
                    : 'border-ui-hairline bg-ui-surface text-ui-text-2 hover:text-ui-text'
                "
                @click="toggleSelection('buy_types', b.key)"
              >
                {{ b.label }}
              </button>
            </div>
          </div>
        </div>

        <!-- 第二排：放量(1x-5x)、换手率、波动率、几日内出现信号 滑动筛选 -->
        <div class="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <!-- 较前一日放量倍数滑动区间 -->
          <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/70 p-3 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <label class="inline-flex items-center gap-1.5 font-semibold text-ui-text cursor-pointer">
                <input v-model="volRatioEnabled" type="checkbox" class="h-3.5 w-3.5 accent-accent">
                <span>放量（较前一日）</span>
              </label>
              <span class="font-mono text-accent font-semibold">
                {{ volRatioEnabled ? `${Math.min(volRatioMin, volRatioMax).toFixed(1)}x - ${Math.max(volRatioMin, volRatioMax).toFixed(1)}x` : '不限' }}
              </span>
            </div>
            <div class="chan-dual-range" :class="{ 'opacity-40 pointer-events-none': !volRatioEnabled }">
              <div class="chan-dual-track" />
              <div class="chan-dual-fill bg-accent" :style="trackStyle(volRatioMin, volRatioMax, 0.2, 10)" />
              <input
                v-model.number="volRatioMin"
                type="range"
                min="0.2"
                max="10"
                step="0.1"
                @input="clampRangeField('volRatio')"
              >
              <input
                v-model.number="volRatioMax"
                type="range"
                min="0.2"
                max="10"
                step="0.1"
                @input="clampRangeField('volRatio')"
              >
            </div>
            <div class="flex items-center justify-between gap-2 text-[11px] text-ui-text-3">
              <div class="flex items-center gap-1">
                <span>最小</span>
                <input
                  v-model.number="volRatioMin"
                  :disabled="!volRatioEnabled"
                  type="number"
                  step="0.1"
                  min="0.1"
                  max="20"
                  class="w-14 rounded border border-ui-hairline bg-ui-surface px-1.5 py-0.5 font-mono text-ui-text-2"
                >
                <span>x</span>
              </div>
              <button
                type="button"
                class="text-[10px] text-accent hover:underline"
                @click="volRatioEnabled = true; volRatioMin = 1.0; volRatioMax = 5.0"
              >
                默认 1x-5x
              </button>
              <div class="flex items-center gap-1">
                <span>最大</span>
                <input
                  v-model.number="volRatioMax"
                  :disabled="!volRatioEnabled"
                  type="number"
                  step="0.1"
                  min="0.1"
                  max="20"
                  class="w-14 rounded border border-ui-hairline bg-ui-surface px-1.5 py-0.5 font-mono text-ui-text-2"
                >
                <span>x</span>
              </div>
            </div>
          </div>

          <!-- 换手率滑动区间 -->
          <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/70 p-3 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <label class="inline-flex items-center gap-1.5 font-semibold text-ui-text cursor-pointer">
                <input v-model="turnoverEnabled" type="checkbox" class="h-3.5 w-3.5 accent-amber-400">
                <span>换手率</span>
              </label>
              <span class="font-mono text-amber-400 font-semibold">
                {{ turnoverEnabled ? `${Math.min(turnoverMin, turnoverMax).toFixed(1)}% - ${Math.max(turnoverMin, turnoverMax).toFixed(1)}%` : '不限' }}
              </span>
            </div>
            <div class="chan-dual-range" :class="{ 'opacity-40 pointer-events-none': !turnoverEnabled }">
              <div class="chan-dual-track" />
              <div class="chan-dual-fill bg-amber-400" :style="trackStyle(turnoverMin, turnoverMax, 0, 40)" />
              <input
                v-model.number="turnoverMin"
                type="range"
                min="0"
                max="40"
                step="0.5"
                @input="clampRangeField('turnover')"
              >
              <input
                v-model.number="turnoverMax"
                type="range"
                min="0"
                max="40"
                step="0.5"
                @input="clampRangeField('turnover')"
              >
            </div>
            <div class="flex items-center justify-between gap-2 text-[11px] text-ui-text-3">
              <div class="flex items-center gap-1">
                <span>最小</span>
                <input
                  v-model.number="turnoverMin"
                  :disabled="!turnoverEnabled"
                  type="number"
                  step="0.5"
                  min="0"
                  max="100"
                  class="w-14 rounded border border-ui-hairline bg-ui-surface px-1.5 py-0.5 font-mono text-ui-text-2"
                >
                <span>%</span>
              </div>
              <div class="flex items-center gap-1">
                <span>最大</span>
                <input
                  v-model.number="turnoverMax"
                  :disabled="!turnoverEnabled"
                  type="number"
                  step="0.5"
                  min="0"
                  max="100"
                  class="w-14 rounded border border-ui-hairline bg-ui-surface px-1.5 py-0.5 font-mono text-ui-text-2"
                >
                <span>%</span>
              </div>
            </div>
          </div>

          <!-- 波动率滑动区间 -->
          <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/70 p-3 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <label class="inline-flex items-center gap-1.5 font-semibold text-ui-text cursor-pointer">
                <input v-model="volatilityEnabled" type="checkbox" class="h-3.5 w-3.5 accent-emerald-400">
                <span>波动率 (20日年化)</span>
              </label>
              <span class="font-mono text-emerald-400 font-semibold">
                {{ volatilityEnabled ? `${Math.min(volatilityMin, volatilityMax)}% - ${Math.max(volatilityMin, volatilityMax)}%` : '不限' }}
              </span>
            </div>
            <div class="chan-dual-range" :class="{ 'opacity-40 pointer-events-none': !volatilityEnabled }">
              <div class="chan-dual-track" />
              <div class="chan-dual-fill bg-emerald-400" :style="trackStyle(volatilityMin, volatilityMax, 0, 150)" />
              <input
                v-model.number="volatilityMin"
                type="range"
                min="0"
                max="150"
                step="1"
                @input="clampRangeField('volatility')"
              >
              <input
                v-model.number="volatilityMax"
                type="range"
                min="0"
                max="150"
                step="1"
                @input="clampRangeField('volatility')"
              >
            </div>
            <div class="flex items-center justify-between gap-2 text-[11px] text-ui-text-3">
              <div class="flex items-center gap-1">
                <span>最小</span>
                <input
                  v-model.number="volatilityMin"
                  :disabled="!volatilityEnabled"
                  type="number"
                  step="1"
                  min="0"
                  max="300"
                  class="w-14 rounded border border-ui-hairline bg-ui-surface px-1.5 py-0.5 font-mono text-ui-text-2"
                >
                <span>%</span>
              </div>
              <div class="flex items-center gap-1">
                <span>最大</span>
                <input
                  v-model.number="volatilityMax"
                  :disabled="!volatilityEnabled"
                  type="number"
                  step="1"
                  min="0"
                  max="300"
                  class="w-14 rounded border border-ui-hairline bg-ui-surface px-1.5 py-0.5 font-mono text-ui-text-2"
                >
                <span>%</span>
              </div>
            </div>
          </div>

          <!-- 几日内出现信号滑动选择 -->
          <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/70 p-3 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <label class="inline-flex items-center gap-1.5 font-semibold text-ui-text cursor-pointer">
                <input v-model="signalDaysEnabled" type="checkbox" class="h-3.5 w-3.5 accent-cyan-400">
                <span>几日内出现信号</span>
              </label>
              <span class="font-mono text-cyan-300 font-semibold">
                {{ signalDaysEnabled ? `近 ${signalDays} 个交易日` : '不限' }}
              </span>
            </div>
            <div class="chan-dual-range" :class="{ 'opacity-40 pointer-events-none': !signalDaysEnabled }">
              <div class="chan-dual-track" />
              <div
                class="chan-dual-fill bg-cyan-400"
                :style="trackStyle(1, Math.min(30, Math.max(1, signalDays)), 1, 30)"
              />
              <input
                v-model.number="signalDays"
                type="range"
                min="1"
                max="30"
                step="1"
              >
            </div>
            <div class="flex items-center justify-between gap-2 text-[11px] text-ui-text-3">
              <div class="flex items-center gap-1">
                <span>近</span>
                <input
                  v-model.number="signalDays"
                  :disabled="!signalDaysEnabled"
                  type="number"
                  step="1"
                  min="1"
                  max="60"
                  class="w-12 rounded border border-ui-hairline bg-ui-surface px-1.5 py-0.5 font-mono text-ui-text-2"
                >
                <span>日</span>
              </div>
              <div class="flex items-center gap-1">
                <button
                  v-for="preset in [1, 3, 5, 10]"
                  :key="preset"
                  type="button"
                  class="rounded px-1.5 py-0.5 text-[10px] font-mono transition-colors cursor-pointer"
                  :class="signalDaysEnabled && signalDays === preset ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40' : 'text-ui-text-3 hover:text-cyan-300'"
                  @click="signalDaysEnabled = true; signalDays = preset"
                >
                  {{ preset === 1 ? '当日' : `${preset}日` }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- 扫描触发栏与进度条 -->
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-ui-hairline bg-ui-surface-2/50 px-3 py-2">
          <div class="flex-1 min-w-[220px] space-y-1">
            <div class="flex items-center gap-2 text-xs">
              <span v-if="screenRunning" class="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-emerald-400 border-t-transparent" />
              <span class="text-ui-text-2">{{ screenStage }}</span>
            </div>
            <div v-if="screenRunning || screenPercent > 0" class="h-1.5 w-full overflow-hidden rounded-full bg-ui-surface">
              <div
                class="h-full bg-emerald-500 transition-all duration-300"
                :style="{ width: `${screenPercent}%` }"
              />
            </div>
            <div v-if="screenStats.total_universe != null" class="text-[11px] text-ui-text-3 font-mono">
              指数池 {{ screenStats.total_universe }} → 换手率初筛 {{ screenStats.after_turnover ?? '-' }} → 放量/波动率 {{ screenStats.after_vol_filters ?? '-' }} → 命中 {{ screenStats.matched_count ?? screenedResults.length }} 只
              <span v-if="screenStats.updated_at"> ({{ screenStats.updated_at }})</span>
            </div>
            <div v-if="screenError" class="text-xs text-ui-danger">{{ screenError }}</div>
          </div>

          <button
            type="button"
            class="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-emerald-500 disabled:opacity-50 cursor-pointer transition-colors"
            :disabled="screenRunning"
            @click="startScreening"
          >
            {{ screenRunning ? `筛选中 ${screenPercent}%` : '开始缠论选股' }}
          </button>
        </div>

        <!-- 筛选结果表格（对齐 ETF 列表页表格风格） -->
        <div v-if="screenedResults.length > 0" class="space-y-2.5">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="relative w-56">
              <input
                v-model="screenSearchQuery"
                type="text"
                placeholder="筛选结果搜索代码、名称或指数..."
                class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-1 text-xs text-ui-text placeholder:text-ui-text-3 outline-none focus:border-accent"
              >
              <button
                v-if="screenSearchQuery"
                type="button"
                class="absolute right-2 top-1 text-xs text-ui-text-3 hover:text-ui-text"
                @click="screenSearchQuery = ''"
              >
                ✕
              </button>
            </div>
            <span class="text-[11px] text-ui-text-3">共命中 {{ filteredScreenedResults.length }} 只 · 点击任意行查看最近 K 线图</span>
          </div>

          <div class="card rounded-xl border border-ui-hairline bg-ui-surface overflow-hidden">
            <div class="overflow-x-auto">
              <table class="w-full text-left text-xs whitespace-nowrap">
                <thead class="border-b border-ui-hairline bg-ui-surface-2/60 text-ui-text-3">
                  <tr>
                    <th class="py-3 px-3 font-semibold cursor-pointer hover:text-ui-text" @click="toggleScreenSort('code')">
                      代码 / 标的 {{ screenSortField === 'code' ? (screenSortOrder === 'desc' ? '↓' : '↑') : '' }}
                    </th>
                    <th class="px-2 py-3 font-semibold">所属范围</th>
                    <th class="px-2 py-3 font-semibold">缠论买点</th>
                    <th class="px-3 py-3 font-semibold text-right">最新价</th>
                    <th class="px-3 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleScreenSort('change_pct')">
                      涨跌幅 {{ screenSortField === 'change_pct' ? (screenSortOrder === 'desc' ? '↓' : '↑') : '' }}
                    </th>
                    <th class="px-2 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleScreenSort('vol_ratio')">
                      放量 {{ screenSortField === 'vol_ratio' ? (screenSortOrder === 'desc' ? '↓' : '↑') : '' }}
                    </th>
                    <th class="px-2 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleScreenSort('turnover_pct')">
                      换手率 {{ screenSortField === 'turnover_pct' ? (screenSortOrder === 'desc' ? '↓' : '↑') : '' }}
                    </th>
                    <th class="px-2 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleScreenSort('volatility_pct')">
                      波动率 {{ screenSortField === 'volatility_pct' ? (screenSortOrder === 'desc' ? '↓' : '↑') : '' }}
                    </th>
                    <th class="px-2 py-3 font-semibold text-right cursor-pointer hover:text-ui-text" @click="toggleScreenSort('amount_yi')">
                      成交额 {{ screenSortField === 'amount_yi' ? (screenSortOrder === 'desc' ? '↓' : '↑') : '' }}
                    </th>
                    <th class="px-2 py-3 font-semibold text-right">目标1 / 止损</th>
                    <th class="py-3 pl-3 pr-4 font-semibold text-center">专项操作</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-ui-hairline font-mono">
                  <tr
                    v-for="item in filteredScreenedResults"
                    :key="item.symbol"
                    class="cursor-pointer transition-all"
                    :class="
                      selectedSymbol === item.symbol
                        ? 'bg-amber-500/15 shadow-[inset_4px_0_0_0_#f59e0b]'
                        : 'hover:bg-ui-surface-2/80'
                    "
                    @click="selectStock(item.symbol, item.name, true)"
                  >
                    <td class="py-2.5 px-3 font-sans">
                      <div class="flex items-center gap-2">
                        <span class="rounded px-1.5 py-0.5 text-[10px] font-bold" :class="marketBadge(item.symbol).cls">
                          {{ marketBadge(item.symbol).label }}
                        </span>
                        <div>
                          <div class="font-bold text-sm flex items-center gap-1.5" :class="selectedSymbol === item.symbol ? 'text-amber-300' : 'text-ui-text'">
                            <span>{{ item.name }}</span>
                            <span
                              v-if="selectedSymbol === item.symbol"
                              class="rounded border border-amber-400/50 bg-amber-500/20 px-1.5 py-0 text-[10px] font-semibold text-amber-300"
                            >
                              已选中
                            </span>
                          </div>
                          <div class="font-mono text-xs text-ui-text-3">{{ item.code }}</div>
                        </div>
                      </div>
                    </td>
                    <td class="px-2 py-2.5 font-sans">
                      <div class="flex flex-wrap gap-1">
                        <span
                          v-for="u in item.universes"
                          :key="u"
                          class="rounded bg-ui-surface-2 px-1.5 py-0.5 text-[10px] text-ui-text-2 border border-ui-hairline"
                        >
                          {{ u }}
                        </span>
                      </div>
                    </td>
                    <td class="px-2 py-2.5 font-sans">
                      <div class="flex flex-wrap gap-1">
                        <span
                          v-for="sig in item.matched_signals"
                          :key="`${sig.period}_${sig.signal_type}`"
                          class="rounded border border-emerald-500/40 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300"
                          :title="`${sig.signal_date} ${sig.desc || ''}`"
                        >
                          {{ sig.period_label }} · {{ sig.signal_label }}<template v-if="sig.days_ago != null"> ({{ sig.days_ago === 0 ? '当日' : `${sig.days_ago}日前` }})</template>
                        </span>
                      </div>
                      <div class="mt-0.5 font-mono text-[10px] text-ui-text-3">{{ item.signal_date }}</div>
                    </td>
                    <td
                      class="px-3 py-2.5 text-right font-bold text-sm tabular-nums"
                      :class="item.change_pct >= 0 ? 'text-ui-danger' : 'text-ui-success'"
                    >
                      ¥{{ Number(item.last_price).toFixed(2) }}
                    </td>
                    <td
                      class="px-3 py-2.5 text-right font-bold tabular-nums"
                      :class="item.change_pct >= 0 ? 'text-ui-danger' : 'text-ui-success'"
                    >
                      {{ item.change_pct >= 0 ? '+' : '' }}{{ Number(item.change_pct).toFixed(2) }}%
                    </td>
                    <td class="px-2 py-2.5 text-right font-semibold text-accent tabular-nums">
                      {{ item.vol_ratio }}x
                    </td>
                    <td class="px-2 py-2.5 text-right text-amber-300 tabular-nums">
                      {{ item.turnover_pct }}%
                    </td>
                    <td class="px-2 py-2.5 text-right text-emerald-300 tabular-nums">
                      {{ item.volatility_pct }}%
                    </td>
                    <td class="px-2 py-2.5 text-right text-ui-text font-medium tabular-nums font-sans">
                      {{ item.amount_yi != null && item.amount_yi > 0 ? `${Number(item.amount_yi).toFixed(2)} 亿` : '—' }}
                    </td>
                    <td class="px-2 py-2.5 text-right text-[11px] tabular-nums">
                      <div v-if="item.target1" class="text-emerald-400">¥{{ Number(item.target1).toFixed(2) }}</div>
                      <div v-if="item.stop_loss" class="text-rose-400">¥{{ Number(item.stop_loss).toFixed(2) }}</div>
                    </td>
                    <td class="py-2.5 pl-3 pr-4 text-center font-sans" @click.stop>
                      <div class="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          class="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2 py-1 text-[11px] font-semibold text-emerald-300 hover:bg-emerald-500/20 transition-all cursor-pointer"
                          @click="selectStock(item.symbol, item.name, true)"
                        >
                          📊 最近K线
                        </button>
                        <button
                          type="button"
                          class="rounded border px-2 py-1 text-[11px] font-medium transition-colors"
                          :class="
                            watchlistSymbols.has(item.symbol)
                              ? 'border-ui-hairline bg-ui-surface-2 text-ui-text-3'
                              : 'border-amber-500/50 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25'
                          "
                          @click="addScreenedToWatchlist(item, $event)"
                        >
                          {{ watchlistSymbols.has(item.symbol) ? '已自选' : '+ 自选' }}
                        </button>
                        <a
                          :href="baiduStockUrl(item.code, item.name)"
                          target="_blank"
                          rel="noopener noreferrer"
                          class="text-ui-text-3 hover:text-accent text-xs p-1"
                          title="在百度股市通中查看行情"
                        >
                          ↗
                        </a>
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
        <div
          v-else-if="!screenRunning"
          class="rounded-lg border border-dashed border-ui-hairline py-6 text-center text-xs text-ui-text-3"
        >
          暂无命中结果，可调整筛选区间后点击「开始缠论选股」
        </div>
      </div>
    </div>

    <!-- 共用交互式缠论 K 线工作台（日/30/5、笔/中枢/买卖点、水平线/线段/矩形画图） -->
    <div ref="chartSectionEl">
      <ChanAnalysisWorkbench
        :standalone-chart="true"
        :external-symbol="selectedSymbol"
        :external-stock-name="selectedName"
      />
    </div>
  </div>
</template>

<style scoped>
.chan-dual-range {
  position: relative;
  height: 22px;
  display: flex;
  align-items: center;
}
.chan-dual-track {
  position: absolute;
  left: 0;
  right: 0;
  height: 4px;
  border-radius: 9999px;
  background: rgba(148, 163, 184, 0.25);
}
.chan-dual-fill {
  position: absolute;
  height: 4px;
  border-radius: 9999px;
  pointer-events: none;
}
.chan-dual-range input[type='range'] {
  position: absolute;
  left: 0;
  width: 100%;
  margin: 0;
  background: transparent;
  pointer-events: none;
  -webkit-appearance: none;
  appearance: none;
}
.chan-dual-range input[type='range']::-webkit-slider-thumb {
  pointer-events: auto;
  width: 14px;
  height: 14px;
  border-radius: 9999px;
  background: #f8fafc;
  border: 2px solid #38bdf8;
  cursor: pointer;
  -webkit-appearance: none;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.5);
}
.chan-dual-range input[type='range']::-moz-range-thumb {
  pointer-events: auto;
  width: 14px;
  height: 14px;
  border-radius: 9999px;
  background: #f8fafc;
  border: 2px solid #38bdf8;
  cursor: pointer;
}
</style>
