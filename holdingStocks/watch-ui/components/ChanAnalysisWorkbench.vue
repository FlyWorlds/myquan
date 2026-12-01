<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import * as echarts from 'echarts'
import { isEtf, priceDigits, fmtPrice, fmtNum } from '~/utils/format'

interface StockItem {
  symbol: string
  code: string
  name: string
  last_price?: number
  change_pct?: number
  monitored?: boolean
}

interface DrawingItem {
  id: string
  type: 'hline' | 'segment' | 'rect' | 'target' | 'arrow_up' | 'arrow_down' | 'label'
  price: number
  date?: string
  // 两点图形起终点坐标（线段 / 矩形）
  startDate?: string
  startPrice?: number
  endDate?: string
  endPrice?: number
  text?: string
  color: string
}

const DEFAULT_STOCKS: StockItem[] = [
  { symbol: 'sh510300', code: '510300', name: '沪深300ETF' },
  { symbol: 'sh510500', code: '510500', name: '中证500ETF' },
  { symbol: 'sz159915', code: '159915', name: '创业板ETF' },
  { symbol: 'sh588000', code: '588000', name: '科创50ETF' },
  { symbol: 'sh512480', code: '512480', name: '半导体ETF' },
  { symbol: 'sh512880', code: '512880', name: '证券ETF' },
  { symbol: 'sh512010', code: '512010', name: '医药ETF' },
  { symbol: 'sh518880', code: '518880', name: '黄金ETF' },
  { symbol: 'sh513130', code: '513130', name: '恒生科技ETF' },
  { symbol: 'sh513100', code: '513100', name: '纳指ETF' },
]

const props = withDefaults(defineProps<{
  externalSymbol?: string
  externalStockName?: string
  standaloneChart?: boolean
}>(), {
  externalSymbol: '',
  externalStockName: '',
  standaloneChart: false,
})

const route = useRoute()
const stockPool = ref<StockItem[]>([])
const currentSymbol = ref<string>(props.externalSymbol || 'sh510300')
const currentPeriod = ref<'daily' | '30m' | 'intraday'>('daily')

// 调色盘与画图工具状态
const DRAW_COLORS = [
  { label: '亮金', value: '#f59e0b' },
  { label: '多头红', value: '#ef4444' },
  { label: '空头绿', value: '#10b981' },
  { label: '科技蓝', value: '#38bdf8' },
  { label: '缠论紫', value: '#a855f7' },
  { label: '纯净白', value: '#e5e7eb' },
]
const selectedColor = ref<string>('#f59e0b')

type ToolMode = 'pan' | 'hline' | 'segment' | 'rect' | 'target' | 'arrow_up' | 'arrow_down' | 'label'
const activeTool = ref<ToolMode>('pan')
const userDrawings = ref<DrawingItem[]>([])
// 两点图形（线段 / 矩形）绘制暂存状态（记录选定的起点坐标）
const segmentStartPoint = ref<{ date: string; price: number } | null>(null)

function hexToRgba(hex: string, alpha: number): string {
  const clean = (hex || '#f59e0b').replace('#', '').trim()
  if (clean.length === 3) {
    const r = parseInt(clean[0] + clean[0], 16)
    const g = parseInt(clean[1] + clean[1], 16)
    const b = parseInt(clean[2] + clean[2], 16)
    return `rgba(${r}, ${g}, ${b}, ${alpha})`
  }
  if (clean.length === 6) {
    const r = parseInt(clean.slice(0, 2), 16)
    const g = parseInt(clean.slice(2, 4), 16)
    const b = parseInt(clean.slice(4, 6), 16)
    if (!Number.isNaN(r) && !Number.isNaN(g) && !Number.isNaN(b)) {
      return `rgba(${r}, ${g}, ${b}, ${alpha})`
    }
  }
  return `rgba(245, 158, 11, ${alpha})`
}

function isWhiteColor(hex: string): boolean {
  const c = String(hex || '').toLowerCase().replace('#', '').trim()
  return c === 'ffffff' || c === 'fff' || c === 'e5e7eb' || c === 'f3f4f6' || c === 'f8fafc'
}

function getDrawingTextColor(col: string): string {
  return isWhiteColor(col) ? '#9ca3af' : col
}

// 搜索/添加股票输入
const showAddInput = ref(false)
const addQuery = ref('')
const addLoading = ref(false)
const addError = ref('')

// 图表数据状态
const loading = ref(false)
const refreshing = ref(false)
const chartData = ref<any>(null)
const errorMsg = ref('')

// 定时刷新与新信号提醒状态
const REFRESH_STORAGE_KEY = 'chan_etf_auto_refresh_sec'
const NOTIFY_STORAGE_KEY = 'chan_etf_desktop_notify'
const LAYERS_STORAGE_KEY = 'chan_auto_draw_layers'
const autoRefreshSec = ref<number>(15)
const countdownSec = ref<number>(15)
const lastUpdatedAt = ref<string>('')
const desktopNotifyEnabled = ref(false)
const showBiLayer = ref(true)
const showZsLayer = ref(true)
const showSignalLayer = ref(true)
const signalAlert = ref<{
  symbol: string
  name: string
  code: string
  period: string
  label: string
  date: string
  desc: string
  detectedAt: string
} | null>(null)
const lastSeenMarkers = new Map<string, string>()
let chartRequestSeq = 0
let autoRefreshTimer: ReturnType<typeof setInterval> | null = null
let poolRefreshTick = 0

const chartEl = ref<HTMLDivElement | null>(null)
let myChart: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null

// 当前选中标的
const currentStock = computed(() => {
  if (props.standaloneChart) {
    return {
      symbol: currentSymbol.value,
      code: currentSymbol.value.replace(/^[a-z]+/, ''),
      name: chartData.value?.name || props.externalStockName || currentSymbol.value,
    }
  }
  return (
    stockPool.value.find((s) => s.symbol === currentSymbol.value) || {
      symbol: currentSymbol.value,
      code: currentSymbol.value.replace(/^[a-z]+/, ''),
      name: chartData.value?.name || currentSymbol.value,
    }
  )
})

// 标的价格显示精度：ETF 基金自动保留 3 位小数，普通股票保留 2 位小数
const pricePrecision = computed(() => priceDigits(currentSymbol.value, currentStock.value?.name))

// 微信监听状态与多选推送配置
const monitorStatus = ref<any>(null)
const testPushMsg = ref('')
const PUSH_PERIOD_OPTIONS = [
  { key: 'intraday', label: '5分钟', short: '5m' },
  { key: '30m', label: '30分钟', short: '30m' },
  { key: 'daily', label: '日K', short: '日K' },
] as const
const PUSH_SIGNAL_OPTIONS = [
  { key: 'buy1', label: '1买', side: 'buy' },
  { key: 'buy2', label: '2买', side: 'buy' },
  { key: 'buy3', label: '3买', side: 'buy' },
  { key: 'sell1', label: '1卖', side: 'sell' },
  { key: 'sell2', label: '2卖', side: 'sell' },
  { key: 'sell3', label: '3卖', side: 'sell' },
] as const
const pushPeriods = ref<string[]>(['30m', 'daily'])
const pushSignalTypes = ref<string[]>(['buy1', 'buy2', 'buy3', 'sell1', 'sell2', 'sell3'])
const pushConfigSaving = ref(false)
const pushConfigMsg = ref('')

const pushPeriodsLabel = computed(() => {
  const active = PUSH_PERIOD_OPTIONS.filter((o) => pushPeriods.value.includes(o.key)).map((o) => o.short)
  return active.length ? active.join('+') : '30m+日K'
})

// 初始化与持久化 ETF 池
function initStockPool() {
  if (!import.meta.client) return
  try {
    const raw = localStorage.getItem('user_chan_etf_pool')
    if (raw) {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed) && parsed.length > 0) {
        stockPool.value = parsed
        currentSymbol.value = stockPool.value[0].symbol
      }
    }
  } catch (e) {
    console.warn('Failed to load chan ETF pool from localStorage', e)
  }
  if (!stockPool.value.length) {
    stockPool.value = [...DEFAULT_STOCKS]
    currentSymbol.value = stockPool.value[0].symbol
    saveStockPool({ syncRemote: false })
  }

  // 若路由指定了标的参数，优先切换
  if (route.query.symbol) {
    const sym = String(route.query.symbol).toLowerCase().trim()
    if (sym) {
      if (!stockPool.value.some((s) => s.symbol === sym)) {
        stockPool.value.unshift({
          symbol: sym,
          code: sym.replace(/^[a-z]+/, ''),
          name: sym,
        })
        saveStockPool({ syncRemote: false })
      }
      currentSymbol.value = sym
    }
  }
  void syncPoolWithBackend()
}

async function syncPoolWithBackend() {
  if (!import.meta.client) return
  try {
    const resp = await fetch('/api/strategy2/chan-pool')
    const data = await resp.json()
    if (data?.status !== 'ok' || !Array.isArray(data.pool)) return
    if (data.from_default) {
      // 远端尚未保存自定义池时，把浏览器里已自选的关注持仓池同步给后端监听
      await pushPoolToBackend(stockPool.value)
    } else if (data.pool.length > 0) {
      const existingBySym = new Map(stockPool.value.map((s) => [s.symbol, s]))
      const merged: StockItem[] = data.pool.map((item: StockItem) => ({
        ...item,
        last_price: existingBySym.get(item.symbol)?.last_price ?? item.last_price,
        change_pct: existingBySym.get(item.symbol)?.change_pct ?? item.change_pct,
      }))
      // 保留路由临时带入的标的
      const routeSym = route.query.symbol ? String(route.query.symbol).toLowerCase().trim() : ''
      if (routeSym && !merged.some((s) => s.symbol === routeSym)) {
        const existingRoute = existingBySym.get(routeSym)
        merged.unshift(existingRoute ? { ...existingRoute } : { symbol: routeSym, code: routeSym.replace(/^[a-z]+/, ''), name: routeSym })
        await pushPoolToBackend(merged)
      }
      stockPool.value = merged
      if (!merged.some((s) => s.symbol === currentSymbol.value)) {
        currentSymbol.value = merged[0].symbol
        void loadChartData()
      }
      localStorage.setItem('user_chan_etf_pool', JSON.stringify(merged))
    }
  } catch {
    /* ignore */
  } finally {
    void fetchMonitorStatus()
  }
}

async function pushPoolToBackend(pool: StockItem[]) {
  try {
    const resp = await fetch('/api/strategy2/chan-pool', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        pool: pool.map((s) => ({
          symbol: s.symbol,
          code: s.code,
          name: s.name,
          monitored: s.monitored !== false,
        })),
      }),
    })
    const data = await resp.json()
    if (data?.status === 'ok' && monitorStatus.value) {
      const monitoredCount = pool.filter((s) => s.monitored !== false).length
      monitorStatus.value = {
        ...monitorStatus.value,
        pool_size: pool.length,
        monitored_count: monitoredCount,
      }
    }
  } catch {
    /* ignore */
  }
}

const isCurrentMonitored = computed(() => currentStock.value?.monitored !== false)

function toggleCurrentStockMonitored() {
  const nextVal = !isCurrentMonitored.value
  const idx = stockPool.value.findIndex((s) => s.symbol === currentSymbol.value)
  if (idx >= 0) {
    stockPool.value[idx] = { ...stockPool.value[idx], monitored: nextVal }
  } else {
    stockPool.value.unshift({
      symbol: currentSymbol.value,
      code: currentStock.value.code,
      name: currentStock.value.name,
      monitored: nextVal,
    })
  }
  saveStockPool()
}

async function fetchMonitorStatus() {
  try {
    const resp = await fetch('/api/strategy2/chan-monitor/status')
    const data = await resp.json()
    if (data?.status === 'ok') {
      monitorStatus.value = data
      if (Array.isArray(data.periods) && data.periods.length && !pushConfigSaving.value) {
        pushPeriods.value = data.periods
      }
      if (Array.isArray(data.signal_types) && !pushConfigSaving.value) {
        pushSignalTypes.value = data.signal_types
      }
    }
  } catch {
    /* ignore */
  }
}

async function savePushConfig() {
  pushConfigSaving.value = true
  pushConfigMsg.value = '保存中…'
  if (import.meta.client) {
    try {
      localStorage.setItem(
        'chan_signal_push_config',
        JSON.stringify({ periods: pushPeriods.value, signal_types: pushSignalTypes.value }),
      )
    } catch {
      /* ignore */
    }
  }
  try {
    const resp = await fetch('/api/strategy2/chan-monitor/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        periods: pushPeriods.value,
        signal_types: pushSignalTypes.value,
      }),
    })
    const data = await resp.json()
    if (data?.status === 'ok') {
      pushPeriods.value = data.periods || pushPeriods.value
      pushSignalTypes.value = data.signal_types || pushSignalTypes.value
      pushConfigMsg.value = '已保存'
      if (monitorStatus.value) {
        monitorStatus.value = {
          ...monitorStatus.value,
          periods: pushPeriods.value,
          signal_types: pushSignalTypes.value,
        }
      }
    } else {
      pushConfigMsg.value = data?.error || '保存失败'
    }
  } catch {
    pushConfigMsg.value = '保存失败'
  } finally {
    pushConfigSaving.value = false
    setTimeout(() => {
      pushConfigMsg.value = ''
    }, 2500)
  }
}

function togglePushPeriod(periodKey: string) {
  const exists = pushPeriods.value.includes(periodKey)
  if (exists && pushPeriods.value.length <= 1) {
    pushConfigMsg.value = '至少保留 1 个周期'
    setTimeout(() => {
      pushConfigMsg.value = ''
    }, 2000)
    return
  }
  const next = exists
    ? pushPeriods.value.filter((p) => p !== periodKey)
    : PUSH_PERIOD_OPTIONS.map((o) => o.key).filter((k) => k === periodKey || pushPeriods.value.includes(k))
  pushPeriods.value = next
  void savePushConfig()
}

function togglePushSignal(signalKey: string) {
  const exists = pushSignalTypes.value.includes(signalKey)
  const next = exists
    ? pushSignalTypes.value.filter((s) => s !== signalKey)
    : PUSH_SIGNAL_OPTIONS.map((o) => o.key).filter((k) => k === signalKey || pushSignalTypes.value.includes(k))
  pushSignalTypes.value = next
  void savePushConfig()
}

function selectSignalPreset(preset: 'all' | 'buy' | 'sell') {
  if (preset === 'all') {
    pushSignalTypes.value = PUSH_SIGNAL_OPTIONS.map((o) => o.key)
  } else if (preset === 'buy') {
    pushSignalTypes.value = ['buy1', 'buy2', 'buy3']
  } else {
    pushSignalTypes.value = ['sell1', 'sell2', 'sell3']
  }
  void savePushConfig()
}

async function sendTestWechatSignal() {
  testPushMsg.value = '发送中…'
  try {
    const resp = await fetch('/api/strategy2/chan-monitor/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        symbol: currentSymbol.value,
        period: currentPeriod.value,
      }),
    })
    const data = await resp.json()
    testPushMsg.value = data?.detail || (data?.ok ? '已加入队列' : '发送失败')
    void fetchMonitorStatus()
  } catch {
    testPushMsg.value = '请求失败'
  }
  setTimeout(() => {
    testPushMsg.value = ''
  }, 5000)
}

function saveStockPool(opts: { syncRemote?: boolean } = {}) {
  if (!import.meta.client) return
  try {
    localStorage.setItem('user_chan_etf_pool', JSON.stringify(stockPool.value))
  } catch (e) {
    console.warn('Failed to save chan ETF pool', e)
  }
  if (opts.syncRemote !== false) {
    void pushPoolToBackend(stockPool.value)
  }
}

// 持久化用户画图数据
function loadUserDrawings(symbol: string) {
  selectedDrawingId.value = null
  segmentStartPoint.value = null
  if (!import.meta.client) return
  try {
    const key = `chan_drawings_${symbol}`
    const raw = localStorage.getItem(key)
    if (raw) {
      const parsed = JSON.parse(raw)
      userDrawings.value = Array.isArray(parsed)
        ? parsed.map((d: any, i: number) => ({
            ...d,
            id: d?.id ? String(d.id) : `${Date.now()}_${i}`,
          }))
        : []
      return
    }
  } catch (e) {
    console.warn('Failed to load user drawings', e)
  }
  userDrawings.value = []
}

function saveUserDrawings() {
  if (!import.meta.client) return
  try {
    const key = `chan_drawings_${currentSymbol.value}`
    localStorage.setItem(key, JSON.stringify(userDrawings.value))
  } catch (e) {
    console.warn('Failed to save user drawings', e)
  }
}

// 添加股票
async function handleAddStock() {
  const q = addQuery.value.trim()
  if (!q) {
    showAddInput.value = false
    return
  }
  addLoading.value = true
  addError.value = ''
  try {
    const resp = await fetch(`/api/strategy2/stock-quote?query=${encodeURIComponent(q)}`)
    const res = await resp.json()
    if (res.status === 'ok' && res.symbol) {
      const exists = stockPool.value.some((s) => s.symbol === res.symbol)
      if (!exists) {
        stockPool.value.push({
          symbol: res.symbol,
          code: res.code,
          name: res.name || res.code,
          last_price: res.last_price,
          change_pct: res.change_pct,
        })
        saveStockPool()
      }
      currentSymbol.value = res.symbol
      showAddInput.value = false
      addQuery.value = ''
    } else {
      addError.value = '未找到该标的或代码有误'
    }
  } catch {
    addError.value = '查询失败，请重试'
  } finally {
    addLoading.value = false
  }
}

// 删除股票
function handleRemoveStock(sym: string, e: MouseEvent) {
  e.stopPropagation()
  if (stockPool.value.length <= 1) {
    alert('至少保留一只自选股票')
    return
  }
  stockPool.value = stockPool.value.filter((s) => s.symbol !== sym)
  saveStockPool()
  if (currentSymbol.value === sym) {
    currentSymbol.value = stockPool.value[0].symbol
  }
}

function formatNowHms(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

function periodLabel(p: string): string {
  return p === 'daily' ? '日线' : p === '30m' ? '30分钟' : '5分钟'
}

function markerSignature(marker: any): string {
  if (!marker || !marker.type || !marker.date || marker.invalidated || marker.status === 'invalidated') return 'none'
  return `${marker.type}:${marker.date}`
}

function notifySignalAppearance(sym: string, period: string, data: any) {
  const key = `${sym}:${period}`
  const nextSig = markerSignature(data?.latest_marker)
  const prevSig = lastSeenMarkers.get(key)
  lastSeenMarkers.set(key, nextSig)
  if (!prevSig || prevSig === nextSig || nextSig === 'none') return

  const marker = data.latest_marker
  if (!marker || marker.invalidated || marker.status === 'invalidated') return
  const detectedAt = formatNowHms()
  const name = data.name || currentStock.value?.name || sym
  const code = data.code || currentStock.value?.code || sym
  signalAlert.value = {
    symbol: sym,
    name,
    code,
    period: periodLabel(period),
    label: marker.label,
    date: marker.date,
    desc: marker.desc || '',
    detectedAt,
  }

  if (
    desktopNotifyEnabled.value &&
    typeof window !== 'undefined' &&
    'Notification' in window &&
    Notification.permission === 'granted'
  ) {
    try {
      new Notification(`${name} (${code}) ${periodLabel(period)}新信号【${marker.label}】`, {
        body: `${marker.date} | ${marker.desc || ''}`,
      })
    } catch {
      /* ignore notification failure */
    }
  }
}

function initRefreshSettings() {
  if (!import.meta.client) return
  try {
    const savedSec = Number(localStorage.getItem(REFRESH_STORAGE_KEY))
    if ([0, 5, 15, 30, 60].includes(savedSec)) {
      autoRefreshSec.value = savedSec
    }
    const rawLayers = localStorage.getItem(LAYERS_STORAGE_KEY)
    if (rawLayers) {
      const parsed = JSON.parse(rawLayers)
      if (typeof parsed?.bi === 'boolean') showBiLayer.value = parsed.bi
      if (typeof parsed?.zs === 'boolean') showZsLayer.value = parsed.zs
      if (typeof parsed?.signal === 'boolean') showSignalLayer.value = parsed.signal
    }
    desktopNotifyEnabled.value =
      localStorage.getItem(NOTIFY_STORAGE_KEY) === '1' &&
      'Notification' in window &&
      Notification.permission === 'granted'
  } catch {
    /* ignore */
  }
  countdownSec.value = autoRefreshSec.value
}

function toggleAutoLayer(layer: 'bi' | 'zs' | 'signal') {
  if (layer === 'bi') showBiLayer.value = !showBiLayer.value
  else if (layer === 'zs') showZsLayer.value = !showZsLayer.value
  else showSignalLayer.value = !showSignalLayer.value
  if (import.meta.client) {
    try {
      localStorage.setItem(
        LAYERS_STORAGE_KEY,
        JSON.stringify({
          bi: showBiLayer.value,
          zs: showZsLayer.value,
          signal: showSignalLayer.value,
        }),
      )
    } catch {
      /* ignore */
    }
  }
  renderChart({ preserveZoom: true })
}

function setAutoRefreshSec(sec: number) {
  autoRefreshSec.value = sec
  countdownSec.value = sec
  if (import.meta.client) {
    try {
      localStorage.setItem(REFRESH_STORAGE_KEY, String(sec))
    } catch {
      /* ignore */
    }
  }
}

async function toggleDesktopNotify() {
  if (!import.meta.client || !('Notification' in window)) return
  if (desktopNotifyEnabled.value) {
    desktopNotifyEnabled.value = false
    localStorage.setItem(NOTIFY_STORAGE_KEY, '0')
    return
  }
  const perm = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission()
  if (perm === 'granted') {
    desktopNotifyEnabled.value = true
    localStorage.setItem(NOTIFY_STORAGE_KEY, '1')
  }
}

// 刷新实时股票快照（并发请求自选池全部标的）
async function refreshPoolQuotes() {
  await Promise.allSettled(
    stockPool.value.map(async (s) => {
      try {
        const resp = await fetch(`/api/strategy2/stock-quote?query=${s.symbol}`)
        const res = await resp.json()
        if (res.status === 'ok') {
          s.name = res.name || s.name
          s.last_price = res.last_price
          s.change_pct = res.change_pct
        }
      } catch {
        /* ignore */
      }
    }),
  )
}

// 加载缠论图表数据
async function loadChartData(opts: { silent?: boolean; preserveZoom?: boolean } = {}) {
  const silent = Boolean(opts.silent)
  const preserveZoom = Boolean(opts.preserveZoom)
  if (silent && refreshing.value) return

  const reqSeq = ++chartRequestSeq
  if (silent) {
    refreshing.value = true
  } else {
    loading.value = true
    errorMsg.value = ''
    hideStopLossHover()
  }

  try {
    const sym = currentSymbol.value
    const period = currentPeriod.value
    const resp = await fetch(`/api/strategy2/chan-analysis?symbol=${sym}&period=${period}`)
    const data = await resp.json()
    // 忽略过期请求，防止快速切换标的后被旧返回覆盖
    if (reqSeq !== chartRequestSeq || sym !== currentSymbol.value || period !== currentPeriod.value) {
      return
    }
    if (data.error) {
      if (!silent) {
        errorMsg.value = data.error
        chartData.value = null
      }
    } else {
      errorMsg.value = ''
      chartData.value = data
      lastUpdatedAt.value = formatNowHms()
      notifySignalAppearance(sym, period, data)
      const found = stockPool.value.find((s) => s.symbol === sym)
      if (found) {
        if (data.name) found.name = data.name
        if (data.last_price) found.last_price = data.last_price
        if (data.change_pct != null) found.change_pct = data.change_pct
      }
      nextTick(() => {
        renderChart({ preserveZoom })
      })
    }
  } catch (e: any) {
    if (!silent) {
      errorMsg.value = `加载图表失败: ${e.message || e}`
    }
  } finally {
    if (reqSeq === chartRequestSeq) {
      loading.value = false
      refreshing.value = false
    }
  }
}

async function manualRefresh() {
  countdownSec.value = autoRefreshSec.value
  const tasks: Promise<any>[] = [
    loadChartData({ silent: Boolean(chartData.value), preserveZoom: true }),
  ]
  if (!props.standaloneChart) {
    tasks.push(refreshPoolQuotes(), fetchMonitorStatus())
  }
  await Promise.all(tasks)
}

function startAutoRefreshTimer() {
  if (autoRefreshTimer) clearInterval(autoRefreshTimer)
  autoRefreshTimer = setInterval(() => {
    if (autoRefreshSec.value <= 0) return
    if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return
    if (loading.value || refreshing.value) return
    if (countdownSec.value > 1) {
      countdownSec.value -= 1
      return
    }
    countdownSec.value = autoRefreshSec.value
    poolRefreshTick += 1
    void loadChartData({ silent: true, preserveZoom: true })
    if (poolRefreshTick % 4 === 0) {
      void refreshPoolQuotes()
      void fetchMonitorStatus()
    }
  }, 1000)
}

function handleVisibilityChange() {
  if (typeof document === 'undefined' || document.visibilityState !== 'visible') return
  if (autoRefreshSec.value > 0) {
    countdownSec.value = autoRefreshSec.value
    void loadChartData({ silent: true, preserveZoom: true })
  }
}

// 核心设置：右侧预留 12 根 K 线的未来空白空隙（在标准视窗中形成 130px~180px 的充足留白，精确满足 100-200PX 需求）
// 并且支持划线在该空隙自由滑动/落点，所有横线价格标签均落在此空隙，彻底杜绝遮挡 K 线
const RIGHT_OFFSET_COUNT = 12
// 限制最大放大比例：视窗最少保留 60 根K线刻度，避免滚轮/按键放大成过宽巨型K线
const MIN_VISIBLE_BARS = 60
const MAX_CANDLE_WIDTH = 16

const extendedDates = computed(() => {
  const klines = chartData.value?.kline || []
  const realDates = klines.map((k: any) => k.date)
  const list = [...realDates]
  for (let i = 0; i < RIGHT_OFFSET_COUNT; i++) {
    list.push(`future_${i}`)
  }
  return list
})

const isDrawingMode = ref(false)
const selectedDrawingId = ref<string | null>(null)
let userDrawZrRoot: echarts.graphic.Group | null = null
let isDraggingDrawing = false
let pendingRenderAfterDrag = false
let lastDragMovedAt = 0

function enterDrawingMode() {
  isDrawingMode.value = true
  activeTool.value = 'pan'
  segmentStartPoint.value = null
  selectedDrawingId.value = null
  syncUserDrawingsGraphic()
}

function exitDrawingMode() {
  isDrawingMode.value = false
  activeTool.value = 'pan'
  segmentStartPoint.value = null
  selectedDrawingId.value = null
  syncUserDrawingsGraphic()
}

// 画图交互工具处理
function selectTool(tool: ToolMode) {
  if (!isDrawingMode.value && tool !== 'pan') {
    isDrawingMode.value = true
  }
  activeTool.value = tool
  if (tool === 'arrow_up') {
    selectedColor.value = '#ef4444'
  } else if (tool === 'arrow_down') {
    selectedColor.value = '#10b981'
  }
  segmentStartPoint.value = null
  if (tool !== 'pan') {
    selectedDrawingId.value = null
  }
  syncUserDrawingsGraphic()
}

function handlePickColor(color: string) {
  selectedColor.value = color
  if (!isDrawingMode.value || !selectedDrawingId.value) return
  const target = userDrawings.value.find((d) => d.id === selectedDrawingId.value)
  if (!target) return
  target.color = color
  saveUserDrawings()
  syncUserDrawingsGraphic()
}

function handleDeleteSelectedDrawing() {
  if (!isDrawingMode.value || !selectedDrawingId.value) return
  const targetId = selectedDrawingId.value
  const nextList = userDrawings.value.filter((d) => d.id !== targetId)
  if (nextList.length === userDrawings.value.length) return
  userDrawings.value = nextList
  selectedDrawingId.value = null
  saveUserDrawings()
  syncUserDrawingsGraphic()
}

function handleUndoDrawing() {
  if (userDrawings.value.length > 0) {
    const popped = userDrawings.value.pop()
    if (popped && popped.id === selectedDrawingId.value) {
      selectedDrawingId.value = null
    }
    saveUserDrawings()
    syncUserDrawingsGraphic()
  }
}

function handleClearDrawings() {
  if (userDrawings.value.length === 0) return
  if (confirm('确定清空当前标的的所有自选标记吗？')) {
    userDrawings.value = []
    segmentStartPoint.value = null
    selectedDrawingId.value = null
    saveUserDrawings()
    syncUserDrawingsGraphic()
  }
}

function handleGlobalKeydown(ev: KeyboardEvent) {
  if (!isDrawingMode.value) return
  const el = ev.target as HTMLElement | null
  if (
    el &&
    (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable)
  ) {
    return
  }
  if (ev.key === 'Delete' || ev.key === 'Backspace') {
    if (selectedDrawingId.value) {
      ev.preventDefault()
      handleDeleteSelectedDrawing()
    }
  } else if (ev.key === 'Escape') {
    if (segmentStartPoint.value) {
      segmentStartPoint.value = null
      syncUserDrawingsGraphic()
    } else if (activeTool.value !== 'pan') {
      selectTool('pan')
    } else if (selectedDrawingId.value) {
      selectedDrawingId.value = null
      syncUserDrawingsGraphic()
    } else {
      exitDrawingMode()
    }
  }
}

// 核心缩放与平移控制工具库
function getMinZoomSpanPct(): number {
  const total = extendedDates.value.length
  if (total <= 1) return 100
  const minBars = Math.min(total, MIN_VISIBLE_BARS)
  return Math.min(100, (minBars / total) * 100)
}

function clampZoomWindow(start: number, end: number): [number, number] {
  const minSpan = getMinZoomSpanPct()
  const span = Math.min(100, Math.max(minSpan, end - start))
  const center = (start + end) / 2
  let newStart = center - span / 2
  let newEnd = center + span / 2
  if (newStart < 0) {
    newEnd = Math.min(100, newEnd - newStart)
    newStart = 0
  }
  if (newEnd > 100) {
    newStart = Math.max(0, newStart - (newEnd - 100))
    newEnd = 100
  }
  return [newStart, newEnd]
}

function applyZoom(start: number, end: number) {
  if (!myChart) return
  const [safeStart, safeEnd] = clampZoomWindow(start, end)
  for (let i = 0; i <= 1; i++) {
    myChart.dispatchAction({
      type: 'dataZoom',
      dataZoomIndex: i,
      start: safeStart,
      end: safeEnd,
    })
  }
}

// 1. 移到最右（核心需求：不要改变缩放，以当前的缩放度移到最右）
function scrollToLatestKeepSpan() {
  if (!myChart) return
  const opt: any = myChart.getOption()
  const dz = opt?.dataZoom?.[0]
  const start = dz?.start ?? 60
  const end = dz?.end ?? 100
  const span = Math.max(getMinZoomSpanPct(), end - start)
  const newEnd = 100
  const newStart = Math.max(0, 100 - span)
  applyZoom(newStart, newEnd)
}

// 2. 重置缩放（刷新图标：一键恢复默认推荐视野）
function resetZoom() {
  if (!myChart || !chartData.value?.kline?.length) return
  const total = chartData.value.kline.length + RIGHT_OFFSET_COUNT
  // 视窗宽度默认展示最近 70 根真实 K 线 + 12 根空白留白（右侧留白宽度约 130px~180px）
  const visibleCount = Math.min(total, 70 + RIGHT_OFFSET_COUNT)
  const startPct = Math.max(0, 100 - (visibleCount / total) * 100)
  applyZoom(startPct, 100)
}

// 兼容别名
function scrollToLatest() {
  scrollToLatestKeepSpan()
}

// 3. 放大K线（视野缩小 25%，但不得超过最大放大限制）
function zoomIn() {
  if (!myChart) return
  const opt: any = myChart.getOption()
  const dz = opt?.dataZoom?.[0]
  const start = dz?.start ?? 60
  const end = dz?.end ?? 100
  const span = end - start
  const minSpan = getMinZoomSpanPct()
  if (span <= minSpan + 0.05) return
  const newSpan = Math.max(minSpan, span * 0.75)
  const center = (start + end) / 2
  applyZoom(center - newSpan / 2, center + newSpan / 2)
}

// 4. 缩小K线（视野扩大 33% 查看更多历史）
function zoomOut() {
  if (!myChart) return
  const opt: any = myChart.getOption()
  const dz = opt?.dataZoom?.[0]
  const start = dz?.start ?? 60
  const end = dz?.end ?? 100
  const span = end - start
  if (span >= 99) return
  const newSpan = Math.min(100, span * 1.33)
  const center = (start + end) / 2
  let newStart = Math.max(0, center - newSpan / 2)
  let newEnd = Math.min(100, center + newSpan / 2)
  if (newStart <= 0) newEnd = Math.min(100, newSpan)
  if (newEnd >= 100) newStart = Math.max(0, 100 - newSpan)
  applyZoom(newStart, newEnd)
}

// 5. 向左平移（平移 20% 跨度查看历史走势）
function panLeft() {
  if (!myChart) return
  const opt: any = myChart.getOption()
  const dz = opt?.dataZoom?.[0]
  const start = dz?.start ?? 60
  const end = dz?.end ?? 100
  const span = end - start
  const step = Math.max(1, span * 0.20)
  if (start <= 0) return
  const newStart = Math.max(0, start - step)
  const newEnd = newStart + span
  applyZoom(newStart, newEnd)
}

// 6. 向右平移（平移 20% 跨度查看近期走势）
function panRight() {
  if (!myChart) return
  const opt: any = myChart.getOption()
  const dz = opt?.dataZoom?.[0]
  const start = dz?.start ?? 60
  const end = dz?.end ?? 100
  const span = end - start
  const step = Math.max(1, span * 0.20)
  if (end >= 100) return
  const newEnd = Math.min(100, end + step)
  const newStart = newEnd - span
  applyZoom(newStart, newEnd)
}

const TOOLTIP_MONO_STYLE =
  'font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-variant-numeric: tabular-nums;'

function signedChangeMeta(diff: number, base: number, digits: number) {
  const pct = base > 0 ? (diff / base) * 100 : 0
  const color = diff > 0 ? '#ef4444' : diff < 0 ? '#10b981' : '#94a3b8'
  const bg =
    diff > 0
      ? 'rgba(239, 68, 68, 0.14)'
      : diff < 0
      ? 'rgba(16, 185, 129, 0.14)'
      : 'rgba(148, 163, 184, 0.12)'
  const sign = diff > 0 ? '+' : ''
  return {
    color,
    bg,
    pctText: `${sign}${pct.toFixed(2)}%`,
    diffPctText: `${sign}${diff.toFixed(digits)} (${sign}${pct.toFixed(2)}%)`,
  }
}

function tooltipMetricRow(label: string, valueHtml: string, color = '#f8fafc', bold = false): string {
  const weight = bold ? 600 : 500
  return `<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
    <span style="color:#94a3b8;">${label}</span>
    <span style="color:${color};font-weight:${weight};${TOOLTIP_MONO_STYLE}">${valueHtml}</span>
  </div>`
}

const stopLossHover = ref<{
  visible: boolean
  left: number
  top: number
}>({
  visible: false,
  left: 0,
  top: 0,
})

const stopLossTooltipInfo = computed(() => {
  const stopPx = Number(chartData.value?.stop_loss || 0)
  if (!stopPx || stopPx <= 0) return null
  const klines = chartData.value?.kline || []
  const lastRaw = Number(chartData.value?.last_price ?? klines[klines.length - 1]?.close ?? 0)
  const lastPx = Number.isFinite(lastRaw) && lastRaw > 0 ? lastRaw : 0
  const digits = pricePrecision.value
  const diff = lastPx > 0 ? lastPx - stopPx : 0
  const dropPct = lastPx > 0 ? (diff / lastPx) * 100 : 0
  const eps = Math.pow(10, -(digits + 1))
  const broken = lastPx > 0 && diff < -eps
  const touched = lastPx > 0 && Math.abs(diff) <= eps

  return {
    stopPriceText: stopPx.toFixed(digits),
    lastPriceText: lastPx > 0 ? `¥${lastPx.toFixed(digits)}` : '--',
    badgeText:
      lastPx <= 0
        ? '止损参考'
        : touched
        ? '已触及'
        : broken
        ? `已破 ${Math.abs(dropPct).toFixed(2)}%`
        : `需跌 ${dropPct.toFixed(2)}%`,
    diffText:
      lastPx <= 0 || touched
        ? ''
        : broken
        ? `+¥${Math.abs(diff).toFixed(digits)}`
        : `-¥${Math.abs(diff).toFixed(digits)}`,
    broken,
    touched,
  }
})

function hideStopLossHover() {
  if (stopLossHover.value.visible) {
    stopLossHover.value.visible = false
  }
}

function updateStopLossHover(px: number, py: number, target?: any) {
  if (isDraggingDrawing || !myChart || !chartEl.value || !stopLossTooltipInfo.value) {
    hideStopLossHover()
    return
  }
  const stopPx = Number(chartData.value?.stop_loss || 0)
  if (!stopPx || stopPx <= 0) {
    hideStopLossHover()
    return
  }
  const stopPt = myChart.convertToPixel({ seriesIndex: 0 }, [0, stopPx])
  const stopY = Number(stopPt?.[1])
  if (!Number.isFinite(stopY)) {
    hideStopLossHover()
    return
  }

  const hostW = chartEl.value.clientWidth || 0
  const hostH = chartEl.value.clientHeight || 0
  const inMainGrid = myChart.containPixel({ gridIndex: 0 }, [px, py])
  const stopVisibleInXBand = myChart.containPixel({ gridIndex: 0 }, [px, stopY])
  const onStopLine = stopVisibleInXBand && Math.abs(py - stopY) <= 8
  const targetText = typeof target?.style?.text === 'string' ? target.style.text : ''
  const hitStopLabelText = targetText.includes('止损')
  const gridRightX = hostW * 0.97
  const nearRightLabel = inMainGrid && px >= gridRightX - 130 && py >= stopY - 2 && py <= stopY + 26
  const shouldShow = onStopLine || hitStopLabelText || nearRightLabel

  const wasVisible = stopLossHover.value.visible
  if (!shouldShow) {
    if (wasVisible) {
      stopLossHover.value.visible = false
    }
    return
  }

  const cardW = 204
  const cardH = 92
  let left = px + 14
  if (left + cardW > hostW - 8) {
    left = Math.max(8, px - cardW - 14)
  }
  let top = py - 22
  if (top + cardH > hostH - 8) {
    top = Math.max(8, py - cardH - 12)
  }
  if (top < 8) top = 8

  stopLossHover.value = { visible: true, left, top }
  if (!wasVisible) {
    myChart.dispatchAction({ type: 'hideTip' })
  }
}

/** Build the K-line axis tooltip HTML with latest price pinned in the top hero section. */
function formatKlineTooltip(
  params: any,
  klines: any[],
  period: string,
  pDigits: number,
  markers: any[] = [],
): string {
  if (isDraggingDrawing || stopLossHover.value.visible) return ''
  if (!params || !params.length) return ''
  const first = params[0]
  if (String(first.name || '').startsWith('future_')) return ''

  const dateStr = String(first.name ?? '')
  const dataIndex = Number(first.dataIndex ?? 0)
  const currentK = klines[dataIndex]
  const periodLabel = period === 'daily' ? '日K' : period === '30m' ? '30分K' : '分时K'

  let open = 0, close = 0, low = 0, high = 0
  const kParam = params.find((p: any) => p.seriesName === 'K线')
  if (kParam && Array.isArray(kParam.value)) {
    open = Number(kParam.value[1])
    close = Number(kParam.value[2])
    low = Number(kParam.value[3])
    high = Number(kParam.value[4])
  } else if (currentK) {
    open = Number(currentK.open)
    close = Number(currentK.close)
    low = Number(currentK.low)
    high = Number(currentK.high)
  }
  open = Number.isFinite(open) ? open : 0
  close = Number.isFinite(close) ? close : 0
  low = Number.isFinite(low) ? low : 0
  high = Number.isFinite(high) ? high : 0

  // 计算真实昨收：优先取后端计算好的 prev_close，无则取前日收盘，第一根则以开盘替代
  const rawPrev = Number(currentK?.prev_close ?? (dataIndex > 0 ? klines[dataIndex - 1]?.close : open))
  const prevClose = Number.isFinite(rawPrev) ? rawPrev : open

  const dayMeta = signedChangeMeta(close - prevClose, prevClose, pDigits)
  const bodyMeta = signedChangeMeta(close - open, open, pDigits)
  const ampPct = prevClose > 0 ? ((high - low) / prevClose) * 100 : 0
  const openColor = open > prevClose ? '#fca5a5' : open < prevClose ? '#6ee7b7' : '#f8fafc'
  const heroPriceColor = close === prevClose ? '#f1f5f9' : dayMeta.color

  const footerRows: string[] = [tooltipMetricRow('振幅', `${ampPct.toFixed(2)}%`, '#fbbf24', true)]
  params.forEach((p: any) => {
    if (p.seriesName === '成交量' && p.value != null) {
      const volVal = Array.isArray(p.value) ? p.value[1] : p.value
      footerRows.push(tooltipMetricRow('成交量', Number(volVal || 0).toLocaleString(), '#f8fafc'))
    } else if (p.seriesName === 'MACD柱' && p.value != null) {
      const mNum = Number(p.value)
      const mCol = mNum >= 0 ? '#ef4444' : '#10b981'
      footerRows.push(tooltipMetricRow('MACD柱', mNum.toFixed(pDigits), mCol, true))
    }
  })

  const barMarkers = Array.isArray(markers)
    ? markers.filter((m: any) => String(m?.date || '') === dateStr)
    : []
  const markerHtml = barMarkers.length
    ? `<div style="margin-top:7px;padding-top:7px;border-top:1px dashed rgba(148,163,184,0.22);display:flex;flex-direction:column;gap:4px;">${barMarkers
        .map((m: any) => {
          const isInv = Boolean(m?.invalidated || m?.status === 'invalidated')
          const isBuyM = String(m?.type || '').startsWith('buy')
          const badgeColor = isInv ? '#94a3b8' : (isBuyM ? '#f87171' : '#34d399')
          const tagText = isInv ? `${m.label} · 已失效` : String(m.label || '')
          const reasonHtml = isInv && m.invalidated_reason
            ? `<div style="font-size:10.5px;color:#fbbf24;opacity:0.9;margin-top:2px;">${m.invalidated_reason}</div>`
            : ''
          return `<div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:11px;">
              <span style="color:${badgeColor};font-weight:700;">${tagText}</span>
              <span style="color:${badgeColor};${TOOLTIP_MONO_STYLE}">¥${Number(m.price || 0).toFixed(pDigits)}</span>
            </div>
            ${reasonHtml}
          </div>`
        })
        .join('')}</div>`
    : ''

  return `<div style="min-width:214px;line-height:1.35;">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
      <span style="color:#38bdf8;font-size:11px;font-weight:600;${TOOLTIP_MONO_STYLE}">${dateStr}</span>
      <span style="color:#94a3b8;background:rgba(148,163,184,0.12);border-radius:4px;padding:1px 6px;font-size:10px;">${periodLabel}</span>
    </div>
    <div style="margin:7px 0 8px 0;padding:8px 10px;border-radius:8px;background:rgba(255,255,255,0.04);border:1px solid rgba(148,163,184,0.14);">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
        <div style="display:flex;align-items:baseline;gap:6px;">
          <span style="font-size:11px;color:#94a3b8;">最新价</span>
          <span style="font-size:19px;line-height:1.15;font-weight:700;color:${heroPriceColor};${TOOLTIP_MONO_STYLE}">${close.toFixed(pDigits)}</span>
        </div>
        <span style="display:inline-flex;align-items:center;padding:2px 7px;border-radius:5px;background:${dayMeta.bg};color:${dayMeta.color};font-size:12px;font-weight:700;${TOOLTIP_MONO_STYLE}">${dayMeta.pctText}</span>
      </div>
      <div style="margin-top:6px;padding-top:6px;border-top:1px dashed rgba(148,163,184,0.18);display:flex;flex-direction:column;gap:3px;font-size:11.5px;">
        ${tooltipMetricRow('当日涨跌', dayMeta.diffPctText, dayMeta.color, true)}
        ${tooltipMetricRow('实体涨跌', bodyMeta.diffPctText, bodyMeta.color)}
      </div>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:5px 16px;font-size:11.5px;">
      ${tooltipMetricRow('今开', open.toFixed(pDigits), openColor)}
      ${tooltipMetricRow('最高', high.toFixed(pDigits), '#fb7185')}
      ${tooltipMetricRow('昨收', prevClose.toFixed(pDigits), '#cbd5e1')}
      ${tooltipMetricRow('最低', low.toFixed(pDigits), '#34d399')}
    </div>
    <div style="margin-top:7px;padding-top:7px;border-top:1px solid rgba(51,65,85,0.85);display:flex;flex-direction:column;gap:4px;font-size:11.5px;">
      ${footerRows.join('')}
    </div>
    ${markerHtml}
  </div>`
}

interface RectHandleSpec {
  key: 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'
  cursor: string
  xFactor: 0 | 0.5 | 1
  yFactor: 0 | 0.5 | 1
  moveLeft: boolean
  moveRight: boolean
  moveTop: boolean
  moveBottom: boolean
  dragAxis: true | 'horizontal' | 'vertical'
}

const RECT_HANDLE_SPECS: RectHandleSpec[] = [
  { key: 'nw', cursor: 'nwse-resize', xFactor: 0, yFactor: 0, moveLeft: true, moveRight: false, moveTop: true, moveBottom: false, dragAxis: true },
  { key: 'n', cursor: 'ns-resize', xFactor: 0.5, yFactor: 0, moveLeft: false, moveRight: false, moveTop: true, moveBottom: false, dragAxis: 'vertical' },
  { key: 'ne', cursor: 'nesw-resize', xFactor: 1, yFactor: 0, moveLeft: false, moveRight: true, moveTop: true, moveBottom: false, dragAxis: true },
  { key: 'e', cursor: 'ew-resize', xFactor: 1, yFactor: 0.5, moveLeft: false, moveRight: true, moveTop: false, moveBottom: false, dragAxis: 'horizontal' },
  { key: 'se', cursor: 'nwse-resize', xFactor: 1, yFactor: 1, moveLeft: false, moveRight: true, moveTop: false, moveBottom: true, dragAxis: true },
  { key: 's', cursor: 'ns-resize', xFactor: 0.5, yFactor: 1, moveLeft: false, moveRight: false, moveTop: false, moveBottom: true, dragAxis: 'vertical' },
  { key: 'sw', cursor: 'nesw-resize', xFactor: 0, yFactor: 1, moveLeft: true, moveRight: false, moveTop: false, moveBottom: true, dragAxis: true },
  { key: 'w', cursor: 'ew-resize', xFactor: 0, yFactor: 0.5, moveLeft: true, moveRight: false, moveTop: false, moveBottom: false, dragAxis: 'horizontal' },
]

function findUserDrawingIdFromTarget(target: any): string | null {
  let el = target
  while (el) {
    if (typeof el.name === 'string' && el.name.startsWith('user_draw:')) {
      return el.name.slice('user_draw:'.length)
    }
    el = el.__hostTarget || el.parent
  }
  return null
}

function resolveDateIndex(dateStr: string | undefined, allDates: string[]): number {
  if (!dateStr || !allDates.length) return -1
  const exact = allDates.indexOf(dateStr)
  if (exact >= 0) return exact
  if (dateStr.startsWith('future_')) return -1
  const day = dateStr.slice(0, 10)
  return allDates.findIndex((dt) => !dt.startsWith('future_') && dt.slice(0, 10) === day)
}

function datePriceToPixel(dateIdx: number, price: number): [number, number] | null {
  if (!myChart) return null
  const pt = myChart.convertToPixel({ seriesIndex: 0 }, [dateIdx, price])
  if (!Array.isArray(pt) || !Number.isFinite(pt[0]) || !Number.isFinite(pt[1])) return null
  return [pt[0], pt[1]]
}

function pixelToDateAndPrice(
  px: number,
  py: number,
  allDates: string[],
): { idx: number; date: string; price: number } | null {
  if (!myChart || !allDates.length) return null
  const gridPt = myChart.convertFromPixel({ seriesIndex: 0 }, [px, py])
  if (!Array.isArray(gridPt) || !Number.isFinite(gridPt[0]) || !Number.isFinite(gridPt[1])) return null
  const idx = Math.max(0, Math.min(Math.round(gridPt[0]), allDates.length - 1))
  const price = Number(Number(gridPt[1]).toFixed(pricePrecision.value))
  return { idx, date: allDates[idx], price }
}

function getMainGridBox() {
  const w = myChart?.getWidth() || chartEl.value?.clientWidth || 0
  const h = myChart?.getHeight() || chartEl.value?.clientHeight || 0
  const x = w * 0.04
  const right = w * 0.97
  const y = h * 0.035
  const height = Math.max(10, h * 0.565)
  return { x, y, width: Math.max(10, right - x), height, right, bottom: y + height }
}

function beginDrawingDrag() {
  isDraggingDrawing = true
  hideStopLossHover()
  myChart?.dispatchAction({ type: 'hideTip' })
}

function finishDrawingDrag(id: string, changed: boolean) {
  isDraggingDrawing = false
  if (changed) {
    lastDragMovedAt = performance.now()
    saveUserDrawings()
  }
  selectedDrawingId.value = id
  if (pendingRenderAfterDrag) {
    pendingRenderAfterDrag = false
    renderChart({ preserveZoom: true })
    return
  }
  syncUserDrawingsGraphic()
}

function formatRectLabel(topPrice: number, bottomPrice: number, digits: number): string {
  const hi = Math.max(topPrice, bottomPrice)
  const lo = Math.min(topPrice, bottomPrice)
  const amp = lo > 0 ? ((hi - lo) / lo) * 100 : 0
  return `上沿 ¥${hi.toFixed(digits)}\n下沿 ¥${lo.toFixed(digits)} (${amp.toFixed(2)}%)`
}

function buildRectDrawingGraphic(
  d: DrawingItem,
  allDates: string[],
  digits: number,
  editing: boolean,
  interactive: boolean,
): echarts.graphic.Group | null {
  if (!d.startDate || d.startPrice == null || !d.endDate || d.endPrice == null) return null
  const idx1 = resolveDateIndex(d.startDate, allDates)
  const idx2 = resolveDateIndex(d.endDate, allDates)
  if (idx1 < 0 || idx2 < 0) return null
  const p1 = datePriceToPixel(idx1, d.startPrice)
  const p2 = datePriceToPixel(idx2, d.endPrice)
  if (!p1 || !p2) return null

  const col = d.color || '#f59e0b'
  const isWhite = isWhiteColor(col)
  const textColor = getDrawingTextColor(col)
  const isSelected = editing && selectedDrawingId.value === d.id

  const xLeft = Math.min(p1[0], p2[0])
  const xRight = Math.max(p1[0], p2[0])
  const yTop = Math.min(p1[1], p2[1])
  const yBottom = Math.max(p1[1], p2[1])
  const w = Math.max(8, xRight - xLeft)
  const h = Math.max(8, yBottom - yTop)

  const topPrice = Math.max(d.startPrice, d.endPrice)
  const bottomPrice = Math.min(d.startPrice, d.endPrice)
  const spanIdx = Math.abs(idx2 - idx1)
  const spanPrice = Math.max(0, topPrice - bottomPrice)

  let bodyMoved = false
  let bodyStartX = xLeft
  let bodyStartY = yTop

  const wrap = new echarts.graphic.Group({
    name: `user_draw:${d.id}`,
    x: 0,
    y: 0,
  })

  const bodyGroup = new echarts.graphic.Group({
    name: 'body-group',
    x: xLeft,
    y: yTop,
    silent: !interactive,
    draggable: interactive,
    cursor: interactive ? 'move' : 'crosshair',
  })

  bodyGroup.add(
    new echarts.graphic.Rect({
      name: 'rect-shape',
      x: 0,
      y: 0,
      z: 30,
      z2: 2,
      silent: !interactive,
      cursor: interactive ? 'move' : 'crosshair',
      shape: { x: 0, y: 0, width: w, height: h },
      style: {
        fill: hexToRgba(col, isWhite ? (isSelected ? 0.14 : 0.08) : (isSelected ? 0.22 : 0.14)),
        stroke: col,
        lineWidth: isSelected ? 2.2 : 1.3,
        shadowBlur: isSelected ? 10 : 0,
        shadowColor: col,
      },
    }),
  )

  bodyGroup.add(
    new echarts.graphic.Text({
      name: 'rect-label',
      x: 6,
      y: 6,
      z: 30,
      z2: 4,
      silent: true,
      style: {
        text: formatRectLabel(topPrice, bottomPrice, digits),
        fill: textColor,
        align: 'left',
        verticalAlign: 'top',
        font: 'bold 10px ui-monospace, SFMono-Regular, Menlo, monospace',
        backgroundColor: 'rgba(17, 24, 39, 0.86)',
        padding: [3, 6],
        borderRadius: 3,
      },
    }),
  )

  if (interactive) {
    Object.assign(bodyGroup, {
      ondragstart(this: any) {
        bodyMoved = false
        bodyStartX = this.x ?? xLeft
        bodyStartY = this.y ?? yTop
        beginDrawingDrag()
      },
      ondrag(this: any) {
        const nx = this.x ?? xLeft
        const ny = this.y ?? yTop
        if (Math.hypot(nx - bodyStartX, ny - bodyStartY) > 2) bodyMoved = true
        const tl = pixelToDateAndPrice(nx, ny, allDates)
        if (tl) {
          this.childOfName('rect-label')?.attr('style', {
            text: formatRectLabel(tl.price, tl.price - spanPrice, digits),
          })
        }
        for (const spec of RECT_HANDLE_SPECS) {
          wrap.childOfName(`handle-${spec.key}`)?.attr({
            x: nx + w * spec.xFactor,
            y: ny + h * spec.yFactor,
          })
        }
      },
      ondragend(this: any) {
        const nx = this.x ?? xLeft
        const ny = this.y ?? yTop
        if (bodyMoved) {
          const tl = pixelToDateAndPrice(nx, ny, allDates)
          if (tl) {
            const maxStartIdx = Math.max(0, allDates.length - 1 - spanIdx)
            const leftI = Math.max(0, Math.min(tl.idx, maxStartIdx))
            const rightI = Math.min(allDates.length - 1, leftI + spanIdx)
            const newTop = tl.price
            const newBottom = Number((newTop - spanPrice).toFixed(digits))
            d.startDate = allDates[leftI]
            d.endDate = allDates[rightI]
            d.startPrice = newTop
            d.endPrice = newBottom
            d.price = newTop
            d.text = `矩形 ¥${newBottom.toFixed(digits)} - ¥${newTop.toFixed(digits)}`
          }
        }
        finishDrawingDrag(d.id, bodyMoved)
      },
    })
  }

  wrap.add(bodyGroup)

  // 仅在编辑状态下渲染缩放手柄，预览模式纯净不可编辑
  if (editing) {
    for (const spec of RECT_HANDLE_SPECS) {
      const isCorner = spec.key.length === 2
      if (!isSelected && !isCorner) continue
      const hx0 = xLeft + w * spec.xFactor
      const hy0 = yTop + h * spec.yFactor
      let handleMoved = false
      let handleStartX = hx0
      let handleStartY = hy0

      const handle = new echarts.graphic.Circle({
        name: `handle-${spec.key}`,
        x: hx0,
        y: hy0,
        z: 30,
        z2: 12,
        silent: !interactive,
        draggable: interactive ? spec.dragAxis : false,
        cursor: interactive ? spec.cursor : 'crosshair',
        shape: { cx: 0, cy: 0, r: isSelected ? 5 : 3.5 },
        style: {
          fill: isSelected ? '#ffffff' : col,
          stroke: isSelected ? col : '#111827',
          lineWidth: isSelected ? 2 : 1,
          opacity: isSelected ? 1 : 0.78,
        },
      })

      if (interactive) {
        Object.assign(handle, {
          ondragstart(this: any) {
            handleMoved = false
            handleStartX = this.x ?? hx0
            handleStartY = this.y ?? hy0
            beginDrawingDrag()
          },
          ondrag(this: any) {
            const curX = spec.moveLeft || spec.moveRight ? (this.x ?? hx0) : hx0
            const curY = spec.moveTop || spec.moveBottom ? (this.y ?? hy0) : hy0
            this.attr({ x: curX, y: curY })
            if (Math.hypot(curX - handleStartX, curY - handleStartY) > 2) handleMoved = true

            const rawX1 = spec.moveLeft ? curX : xLeft
            const rawX2 = spec.moveRight ? curX : xLeft + w
            const rawY1 = spec.moveTop ? curY : yTop
            const rawY2 = spec.moveBottom ? curY : yTop + h
            const minX = Math.min(rawX1, rawX2)
            const maxX = Math.max(rawX1, rawX2)
            const minY = Math.min(rawY1, rawY2)
            const maxY = Math.max(rawY1, rawY2)
            const nw = Math.max(4, maxX - minX)
            const nh = Math.max(4, maxY - minY)

            bodyGroup.attr({ x: minX, y: minY })
            bodyGroup.childOfName('rect-shape')?.attr('shape', { width: nw, height: nh })
            const pTop = pixelToDateAndPrice(minX, minY, allDates)
            const pBot = pixelToDateAndPrice(maxX, maxY, allDates)
            if (pTop && pBot) {
              bodyGroup.childOfName('rect-label')?.attr('style', {
                text: formatRectLabel(pTop.price, pBot.price, digits),
              })
            }
            for (const other of RECT_HANDLE_SPECS) {
              if (other.key === spec.key) continue
              wrap.childOfName(`handle-${other.key}`)?.attr({
                x: minX + nw * other.xFactor,
                y: minY + nh * other.yFactor,
              })
            }
          },
          ondragend(this: any) {
            const curX = spec.moveLeft || spec.moveRight ? (this.x ?? hx0) : hx0
            const curY = spec.moveTop || spec.moveBottom ? (this.y ?? hy0) : hy0
            if (handleMoved) {
              const rawX1 = spec.moveLeft ? curX : xLeft
              const rawX2 = spec.moveRight ? curX : xLeft + w
              const rawY1 = spec.moveTop ? curY : yTop
              const rawY2 = spec.moveBottom ? curY : yTop + h
              const tl = pixelToDateAndPrice(Math.min(rawX1, rawX2), Math.min(rawY1, rawY2), allDates)
              const br = pixelToDateAndPrice(Math.max(rawX1, rawX2), Math.max(rawY1, rawY2), allDates)
              if (tl && br) {
                let rightI = br.idx
                if (rightI === tl.idx && allDates.length > 1) {
                  rightI = Math.min(allDates.length - 1, tl.idx + 1)
                }
                const newTop = Math.max(tl.price, br.price)
                const newBot = Math.min(tl.price, br.price)
                d.startDate = allDates[tl.idx]
                d.endDate = allDates[rightI]
                d.startPrice = newTop
                d.endPrice = newBot
                d.price = newTop
                d.text = `矩形 ¥${newBot.toFixed(digits)} - ¥${newTop.toFixed(digits)}`
              }
            }
            finishDrawingDrag(d.id, handleMoved)
          },
        })
      }

      wrap.add(handle)
    }
  }

  return wrap
}

function buildSegmentDrawingGraphic(
  d: DrawingItem,
  allDates: string[],
  digits: number,
  editing: boolean,
  interactive: boolean,
): echarts.graphic.Group | null {
  if (!d.startDate || d.startPrice == null || !d.endDate || d.endPrice == null) return null
  const idx1 = resolveDateIndex(d.startDate, allDates)
  const idx2 = resolveDateIndex(d.endDate, allDates)
  if (idx1 < 0 || idx2 < 0) return null
  const p1 = datePriceToPixel(idx1, d.startPrice)
  const p2 = datePriceToPixel(idx2, d.endPrice)
  if (!p1 || !p2) return null

  const col = d.color || '#f59e0b'
  const textColor = getDrawingTextColor(col)
  const isSelected = editing && selectedDrawingId.value === d.id
  const deltaIdx = idx2 - idx1
  const deltaPrice = d.endPrice - d.startPrice

  let bodyMoved = false

  const wrap = new echarts.graphic.Group({
    name: `user_draw:${d.id}`,
    x: 0,
    y: 0,
  })

  const segBody = new echarts.graphic.Group({
    name: 'seg-body',
    x: 0,
    y: 0,
    silent: !interactive,
    draggable: interactive,
    cursor: interactive ? 'move' : 'crosshair',
  })

  segBody.add(
    new echarts.graphic.Line({
      name: 'seg-hit',
      x: 0,
      y: 0,
      z: 30,
      z2: 2,
      silent: !interactive,
      cursor: interactive ? 'move' : 'crosshair',
      shape: { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1] },
      style: { stroke: 'rgba(0,0,0,0)', lineWidth: 14 },
    }),
  )
  segBody.add(
    new echarts.graphic.Line({
      name: 'seg-line',
      x: 0,
      y: 0,
      z: 30,
      z2: 3,
      silent: !interactive,
      cursor: interactive ? 'move' : 'crosshair',
      shape: { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1] },
      style: {
        stroke: col,
        lineWidth: isSelected ? 2.4 : 1.7,
        shadowBlur: isSelected ? 8 : 0,
        shadowColor: col,
      },
    }),
  )
  segBody.add(
    new echarts.graphic.Text({
      name: 'seg-label-start',
      x: p1[0],
      y: p1[1] - 10,
      z: 30,
      z2: 5,
      silent: true,
      style: {
        text: `¥${d.startPrice.toFixed(digits)}`,
        fill: textColor,
        align: 'center',
        verticalAlign: 'bottom',
        font: 'bold 10px ui-monospace, SFMono-Regular, Menlo, monospace',
        backgroundColor: 'rgba(17, 24, 39, 0.85)',
        padding: [2, 4],
        borderRadius: 3,
      },
    }),
  )
  segBody.add(
    new echarts.graphic.Text({
      name: 'seg-label-end',
      x: p2[0],
      y: p2[1] - 10,
      z: 30,
      z2: 5,
      silent: true,
      style: {
        text: `¥${d.endPrice.toFixed(digits)}`,
        fill: textColor,
        align: 'center',
        verticalAlign: 'bottom',
        font: 'bold 10px ui-monospace, SFMono-Regular, Menlo, monospace',
        backgroundColor: 'rgba(17, 24, 39, 0.85)',
        padding: [2, 4],
        borderRadius: 3,
      },
    }),
  )

  if (interactive) {
    Object.assign(segBody, {
      ondragstart() {
        bodyMoved = false
        beginDrawingDrag()
      },
      ondrag(this: any) {
        const dx = this.x || 0
        const dy = this.y || 0
        if (Math.hypot(dx, dy) > 2) bodyMoved = true
        wrap.childOfName('handle-start')?.attr({ x: p1[0] + dx, y: p1[1] + dy })
        wrap.childOfName('handle-end')?.attr({ x: p2[0] + dx, y: p2[1] + dy })
        const ns = pixelToDateAndPrice(p1[0] + dx, p1[1] + dy, allDates)
        if (ns) {
          this.childOfName('seg-label-start')?.attr('style', { text: `¥${ns.price.toFixed(digits)}` })
          this.childOfName('seg-label-end')?.attr('style', {
            text: `¥${(ns.price + deltaPrice).toFixed(digits)}`,
          })
        }
      },
      ondragend(this: any) {
        const dx = this.x || 0
        const dy = this.y || 0
        if (bodyMoved) {
          const ns = pixelToDateAndPrice(p1[0] + dx, p1[1] + dy, allDates)
          if (ns) {
            const minS = Math.max(0, -deltaIdx)
            const maxS = Math.min(allDates.length - 1, allDates.length - 1 - deltaIdx)
            const clampedS = Math.max(minS, Math.min(ns.idx, maxS))
            const clampedE = clampedS + deltaIdx
            const newEndP = Number((ns.price + deltaPrice).toFixed(digits))
            d.startDate = allDates[clampedS]
            d.endDate = allDates[clampedE]
            d.startPrice = ns.price
            d.endPrice = newEndP
            d.price = newEndP
            d.text = `线段 ¥${ns.price.toFixed(digits)} → ¥${newEndP.toFixed(digits)}`
          }
        }
        finishDrawingDrag(d.id, bodyMoved)
      },
    })
  }

  wrap.add(segBody)

  const makeEndpoint = (which: 'start' | 'end', px0: number, py0: number, otherX: number, otherY: number) => {
    let epMoved = false
    let startX = px0
    let startY = py0
    const ep = new echarts.graphic.Circle({
      name: `handle-${which}`,
      x: px0,
      y: py0,
      z: 30,
      z2: 12,
      silent: !interactive,
      draggable: interactive,
      cursor: interactive ? 'grab' : 'crosshair',
      shape: { cx: 0, cy: 0, r: !editing ? 2.8 : isSelected ? 5.5 : 4 },
      style: {
        fill: editing && isSelected ? '#ffffff' : col,
        stroke: editing && isSelected ? col : '#111827',
        lineWidth: editing && isSelected ? 2 : 1,
      },
    })
    if (interactive) {
      Object.assign(ep, {
        ondragstart(this: any) {
          epMoved = false
          startX = this.x ?? px0
          startY = this.y ?? py0
          beginDrawingDrag()
        },
        ondrag(this: any) {
          const hx = this.x ?? px0
          const hy = this.y ?? py0
          if (Math.hypot(hx - startX, hy - startY) > 2) epMoved = true
          const lineShape =
            which === 'start'
              ? { x1: hx, y1: hy, x2: otherX, y2: otherY }
              : { x1: otherX, y1: otherY, x2: hx, y2: hy }
          segBody.childOfName('seg-hit')?.attr('shape', lineShape)
          segBody.childOfName('seg-line')?.attr('shape', lineShape)
          const pt = pixelToDateAndPrice(hx, hy, allDates)
          if (pt) {
            segBody.childOfName(`seg-label-${which}`)?.attr({
              x: hx,
              y: hy - 10,
              style: { text: `¥${pt.price.toFixed(digits)}` },
            })
          }
        },
        ondragend(this: any) {
          const hx = this.x ?? px0
          const hy = this.y ?? py0
          if (epMoved) {
            const pt = pixelToDateAndPrice(hx, hy, allDates)
            if (pt) {
              if (which === 'start') {
                d.startDate = pt.date
                d.startPrice = pt.price
              } else {
                d.endDate = pt.date
                d.endPrice = pt.price
                d.price = pt.price
              }
              d.text = `线段 ¥${Number(d.startPrice).toFixed(digits)} → ¥${Number(d.endPrice).toFixed(digits)}`
            }
          }
          finishDrawingDrag(d.id, epMoved)
        },
      })
    }
    return ep
  }

  wrap.add(makeEndpoint('start', p1[0], p1[1], p2[0], p2[1]))
  wrap.add(makeEndpoint('end', p2[0], p2[1], p1[0], p1[1]))

  return wrap
}

function buildHlineDrawingGraphic(
  d: DrawingItem,
  box: ReturnType<typeof getMainGridBox>,
  allDates: string[],
  digits: number,
  editing: boolean,
  interactive: boolean,
): echarts.graphic.Group | null {
  const pt = datePriceToPixel(0, d.price)
  if (!pt) return null
  const py = pt[1]
  const col = d.color || '#f59e0b'
  const textColor = getDrawingTextColor(col)
  const isSelected = editing && selectedDrawingId.value === d.id
  const prefix = d.type === 'target' ? '🎯 目标 ' : ''

  let moved = false
  let startY = py

  const grp = new echarts.graphic.Group({
    name: `user_draw:${d.id}`,
    x: 0,
    y: py,
    silent: !interactive,
    draggable: interactive ? 'vertical' : false,
    cursor: interactive ? 'ns-resize' : 'crosshair',
  })

  grp.add(
    new echarts.graphic.Line({
      x: 0,
      y: 0,
      z: 30,
      z2: 2,
      silent: !interactive,
      cursor: interactive ? 'ns-resize' : 'crosshair',
      shape: { x1: box.x, y1: 0, x2: box.right, y2: 0 },
      style: { stroke: 'rgba(0,0,0,0)', lineWidth: 14 },
    }),
  )
  grp.add(
    new echarts.graphic.Line({
      x: 0,
      y: 0,
      z: 30,
      z2: 3,
      silent: !interactive,
      cursor: interactive ? 'ns-resize' : 'crosshair',
      shape: { x1: box.x, y1: 0, x2: box.right, y2: 0 },
      style: {
        stroke: col,
        lineWidth: isSelected ? 1.8 : 1.0,
        lineDash: d.type === 'target' ? [2, 3] : [5, 4],
        shadowBlur: isSelected ? 6 : 0,
        shadowColor: col,
      },
    }),
  )
  grp.add(
    new echarts.graphic.Text({
      name: 'hline-label',
      x: box.right - 6,
      y: -5,
      z: 30,
      z2: 5,
      silent: !interactive,
      cursor: interactive ? 'ns-resize' : 'crosshair',
      style: {
        text: `${prefix}¥${d.price.toFixed(digits)}`,
        fill: textColor,
        align: 'right',
        verticalAlign: 'bottom',
        font: 'bold 11px ui-monospace, SFMono-Regular, Menlo, monospace',
        backgroundColor: 'rgba(17, 24, 39, 0.88)',
        borderColor: isSelected ? col : undefined,
        borderWidth: isSelected ? 1 : 0,
        padding: [2, 5],
        borderRadius: 3,
      },
    }),
  )

  if (interactive) {
    Object.assign(grp, {
      ondragstart(this: any) {
        moved = false
        startY = this.y ?? py
        beginDrawingDrag()
      },
      ondrag(this: any) {
        const clampedY = Math.max(box.y, Math.min(this.y ?? py, box.bottom))
        this.attr({ x: 0, y: clampedY })
        if (Math.abs(clampedY - startY) > 2) moved = true
        const p = pixelToDateAndPrice(box.x, clampedY, allDates)
        if (p) {
          this.childOfName('hline-label')?.attr('style', { text: `${prefix}¥${p.price.toFixed(digits)}` })
        }
      },
      ondragend(this: any) {
        const curY = Math.max(box.y, Math.min(this.y ?? py, box.bottom))
        if (moved) {
          const p = pixelToDateAndPrice(box.x, curY, allDates)
          if (p) {
            d.price = p.price
            d.text = `${d.type === 'target' ? '目标价' : '水平线'} ¥${p.price.toFixed(digits)}`
          }
        }
        finishDrawingDrag(d.id, moved)
      },
    })
  }

  return grp
}

function buildPointDrawingGraphic(
  d: DrawingItem,
  allDates: string[],
  digits: number,
  editing: boolean,
  interactive: boolean,
): echarts.graphic.Group | null {
  const idx = resolveDateIndex(d.date, allDates)
  if (idx < 0) return null
  const pt = datePriceToPixel(idx, d.price)
  if (!pt) return null

  const col = d.color || '#f59e0b'
  const isWhite = isWhiteColor(col)
  const textColor = getDrawingTextColor(col)
  const isSelected = editing && selectedDrawingId.value === d.id
  let moved = false
  let startX = pt[0]
  let startY = pt[1]

  const grp = new echarts.graphic.Group({
    name: `user_draw:${d.id}`,
    x: pt[0],
    y: pt[1],
    silent: !interactive,
    draggable: interactive,
    cursor: interactive ? 'move' : 'crosshair',
  })

  if (d.type === 'label') {
    grp.add(
      new echarts.graphic.Text({
        name: 'point-label',
        x: 0,
        y: 0,
        z: 30,
        z2: 6,
        silent: !interactive,
        cursor: interactive ? 'move' : 'crosshair',
        style: {
          text: `¥${d.price.toFixed(digits)}`,
          fill: isWhite ? '#e5e7eb' : '#ffffff',
          align: 'center',
          verticalAlign: 'middle',
          font: 'bold 11px ui-monospace, SFMono-Regular, Menlo, monospace',
          backgroundColor: isWhite ? 'rgba(17, 24, 39, 0.92)' : col,
          borderColor: isSelected ? '#ffffff' : isWhite ? '#e5e7eb' : col,
          borderWidth: isSelected ? 1.8 : isWhite ? 1.2 : 0,
          padding: [4, 9],
          borderRadius: 6,
          shadowBlur: isSelected ? 8 : 0,
          shadowColor: col,
        },
      }),
    )
  } else {
    const isUp = d.type === 'arrow_up'
    grp.add(
      new echarts.graphic.Circle({
        z: 30,
        z2: 4,
        silent: !interactive,
        cursor: interactive ? 'move' : 'crosshair',
        shape: { cx: 0, cy: 0, r: 15 },
        style: {
          fill: isSelected ? hexToRgba(col, 0.16) : 'rgba(0,0,0,0)',
          stroke: isSelected ? col : 'rgba(0,0,0,0)',
          lineWidth: isSelected ? 1.5 : 0,
        },
      }),
    )
    grp.add(
      new echarts.graphic.Polygon({
        z: 30,
        z2: 6,
        silent: !interactive,
        cursor: interactive ? 'move' : 'crosshair',
        shape: {
          points: isUp
            ? [[0, -10], [8, 4], [3, 4], [3, 11], [-3, 11], [-3, 4], [-8, 4]]
            : [[0, 10], [8, -4], [3, -4], [3, -11], [-3, -11], [-3, -4], [-8, -4]],
        },
        style: { fill: col, stroke: isSelected ? '#ffffff' : undefined, lineWidth: isSelected ? 1.2 : 0 },
      }),
    )
    grp.add(
      new echarts.graphic.Text({
        x: 0,
        y: isUp ? 14 : -14,
        z: 30,
        z2: 6,
        silent: true,
        style: {
          text: isUp ? '多' : '空',
          fill: textColor,
          align: 'center',
          verticalAlign: isUp ? 'top' : 'bottom',
          font: 'bold 10px sans-serif',
        },
      }),
    )
  }

  if (interactive) {
    Object.assign(grp, {
      ondragstart(this: any) {
        moved = false
        startX = this.x ?? pt[0]
        startY = this.y ?? pt[1]
        beginDrawingDrag()
      },
      ondrag(this: any) {
        const cx = this.x ?? pt[0]
        const cy = this.y ?? pt[1]
        if (Math.hypot(cx - startX, cy - startY) > 2) moved = true
        if (d.type === 'label') {
          const res = pixelToDateAndPrice(cx, cy, allDates)
          if (res) {
            this.childOfName('point-label')?.attr('style', { text: `¥${res.price.toFixed(digits)}` })
          }
        }
      },
      ondragend(this: any) {
        const cx = this.x ?? pt[0]
        const cy = this.y ?? pt[1]
        if (moved) {
          const res = pixelToDateAndPrice(cx, cy, allDates)
          if (res) {
            d.date = res.date
            d.price = res.price
            if (d.type === 'label') d.text = `标注 ¥${res.price.toFixed(digits)}`
          }
        }
        finishDrawingDrag(d.id, moved)
      },
    })
  }

  return grp
}

function buildPendingStartPointGraphic(allDates: string[], digits: number): echarts.graphic.Group | null {
  if (!isDrawingMode.value || !segmentStartPoint.value) return null
  const idx = resolveDateIndex(segmentStartPoint.value.date, allDates)
  if (idx < 0) return null
  const pt = datePriceToPixel(idx, segmentStartPoint.value.price)
  if (!pt) return null

  const startHint = activeTool.value === 'rect' ? '角点' : '起点'
  const endHint = activeTool.value === 'rect' ? '点击对角点完成矩形' : '点击终点完成线段'
  const col = selectedColor.value || '#f59e0b'
  const textColor = getDrawingTextColor(col)

  const g = new echarts.graphic.Group({ x: pt[0], y: pt[1], silent: true })
  g.add(
    new echarts.graphic.Circle({
      z: 30,
      z2: 20,
      silent: true,
      shape: { cx: 0, cy: 0, r: 6 },
      style: { fill: col, stroke: '#ffffff', lineWidth: 2 },
    }),
  )
  g.add(
    new echarts.graphic.Text({
      x: 0,
      y: -12,
      z: 30,
      z2: 20,
      silent: true,
      style: {
        text: `${startHint} ¥${segmentStartPoint.value.price.toFixed(digits)}\n(${endHint})`,
        fill: textColor,
        align: 'center',
        verticalAlign: 'bottom',
        font: 'bold 11px ui-monospace, SFMono-Regular, Menlo, monospace',
        backgroundColor: 'rgba(17, 24, 39, 0.9)',
        padding: [3, 6],
        borderRadius: 4,
      },
    }),
  )
  return g
}

function syncUserDrawingsGraphic() {
  if (!myChart || !chartData.value?.kline) return
  const zr = myChart.getZr()
  if (!userDrawZrRoot) {
    userDrawZrRoot = new echarts.graphic.Group()
  }
  zr.add(userDrawZrRoot)
  userDrawZrRoot.removeAll()

  const box = getMainGridBox()
  userDrawZrRoot.setClipPath(
    new echarts.graphic.Rect({
      shape: {
        x: box.x - 8,
        y: box.y - 8,
        width: box.width + 16,
        height: box.height + 16,
      },
    }),
  )

  const allDates = extendedDates.value
  const digits = pricePrecision.value
  const editing = isDrawingMode.value
  const interactive = editing && activeTool.value === 'pan'

  for (const d of userDrawings.value) {
    let g: echarts.graphic.Group | null = null
    if (d.type === 'rect') {
      g = buildRectDrawingGraphic(d, allDates, digits, editing, interactive)
    } else if (d.type === 'segment') {
      g = buildSegmentDrawingGraphic(d, allDates, digits, editing, interactive)
    } else if (d.type === 'hline' || d.type === 'target') {
      g = buildHlineDrawingGraphic(d, box, allDates, digits, editing, interactive)
    } else if (d.type === 'arrow_up' || d.type === 'arrow_down' || d.type === 'label') {
      g = buildPointDrawingGraphic(d, allDates, digits, editing, interactive)
    }
    if (g) userDrawZrRoot.add(g)
  }

  const pending = buildPendingStartPointGraphic(allDates, digits)
  if (pending) userDrawZrRoot.add(pending)

  zr.refreshImmediately()
}

// 渲染 ECharts
function renderChart(opts: { preserveZoom?: boolean } = {}) {
  if (!chartEl.value || !chartData.value || !chartData.value.kline) return
  if (isDraggingDrawing) {
    pendingRenderAfterDrag = true
    return
  }

  let preservedStart: number | null = null
  let preservedEnd: number | null = null
  if (opts.preserveZoom && myChart) {
    const prevOpt: any = myChart.getOption()
    const prevDz = prevOpt?.dataZoom?.[0]
    if (typeof prevDz?.start === 'number' && typeof prevDz?.end === 'number') {
      preservedStart = prevDz.start
      preservedEnd = prevDz.end
    }
  }

  if (!myChart) {
    myChart = echarts.init(chartEl.value)
    // 记录 ECharts 动态十字准线 (updateAxisPointer) 实时对应的精确价格与像素坐标，确保点击划线 0 偏移
    const liveCrosshair: { yVal: number | null; xIdx: number | null; zrX: number; zrY: number } = {
      yVal: null,
      xIdx: null,
      zrX: -1,
      zrY: -1,
    }
    myChart.on('updateAxisPointer', (ev: any) => {
      if (typeof ev?.x === 'number') liveCrosshair.zrX = ev.x
      if (typeof ev?.y === 'number') liveCrosshair.zrY = ev.y
      const axesInfo = Array.isArray(ev?.axesInfo) ? ev.axesInfo : []
      let foundY: number | null = null
      let foundX: number | null = null
      for (const info of axesInfo) {
        if (info?.axisDim === 'y' && info?.axisIndex === 0 && typeof info?.value === 'number' && Number.isFinite(info.value)) {
          foundY = info.value
        } else if (info?.axisDim === 'x' && info?.axisIndex === 0 && typeof info?.value === 'number' && Number.isFinite(info.value)) {
          foundX = info.value
        }
      }
      liveCrosshair.yVal = foundY
      liveCrosshair.xIdx = foundX
    })

    // 鼠标经过止损线或右侧止损标签时弹出距离止损线测算卡片
    myChart.getZr().on('mousemove', (params: any) => {
      const px = typeof params?.zrX === 'number' ? params.zrX : params?.offsetX
      const py = typeof params?.zrY === 'number' ? params.zrY : params?.offsetY
      if (typeof px !== 'number' || typeof py !== 'number') {
        hideStopLossHover()
        return
      }
      updateStopLossHover(px, py, params?.target)
    })
    myChart.getZr().on('globalout', hideStopLossHover)
    myChart.on('datazoom', () => {
      hideStopLossHover()
      syncUserDrawingsGraphic()
    })

    // 监听图表点击：仅画图模式下支持选中/编辑已有画线或落点新建图形，预览模式完全不可编辑
    myChart.getZr().on('click', (params: any) => {
      if (!myChart || !chartData.value || !isDrawingMode.value) return
      if (activeTool.value === 'pan') {
        if (performance.now() - lastDragMovedAt < 200) return
        const hitId = findUserDrawingIdFromTarget(params?.target)
        if (hitId) {
          if (selectedDrawingId.value !== hitId) {
            selectedDrawingId.value = hitId
            syncUserDrawingsGraphic()
          }
        } else if (selectedDrawingId.value !== null) {
          selectedDrawingId.value = null
          syncUserDrawingsGraphic()
        }
        return
      }

      const px = typeof params?.zrX === 'number' ? params.zrX : params.offsetX
      const py = typeof params?.zrY === 'number' ? params.zrY : params.offsetY
      const pointInPixel = [px, py]
      if (myChart.containPixel({ gridIndex: 0 }, pointInPixel)) {
        const pointInGrid = myChart.convertFromPixel({ seriesIndex: 0 }, pointInPixel)
        const rawX = (liveCrosshair.xIdx !== null && Math.abs(px - liveCrosshair.zrX) <= 4)
          ? liveCrosshair.xIdx
          : pointInGrid[0]
        const rawY = (liveCrosshair.yVal !== null && Math.abs(py - liveCrosshair.zrY) <= 4)
          ? liveCrosshair.yVal
          : pointInGrid[1]
        const rawIndex = Math.round(rawX)
        const allDates = extendedDates.value
        const dateIndex = Math.max(0, Math.min(rawIndex, allDates.length - 1))
        const price = Number(Number(rawY).toFixed(pricePrecision.value))

        // 确保点击在扩展的全部有效范围中（包含真实 K 线及右侧向左平移留出的空白空隙）
        if (allDates.length > 0) {
          const targetDate = allDates[dateIndex]
          const tool = activeTool.value

          // 1. 两点工具：线段 / 矩形（全程走 ZRender 同步重绘，避免 setOption 闪烁）
          if (tool === 'segment' || tool === 'rect') {
            if (!segmentStartPoint.value) {
              segmentStartPoint.value = { date: targetDate, price }
              syncUserDrawingsGraphic()
              return
            } else {
              const start = segmentStartPoint.value
              if (tool === 'rect') {
                const startIdx = allDates.indexOf(start.date)
                const endIdx = dateIndex
                const leftIdx = startIdx >= 0 ? Math.min(startIdx, endIdx) : endIdx
                let rightIdx = startIdx >= 0 ? Math.max(startIdx, endIdx) : endIdx
                if (rightIdx === leftIdx && allDates.length > 1) {
                  rightIdx = Math.min(allDates.length - 1, leftIdx + 1)
                }
                const topPrice = Math.max(start.price, price)
                const bottomPrice = Math.min(start.price, price)
                const newDrawing: DrawingItem = {
                  id: `${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
                  type: 'rect',
                  price: topPrice,
                  startDate: allDates[leftIdx],
                  startPrice: topPrice,
                  endDate: allDates[rightIdx],
                  endPrice: bottomPrice,
                  color: selectedColor.value,
                  text: `矩形 ¥${bottomPrice.toFixed(pricePrecision.value)} - ¥${topPrice.toFixed(pricePrecision.value)}`,
                }
                userDrawings.value.push(newDrawing)
              } else {
                const newDrawing: DrawingItem = {
                  id: `${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
                  type: 'segment',
                  price: price,
                  startDate: start.date,
                  startPrice: start.price,
                  endDate: targetDate,
                  endPrice: price,
                  color: selectedColor.value,
                  text: `线段 ¥${start.price.toFixed(pricePrecision.value)} → ¥${price.toFixed(pricePrecision.value)}`,
                }
                userDrawings.value.push(newDrawing)
              }
              segmentStartPoint.value = null
              selectedDrawingId.value = userDrawings.value[userDrawings.value.length - 1]?.id ?? null
              activeTool.value = 'pan'
              saveUserDrawings()
              syncUserDrawingsGraphic()
              return
            }
          }

          // 2. 单点画图工具：水平线、目标位、箭头、标签（直接通过 ZRender 同步显示）
          const newDrawing: DrawingItem = {
            id: `${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
            type: tool as any,
            price: price,
            date: targetDate,
            color: selectedColor.value,
            text:
              tool === 'hline'
                ? `水平线 ¥${price.toFixed(pricePrecision.value)}`
                : tool === 'target'
                ? `目标价 ¥${price.toFixed(pricePrecision.value)}`
                : tool === 'arrow_up'
                ? `看多`
                : tool === 'arrow_down'
                ? `看空`
                : `标注 ¥${price.toFixed(pricePrecision.value)}`,
          }
          userDrawings.value.push(newDrawing)
          selectedDrawingId.value = newDrawing.id
          activeTool.value = 'pan'
          saveUserDrawings()
          syncUserDrawingsGraphic()
        }
      }
    })
  }

  const klines = chartData.value.kline || []
  const allDates = extendedDates.value

  const ohlc = klines.map((k: any) => [k.open, k.close, k.low, k.high])
  const ma5 = klines.map((k: any) => k.ma5)
  const ma10 = klines.map((k: any) => k.ma10)
  const ma20 = klines.map((k: any) => k.ma20)

  const volumes = klines.map((k: any, idx: number) => [
    idx,
    k.vol,
    k.close >= k.open ? 1 : -1,
  ])
  const volMa5 = klines.map((k: any) => k.vol_ma5)
  const volMa10 = klines.map((k: any) => k.vol_ma10)

  const dif = klines.map((k: any) => k.dif)
  const dea = klines.map((k: any) => k.dea)
  const macdBar = klines.map((k: any) => k.macd_bar)

  // 1. 缠论笔折线 (Bi MarkLines)
  const biLines = chartData.value.bi_lines || []
  const biMarkLines: any[] = []
  biLines.forEach((bi: any) => {
    biMarkLines.push([
      {
        coord: [bi.start_date, bi.start_val],
        lineStyle: {
          color: bi.direction === 'up' ? '#ef4444' : '#06b6d4',
          width: 2.2,
          type: 'solid',
        },
        label: {
          show: true,
          formatter: `${bi.start_val}`,
          color: bi.direction === 'up' ? '#ef4444' : '#06b6d4',
          fontSize: 10,
        },
      },
      { coord: [bi.end_date, bi.end_val] },
    ])
  })

  // 2. 缠论中枢矩形：历史中枢与【最近的中枢】单独做颜色区分
  const zsBoxes = chartData.value.zs_boxes || []
  const zsMarkAreas: any[] = []
  zsBoxes.forEach((zs: any, idx: number) => {
    const isLatest = idx === zsBoxes.length - 1 // 最近的中枢
    const zdStr = Number(zs.zd).toFixed(pricePrecision.value)
    const zgStr = Number(zs.zg).toFixed(pricePrecision.value)
    zsMarkAreas.push([
      {
        name: isLatest ? `最新中枢 [${zdStr} - ${zgStr}]` : `历史中枢 [${zdStr} - ${zgStr}]`,
        coord: [zs.start_date, zs.zg],
        itemStyle: isLatest
          ? {
              // 最近的核心中枢：醒目琥珀金透明填充 + 加粗实线发光边框
              color: 'rgba(245, 158, 11, 0.22)',
              borderColor: '#f59e0b',
              borderWidth: 2,
              borderType: 'solid',
              shadowColor: 'rgba(245, 158, 11, 0.45)',
              shadowBlur: 10,
            }
          : {
              // 历史中枢：低调沉稳淡灰半透明虚线
              color: 'rgba(107, 114, 128, 0.08)',
              borderColor: 'rgba(156, 163, 175, 0.35)',
              borderWidth: 1,
              borderType: 'dashed',
            },
        label: {
          show: true,
          position: 'insideTopLeft',
          color: isLatest ? '#fbbf24' : '#9ca3af',
          fontSize: isLatest ? 12 : 10,
          fontWeight: isLatest ? 'bold' : 'normal',
          backgroundColor: 'rgba(17, 24, 39, 0.85)',
          padding: isLatest ? [3, 6] : [2, 5],
          borderRadius: 4,
          formatter: isLatest
            ? `★ 最新核心中枢\nZG: ${zgStr}\nZD: ${zdStr}`
            : `中枢\nZG: ${zgStr}\nZD: ${zdStr}`,
        },
      },
      { coord: [zs.end_date, zs.zd] },
    ])
  })

  // 3. 自动类买卖点标记（有效信号高亮实色；曾触发后跌破/笔延伸失效的信号半透明留痕）
  const markers = chartData.value.markers || []
  const chanMarkPoints: any[] = []
  markers.forEach((m: any) => {
    const isBuy = m.type.startsWith('buy')
    const isInvalidated = Boolean(m.invalidated || m.status === 'invalidated')
    const baseColor = m.color || (isBuy ? '#ef4444' : '#10b981')
    const mutedBorder = isBuy ? '#fecaca' : '#a7f3d0'
    const invReasonHtml = isInvalidated && m.invalidated_reason
      ? `<div class="text-xs text-amber-300 mt-1">失效原因: ${m.invalidated_reason}</div>`
      : ''
    const invTimeHtml = isInvalidated && m.invalidated_at
      ? `<div class="text-[11px] text-slate-400">失效时间: ${m.invalidated_at}</div>`
      : ''
    chanMarkPoints.push({
      name: isInvalidated ? `${m.label}(失效)` : m.label,
      coord: [m.date, m.price],
      value: m.label,
      symbol: 'pin',
      symbolSize: isInvalidated ? 32 : 34,
      // 买点置于 K 线下方、尖尖朝上指向低点；卖点置于 K 线上方、尖尖朝下指向高点
      symbolRotate: isBuy ? 180 : 0,
      symbolOffset: isBuy ? [0, 3] : [0, -3],
      z: isInvalidated ? 4 : 10,
      itemStyle: isInvalidated
        ? {
            color: baseColor,
            opacity: 0.68,
            borderColor: mutedBorder,
            borderWidth: 1.5,
            borderType: 'dashed',
            shadowBlur: 0,
          }
        : {
            color: baseColor,
            opacity: 1,
            shadowBlur: 6,
            shadowColor: baseColor,
          },
      emphasis: isInvalidated
        ? {
            itemStyle: { opacity: 0.95 },
          }
        : undefined,
      label: {
        show: true,
        formatter: m.label,
        color: isInvalidated ? '#f8fafc' : '#ffffff',
        fontSize: 10,
        fontWeight: 'bold',
        textShadowColor: isInvalidated ? 'rgba(15, 23, 42, 0.85)' : 'transparent',
        textShadowBlur: isInvalidated ? 3 : 0,
        offset: isBuy ? [0, 3] : [0, -3],
      },
      tooltip: {
        formatter: `<div class="font-bold text-sm">${m.label} (${m.date})${isInvalidated ? ' <span style="font-size:11px;color:#fbbf24;">· 已失效</span>' : ''}</div><div class="text-xs mt-1 text-ui-text-2">${m.desc || ''}</div><div class="text-xs text-accent">触发价格: ¥${Number(m.price || 0).toFixed(pricePrecision.value)}</div>${invReasonHtml}${invTimeHtml}`,
      },
    })
  })

  // 4. 自动推导目标位与止损位 (价格不要背景，悬浮在最右侧留白上方)
  const levelMarkLines: any[] = []
  if (chartData.value.target1) {
    levelMarkLines.push({
      yAxis: chartData.value.target1,
      lineStyle: { color: '#ef4444', type: 'dashed', width: 0.8 },
      label: {
        show: true,
        formatter: `🎯 目标1 ¥${chartData.value.target1.toFixed(pricePrecision.value)}`,
        position: 'insideEndTop',
        distance: 4,
        color: '#ef4444',
        fontSize: 11,
        fontWeight: 'bold',
      },
    })
  }
  if (chartData.value.target2) {
    levelMarkLines.push({
      yAxis: chartData.value.target2,
      lineStyle: { color: '#dc2626', type: 'dotted', width: 0.8 },
      label: {
        show: true,
        formatter: `🚀 目标2 ¥${chartData.value.target2.toFixed(pricePrecision.value)}`,
        position: 'insideEndTop',
        distance: 6,
        color: '#dc2626',
        fontSize: 11,
        fontWeight: 'bold',
        backgroundColor: 'rgba(17, 24, 39, 0.75)',
        padding: [2, 4],
        borderRadius: 3,
      },
    })
  }
  if (chartData.value.stop_loss) {
    levelMarkLines.push({
      yAxis: chartData.value.stop_loss,
      lineStyle: { color: '#22c55e', type: 'dashed', width: 0.8 },
      label: {
        show: true,
        formatter: `🛡️ 止损 ¥${chartData.value.stop_loss.toFixed(pricePrecision.value)}`,
        position: 'insideEndBottom',
        distance: 6,
        color: '#22c55e',
        fontSize: 11,
        fontWeight: 'bold',
        backgroundColor: 'rgba(17, 24, 39, 0.75)',
        padding: [2, 4],
        borderRadius: 3,
      },
    })
  }

  // 5. 用户交互画图与起笔预览均由持久 ZRender 图层 (syncUserDrawingsGraphic) 绘制，防止 setOption 重建闪烁
  const userMarkLines: any[] = []
  const userMarkAreas: any[] = []
  const userMarkPoints: any[] = []

  // 合并全部图层（按用户勾选开关实时绘制 笔 / 中枢 / 信号；用户自绘矩形始终保留）
  const allMarkLines = [...(showBiLayer.value ? biMarkLines : []), ...levelMarkLines, ...userMarkLines]
  const allMarkAreas = [...(showZsLayer.value ? zsMarkAreas : []), ...userMarkAreas]
  const allMarkPoints = [...(showSignalLayer.value ? chanMarkPoints : []), ...userMarkPoints]

  const totalPoints = allDates.length
  const minValueSpan = Math.max(1, Math.min(totalPoints - 1, MIN_VISIBLE_BARS - 1))
  // 视窗宽度默认展示最近 70 根真实 K 线 + 12 根未来空白（K线离右边 100-200PX，右侧留出充足空白空隙）
  const visibleCount = Math.min(totalPoints, 70 + RIGHT_OFFSET_COUNT)
  const defaultZoomStart = Math.max(0, 100 - (visibleCount / Math.max(totalPoints, 1)) * 100)
  // 若当前视窗正停留在最新右端，新K线/中枢到来时保持贴齐右侧
  let rawStart = preservedStart ?? defaultZoomStart
  let rawEnd = preservedEnd ?? 100
  if (preservedStart !== null && preservedEnd !== null && preservedEnd >= 99.5) {
    const span = Math.max(1, preservedEnd - preservedStart)
    rawEnd = 100
    rawStart = Math.max(0, 100 - span)
  }
  const [zoomStart, zoomEnd] = clampZoomWindow(rawStart, rawEnd)

  const option: echarts.EChartsOption = {
    backgroundColor: 'transparent',
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: {
        type: 'cross',
        lineStyle: { color: '#6b7280', type: 'dashed' },
        label: {
          show: true,
          precision: pricePrecision.value,
          backgroundColor: '#1f2937',
          borderColor: '#4b5563',
          borderWidth: 1,
          fontSize: 11,
        },
      },
      borderWidth: 1,
      borderColor: 'rgba(71, 85, 105, 0.78)',
      backgroundColor: 'rgba(15, 23, 42, 0.95)',
      padding: [10, 12],
      extraCssText:
        'border-radius: 10px; box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45); backdrop-filter: blur(8px);',
      textStyle: { color: '#f3f4f6', fontSize: 12 },
      formatter: (params: any) =>
        formatKlineTooltip(
          params,
          chartData.value?.kline || [],
          currentPeriod.value,
          pricePrecision.value,
          chartData.value?.markers || [],
        ),
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: '4%', right: '3%', top: '3.5%', height: '56.5%' }, // 主图 K线 (提升纵向展示空间，留出下方间隙)
      { left: '4%', right: '3%', top: '65%', height: '11%' },   // 副图 VOL (高度适度收缩，为K线让路)
      { left: '4%', right: '3%', top: '78%', height: '11%' },   // 副图 MACD (高度适度收缩，不被悬浮挡住)
    ],
    xAxis: [
      {
        type: 'category',
        data: allDates,
        scale: true,
        boundaryGap: false,
        axisLine: { lineStyle: { color: '#4b5563' } },
        splitLine: { show: false },
        axisLabel: {
          color: '#9ca3af',
          fontSize: 10,
          formatter: (val: string) => {
            if (val.startsWith('future_')) return ''
            return val.length > 10 ? val.substring(5) : val
          },
        },
      },
      {
        type: 'category',
        gridIndex: 1,
        data: allDates,
        scale: true,
        boundaryGap: false,
        axisLine: { lineStyle: { color: '#4b5563' } },
        axisLabel: { show: false },
        splitLine: { show: false },
      },
      {
        type: 'category',
        gridIndex: 2,
        data: allDates,
        scale: true,
        boundaryGap: false,
        axisLine: { lineStyle: { color: '#4b5563' } },
        axisLabel: { show: false },
        splitLine: { show: false },
      },
    ],
    yAxis: [
      {
        scale: true,
        splitArea: { show: false },
        axisLine: { lineStyle: { color: '#4b5563' } },
        splitLine: { lineStyle: { color: '#1f2937' } },
        axisLabel: {
          color: '#9ca3af',
          fontSize: 11,
          formatter: (val: number) => val.toFixed(pricePrecision.value),
        },
      },
      {
        gridIndex: 1,
        scale: true,
        splitArea: { show: false },
        axisLine: { lineStyle: { color: '#4b5563' } },
        splitLine: { show: false },
        axisLabel: { show: false },
      },
      {
        gridIndex: 2,
        scale: true,
        splitArea: { show: false },
        axisLine: { lineStyle: { color: '#4b5563' } },
        splitLine: { show: false },
        axisLabel: { show: false },
      },
    ],
    dataZoom: [
      {
        type: 'inside',
        xAxisIndex: [0, 1, 2],
        minValueSpan,
        start: zoomStart,
        end: zoomEnd,
      },
      {
        show: true,
        xAxisIndex: [0, 1, 2],
        type: 'slider',
        top: '96.5%',
        height: 14,
        borderColor: '#374151',
        fillerColor: 'rgba(59, 130, 246, 0.2)',
        handleStyle: { color: '#3b82f6' },
        minValueSpan,
        start: zoomStart,
        end: zoomEnd,
      },
    ],
    series: [
      // 主图 K 线
      {
        name: 'K线',
        type: 'candlestick',
        barMaxWidth: MAX_CANDLE_WIDTH,
        data: ohlc,
        itemStyle: {
          color: '#ef4444',
          color0: '#10b981',
          borderColor: '#ef4444',
          borderColor0: '#10b981',
        },
        markLine: {
          symbol: ['none', 'none'],
          emphasis: { lineStyle: { width: 1 } },
          data: allMarkLines,
        },
        markArea: {
          data: allMarkAreas,
        },
        markPoint: {
          data: allMarkPoints,
        },
      },
      // MA5
      {
        name: 'MA5',
        type: 'line',
        data: ma5,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1.2, color: '#f59e0b' },
      },
      // MA10
      {
        name: 'MA10',
        type: 'line',
        data: ma10,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1.2, color: '#38bdf8' },
      },
      // MA20
      {
        name: 'MA20',
        type: 'line',
        data: ma20,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1.2, color: '#c084fc' },
      },
      // 副图 1: 成交量 VOL
      {
        name: '成交量',
        type: 'bar',
        barMaxWidth: MAX_CANDLE_WIDTH,
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: volumes.map((v: any) => ({
          value: [v[0], v[1]],
          itemStyle: { color: v[2] > 0 ? '#ef4444' : '#10b981', opacity: 0.8 },
        })),
      },
      {
        name: 'VOL5',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: volMa5,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1, color: '#f59e0b' },
      },
      {
        name: 'VOL10',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: volMa10,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1, color: '#38bdf8' },
      },
      // 副图 2: MACD
      {
        name: 'MACD柱',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: macdBar.map((b: any) => ({
          value: b,
          itemStyle: { color: b >= 0 ? '#ef4444' : '#10b981' },
        })),
      },
      {
        name: 'DIF',
        type: 'line',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: dif,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1.2, color: '#f59e0b' },
      },
      {
        name: 'DEA',
        type: 'line',
        xAxisIndex: 2,
        yAxisIndex: 2,
        data: dea,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1.2, color: '#38bdf8' },
      },
    ],
  }

  myChart.setOption(option, true)
  syncUserDrawingsGraphic()
}

// 切换股票
function selectStock(sym: string) {
  if (currentSymbol.value === sym) return
  currentSymbol.value = sym
  countdownSec.value = autoRefreshSec.value
  loadUserDrawings(sym)
  void loadChartData()
}

// 切换周期
function selectPeriod(p: 'daily' | '30m' | 'intraday') {
  if (currentPeriod.value === p) return
  currentPeriod.value = p
  countdownSec.value = autoRefreshSec.value
  void loadChartData()
}

// 外部行情跳转
function openExternalQuote(sym: string) {
  const code = sym.replace(/^[a-z]+/, '')
  const url = `https://gushitong.baidu.com/stock/ab-${code}`
  window.open(url, '_blank')
}

// 生命周期
watch(
  () => route.query.symbol,
  (nextVal) => {
    if (props.standaloneChart) return
    const sym = typeof nextVal === 'string' ? nextVal.toLowerCase().trim() : ''
    if (!sym || sym === currentSymbol.value) return
    if (!stockPool.value.some((s) => s.symbol === sym)) {
      stockPool.value.unshift({
        symbol: sym,
        code: sym.replace(/^[a-z]+/, ''),
        name: sym,
      })
      saveStockPool()
    }
    selectStock(sym)
  },
)

watch(
  () => props.externalSymbol,
  (nextSym) => {
    if (!props.standaloneChart) return
    const sym = String(nextSym || '').toLowerCase().trim()
    if (!sym) return
    if (sym !== currentSymbol.value) {
      currentSymbol.value = sym
      countdownSec.value = autoRefreshSec.value
      loadUserDrawings(sym)
      void loadChartData()
    } else if (!chartData.value && !loading.value) {
      loadUserDrawings(sym)
      void loadChartData()
    }
  },
)

onMounted(() => {
  initRefreshSettings()
  if (props.standaloneChart) {
    if (props.externalSymbol) {
      currentSymbol.value = props.externalSymbol.toLowerCase().trim()
    }
    loadUserDrawings(currentSymbol.value)
    if (currentSymbol.value) {
      void loadChartData()
    }
  } else {
    initStockPool()
    loadUserDrawings(currentSymbol.value)
    void loadChartData()
    void refreshPoolQuotes()
  }
  startAutoRefreshTimer()

  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', handleVisibilityChange)
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', handleGlobalKeydown)
  }

  if (chartEl.value) {
    resizeObserver = new ResizeObserver(() => {
      myChart?.resize()
      syncUserDrawingsGraphic()
    })
    resizeObserver.observe(chartEl.value)
  }
})

onBeforeUnmount(() => {
  if (autoRefreshTimer) {
    clearInterval(autoRefreshTimer)
    autoRefreshTimer = null
  }
  if (typeof document !== 'undefined') {
    document.removeEventListener('visibilitychange', handleVisibilityChange)
  }
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleGlobalKeydown)
  }
  resizeObserver?.disconnect()
  hideStopLossHover()
  if (userDrawZrRoot) {
    myChart?.getZr()?.remove(userDrawZrRoot)
    userDrawZrRoot = null
  }
  myChart?.dispose()
  myChart = null
})
</script>

<template>
  <div class="space-y-4">
    <!-- 标的管理与选择栏 -->
    <div class="card p-3 sm:p-4 rounded-xl border border-ui-hairline bg-ui-surface">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div v-if="!props.standaloneChart" class="flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold text-ui-text-3">关注持仓池:</span>
          <div
            v-for="stk in stockPool"
            :key="stk.symbol"
            class="group relative flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium cursor-pointer transition-all"
            :class="
              currentSymbol === stk.symbol
                ? 'border-accent bg-accent/15 text-accent shadow-sm'
                : 'border-ui-hairline bg-ui-surface-2 text-ui-text hover:border-ui-hairline-2 hover:bg-ui-surface'
            "
            @click="selectStock(stk.symbol)"
          >
            <span
              class="inline-block h-1.5 w-1.5 rounded-full shrink-0"
              :class="stk.monitored === false ? 'bg-ui-text-3/40' : 'bg-emerald-400'"
              :title="stk.monitored === false ? '未开启微信信号监听' : '已开启微信信号监听'"
            />
            <span>{{ stk.name }}</span>
            <span class="text-[11px] opacity-75 font-mono">{{ stk.code }}</span>
            <span
              v-if="stk.last_price"
              class="font-mono text-[11px]"
              :class="(stk.change_pct ?? 0) >= 0 ? 'text-up' : 'text-down'"
            >
              ¥{{ stk.last_price }}
            </span>
            <span
              v-if="stk.change_pct != null"
              class="font-mono text-[10px]"
              :class="(stk.change_pct ?? 0) >= 0 ? 'text-up' : 'text-down'"
            >
              {{ (stk.change_pct ?? 0) >= 0 ? '+' : '' }}{{ stk.change_pct }}%
            </span>

            <!-- 外链跳转按钮 -->
            <button
              type="button"
              class="text-ui-text-3 hover:text-accent ml-0.5 opacity-60 group-hover:opacity-100 transition-opacity"
              title="打开百度股市通实时行情"
              @click.stop="openExternalQuote(stk.symbol)"
            >
              <svg class="h-3 w-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
                <polyline points="15 3 21 3 21 9"></polyline>
                <line x1="10" y1="14" x2="21" y2="3"></line>
              </svg>
            </button>

            <!-- 删除标的按钮 -->
            <button
              type="button"
              class="text-ui-text-3 hover:text-ui-danger ml-0.5 opacity-60 group-hover:opacity-100 transition-opacity"
              title="移出此标的"
              @click="handleRemoveStock(stk.symbol, $event)"
            >
              ✕
            </button>
          </div>

          <!-- 添加ETF入口 -->
          <div v-if="!showAddInput">
            <button
              type="button"
              class="flex items-center gap-1 rounded-lg border border-dashed border-ui-hairline px-2.5 py-1.5 text-xs text-ui-text-3 hover:border-accent hover:text-accent transition-all"
              @click="showAddInput = true"
            >
              <span>+ 添加ETF</span>
            </button>
          </div>
          <div v-else class="flex items-center gap-1.5">
            <input
              v-model="addQuery"
              type="text"
              placeholder="ETF代码或名称 如 510300"
              class="w-44 rounded-md border border-accent bg-ui-surface-2 px-2 py-1 text-xs text-ui-text outline-none focus:ring-1 focus:ring-accent"
              @keydown.enter="handleAddStock"
              @keydown.esc="showAddInput = false"
            />
            <button
              type="button"
              class="rounded-md bg-accent px-2 py-1 text-xs text-white font-medium hover:opacity-90 disabled:opacity-50"
              :disabled="addLoading"
              @click="handleAddStock"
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
          <span v-if="addError" class="text-xs text-ui-danger">{{ addError }}</span>
        </div>

        <div class="flex flex-wrap items-center gap-2.5 text-xs text-ui-text-3">
          <div class="flex items-center gap-2">
            <span>当前分析:</span>
            <span class="font-bold text-ui-text text-sm">{{ currentStock.name }} ({{ currentStock.code }})</span>
            <label
              v-if="!props.standaloneChart"
              class="inline-flex items-center gap-1 rounded-lg border px-2 py-0.5 text-[11px] cursor-pointer transition-colors select-none"
              :class="
                isCurrentMonitored
                  ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300 font-medium'
                  : 'border-ui-hairline bg-ui-surface-2 text-ui-text-3 hover:text-ui-text'
              "
              title="勾选后，后台将监听当前标的的缠论买卖点并推送微信；取消勾选则仅看图不推送"
            >
              <input
                type="checkbox"
                class="h-3 w-3 accent-emerald-500 cursor-pointer"
                :checked="isCurrentMonitored"
                @change="toggleCurrentStockMonitored"
              >
              <span>{{ isCurrentMonitored ? '监听信号' : '未监听' }}</span>
            </label>
          </div>

          <div class="flex items-center gap-1.5 rounded-lg border border-ui-hairline bg-ui-surface-2 px-2 py-1">
            <span class="text-[11px]">自动刷新:</span>
            <button
              v-for="sec in [5, 15, 30, 60, 0]"
              :key="sec"
              type="button"
              class="rounded px-1.5 py-0.5 text-[11px] font-mono transition-colors"
              :class="
                autoRefreshSec === sec
                  ? 'bg-accent text-white font-semibold'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              :title="sec === 0 ? '关闭自动重绘' : `每 ${sec} 秒自动更新K线、笔、中枢与买卖点信号`"
              @click="setAutoRefreshSec(sec)"
            >
              {{ sec === 0 ? '关' : `${sec}s` }}
            </button>
            <span
              v-if="autoRefreshSec > 0"
              class="ml-0.5 font-mono text-[11px] text-accent"
              title="距离下次自动重绘倒计时"
            >
              {{ refreshing ? '重绘中' : `${countdownSec}s` }}
            </span>
          </div>

          <div class="flex items-center gap-1.5 rounded-lg border border-ui-hairline bg-ui-surface-2 px-2 py-1">
            <span class="text-[11px]">自动绘制:</span>
            <label class="inline-flex items-center gap-1 cursor-pointer select-none text-[11px]" :class="showBiLayer ? 'text-ui-text' : 'text-ui-text-3'">
              <input type="checkbox" class="h-3 w-3 accent-accent cursor-pointer" :checked="showBiLayer" @change="toggleAutoLayer('bi')">
              <span>笔</span>
            </label>
            <label class="inline-flex items-center gap-1 cursor-pointer select-none text-[11px]" :class="showZsLayer ? 'text-ui-text' : 'text-ui-text-3'">
              <input type="checkbox" class="h-3 w-3 accent-accent cursor-pointer" :checked="showZsLayer" @change="toggleAutoLayer('zs')">
              <span>中枢</span>
            </label>
            <label class="inline-flex items-center gap-1 cursor-pointer select-none text-[11px]" :class="showSignalLayer ? 'text-ui-text' : 'text-ui-text-3'">
              <input type="checkbox" class="h-3 w-3 accent-accent cursor-pointer" :checked="showSignalLayer" @change="toggleAutoLayer('signal')">
              <span>信号</span>
            </label>
          </div>

          <button
            type="button"
            class="flex items-center gap-1 rounded-lg border border-ui-hairline bg-ui-surface-2 px-2 py-1 text-[11px] font-medium text-ui-text-2 hover:border-accent hover:text-accent transition-colors disabled:opacity-50"
            :disabled="loading || refreshing"
            title="立即刷新当前K线、信号与持仓池报价"
            @click="manualRefresh"
          >
            <span :class="{ 'animate-spin inline-block': refreshing }">↻</span>
            <span>{{ refreshing ? '刷新中' : '刷新' }}</span>
          </button>

          <button
            type="button"
            class="rounded-lg border px-2 py-1 text-[11px] transition-colors"
            :class="
              desktopNotifyEnabled
                ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-400'
                : 'border-ui-hairline bg-ui-surface-2 text-ui-text-3 hover:text-ui-text'
            "
            title="开启/关闭新买卖点信号桌面通知提醒"
            @click="toggleDesktopNotify"
          >
            {{ desktopNotifyEnabled ? '🔔 提醒开' : '🔕 提醒' }}
          </button>

          <span v-if="lastUpdatedAt" class="font-mono text-[11px] text-ui-text-3">
            更新 {{ lastUpdatedAt }}
          </span>

          <span
            v-if="!props.standaloneChart && monitorStatus"
            class="inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px]"
            :class="
              monitorStatus.wechat_health?.session_invalid
                ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                : monitorStatus.running && monitorStatus.wechat_enabled
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : 'border-ui-hairline bg-ui-surface-2 text-ui-text-3'
            "
            :title="
              monitorStatus.wechat_health?.session_invalid
                ? '微信会话过期，请给微信机器人发一条消息以刷新会话后自动恢复推送'
                : `后台监听已勾选标的(${monitorStatus.monitored_count ?? monitorStatus.pool_size ?? 0}/${monitorStatus.pool_size || 0}只) ${pushPeriodsLabel} 缠论买卖点`
            "
          >
            <span>{{
              monitorStatus.wechat_health?.session_invalid
                ? '⚠️ 微信待发声刷新'
                : monitorStatus.running && monitorStatus.wechat_enabled
                ? `📡 微信监听 ${pushPeriodsLabel} (${monitorStatus.monitored_count ?? monitorStatus.pool_size ?? 0}/${monitorStatus.pool_size || 0}只)`
                : '📡 监听未开启微信'
            }}</span>
          </span>

          <button
            v-if="!props.standaloneChart"
            type="button"
            class="rounded-lg border border-ui-hairline bg-ui-surface-2 px-2 py-1 text-[11px] text-ui-text-2 hover:border-accent hover:text-accent transition-colors"
            title="向微信发送一条当前标的的缠论测试推送"
            @click="sendTestWechatSignal"
          >
            {{ testPushMsg || '测试微信' }}
          </button>
        </div>

        <!-- 微信推送周期与买卖点类型多选配置 -->
        <div
          v-if="!props.standaloneChart"
          class="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-ui-hairline bg-ui-surface-2/60 px-2.5 py-1.5 text-[11px]"
        >
          <div class="flex flex-wrap items-center gap-1.5">
            <span class="text-ui-text-3 font-medium">微信推送周期(多选):</span>
            <label
              v-for="opt in PUSH_PERIOD_OPTIONS"
              :key="opt.key"
              class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 cursor-pointer border transition-colors select-none"
              :class="
                pushPeriods.includes(opt.key)
                  ? 'border-accent/60 bg-accent/15 text-accent font-medium'
                  : 'border-ui-hairline bg-ui-surface text-ui-text-3 hover:text-ui-text'
              "
            >
              <input
                type="checkbox"
                class="h-3 w-3 accent-accent cursor-pointer"
                :checked="pushPeriods.includes(opt.key)"
                @change="togglePushPeriod(opt.key)"
              >
              <span>{{ opt.label }}</span>
            </label>
          </div>

          <div class="flex flex-wrap items-center gap-1.5">
            <span class="text-ui-text-3 font-medium">买卖点(多选):</span>
            <label
              v-for="sig in PUSH_SIGNAL_OPTIONS"
              :key="sig.key"
              class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 cursor-pointer border transition-colors select-none"
              :class="
                pushSignalTypes.includes(sig.key)
                  ? sig.side === 'buy'
                    ? 'border-red-500/50 bg-red-500/15 text-red-300 font-medium'
                    : 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300 font-medium'
                  : 'border-ui-hairline bg-ui-surface text-ui-text-3 hover:text-ui-text'
              "
            >
              <input
                type="checkbox"
                class="h-3 w-3 cursor-pointer"
                :checked="pushSignalTypes.includes(sig.key)"
                @change="togglePushSignal(sig.key)"
              >
              <span>{{ sig.label }}</span>
            </label>

            <span class="mx-0.5 text-ui-hairline">|</span>
            <button
              type="button"
              class="rounded px-1.5 py-0.5 text-[10px] text-ui-text-3 hover:text-red-300 hover:bg-red-500/10 transition-colors"
              @click="selectSignalPreset('buy')"
            >
              只看买点
            </button>
            <button
              type="button"
              class="rounded px-1.5 py-0.5 text-[10px] text-ui-text-3 hover:text-emerald-300 hover:bg-emerald-500/10 transition-colors"
              @click="selectSignalPreset('sell')"
            >
              只看卖点
            </button>
            <button
              type="button"
              class="rounded px-1.5 py-0.5 text-[10px] text-ui-text-3 hover:text-accent hover:bg-accent/10 transition-colors"
              @click="selectSignalPreset('all')"
            >
              全选
            </button>
            <span v-if="pushConfigMsg" class="text-[10px] text-accent font-mono">{{ pushConfigMsg }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 新信号触发提示横幅 -->
    <div
      v-if="signalAlert"
      class="rounded-xl border px-3.5 py-2.5 text-xs flex items-center justify-between gap-3"
      :class="
        signalAlert.label?.includes('卖')
          ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-200'
          : 'border-red-500/50 bg-red-500/15 text-red-200'
      "
    >
      <div class="flex items-center gap-2">
        <span
          class="inline-flex h-2 w-2 rounded-full animate-ping"
          :class="signalAlert.label?.includes('卖') ? 'bg-emerald-400' : 'bg-red-400'"
        />
        <span>
          <strong :class="signalAlert.label?.includes('卖') ? 'text-emerald-300' : 'text-red-300'">新信号出现 [{{ signalAlert.detectedAt }}]:</strong>
          {{ signalAlert.name }} ({{ signalAlert.code }}) {{ signalAlert.period }}出现
          <strong class="text-white">【{{ signalAlert.label }}】</strong>({{ signalAlert.date }})
          <span v-if="signalAlert.desc"> — {{ signalAlert.desc }}</span>
        </span>
      </div>
      <button
        type="button"
        class="text-xs hover:text-white shrink-0"
        :class="signalAlert.label?.includes('卖') ? 'text-emerald-300' : 'text-red-300'"
        @click="signalAlert = null"
      >
        知道了
      </button>
    </div>

    <!-- 缠论形态诊断与目标位看板 -->
    <div
      v-if="chartData && !chartData.error"
      class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6"
    >
      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">现价 / 涨跌</p>
        <div class="mt-1 flex items-baseline gap-2">
          <span class="text-xl font-bold font-mono">¥{{ fmtPrice(chartData.last_price, currentStock.code, currentStock.name) }}</span>
          <span
            class="text-xs font-mono font-semibold"
            :class="(chartData.change_pct ?? 0) >= 0 ? 'text-up' : 'text-down'"
          >
            {{ (chartData.change_pct ?? 0) >= 0 ? '+' : '' }}{{ chartData.change_pct }}%
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">🎯 第一目标位 (Target 1)</p>
        <div class="mt-1 flex items-baseline gap-1.5">
          <span class="text-xl font-bold font-mono text-up">¥{{ fmtPrice(chartData.target1, currentStock.code, currentStock.name) }}</span>
          <span class="text-[10px] text-ui-text-3 font-mono">
            (+{{ (((chartData.target1 - chartData.last_price) / chartData.last_price) * 100).toFixed(1) }}%)
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">🚀 第二目标位 (Target 2)</p>
        <div class="mt-1 flex items-baseline gap-1.5">
          <span class="text-xl font-bold font-mono text-up">¥{{ fmtPrice(chartData.target2, currentStock.code, currentStock.name) }}</span>
          <span class="text-[10px] text-ui-text-3 font-mono">
            (+{{ (((chartData.target2 - chartData.last_price) / chartData.last_price) * 100).toFixed(1) }}%)
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">🛡️ 缠论防守止损位</p>
        <div class="mt-1 flex items-baseline gap-1.5">
          <span class="text-xl font-bold font-mono text-down">¥{{ fmtPrice(chartData.stop_loss, currentStock.code, currentStock.name) }}</span>
          <span class="text-[10px] text-ui-text-3 font-mono">
            ({{ (((chartData.stop_loss - chartData.last_price) / chartData.last_price) * 100).toFixed(1) }}%)
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">⚖️ 盈亏比评估</p>
        <div class="mt-1 flex items-baseline gap-1.5">
          <span class="text-xl font-bold font-mono text-amber-400">
            {{ chartData.risk_reward > 0 ? chartData.risk_reward : '1.8' }}:1
          </span>
          <span class="text-[10px] text-ui-text-3">
            {{ chartData.risk_reward >= 2.0 ? '空间充足' : '适度防守' }}
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">缠论结构识别</p>
        <div class="mt-1 text-xs text-ui-text font-medium truncate" :title="chartData.summary">
          {{ chartData.latest_marker ? chartData.latest_marker.label + '已就绪' : '笔延伸中' }}
        </div>
      </div>
    </div>

    <!-- 走势诊断摘要 -->
    <div
      v-if="chartData && chartData.summary"
      class="rounded-xl border border-accent/30 bg-accent/5 p-3 text-xs text-ui-text-2 flex items-center justify-between gap-3"
    >
      <div class="flex items-center gap-2">
        <span class="inline-block h-2 w-2 rounded-full bg-accent animate-pulse" />
        <span><strong class="text-ui-text">缠论结构诊断:</strong> {{ chartData.summary }}</span>
      </div>
      <button
        type="button"
        class="text-xs font-semibold text-accent hover:underline flex items-center gap-1 shrink-0"
        @click="openExternalQuote(currentSymbol)"
      >
        <span>同花顺/行情端对照</span>
        <span>↗</span>
      </button>
    </div>

    <!-- 主图表区域：顶部周期栏与专业同花顺交互画图工具条 -->
    <div class="card rounded-2xl border border-ui-hairline bg-ui-surface p-4 space-y-3">
      <!-- K线区域正上方控制栏：周期切换 (日、30、5) + 滚动到最新 + 画图工具箱 + 调色板 -->
      <div class="flex flex-wrap items-center justify-between gap-2.5 border-b border-ui-hairline pb-3">
        <!-- 左侧：周期切换 (日、30、5) 与滚动到最近按钮 -->
        <div class="flex items-center gap-2">
          <!-- 周期切换按钮 (按要求：放在 K 线区域上方，分别为日，30，5) -->
          <div class="flex items-center rounded-lg bg-ui-surface-2 p-0.5 border border-ui-hairline">
            <button
              type="button"
              class="rounded-md px-3 py-1 text-xs font-bold transition-all"
              :class="
                currentPeriod === 'daily'
                  ? 'bg-accent text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="日K线（拉取2024至今行情）"
              @click="selectPeriod('daily')"
            >
              日
            </button>
            <button
              type="button"
              class="rounded-md px-3 py-1 text-xs font-bold transition-all"
              :class="
                currentPeriod === '30m'
                  ? 'bg-accent text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="30分钟K线（近半年数据）"
              @click="selectPeriod('30m')"
            >
              30
            </button>
            <button
              type="button"
              class="rounded-md px-3 py-1 text-xs font-bold transition-all"
              :class="
                currentPeriod === 'intraday'
                  ? 'bg-accent text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="5分钟分时走势"
              @click="selectPeriod('intraday')"
            >
              5
            </button>
          </div>

          <!-- K线图滚动到最右边（最新行情）按钮 -->
          <button
            type="button"
            class="flex items-center gap-1.5 rounded-lg border border-accent/40 bg-accent/15 px-2.5 py-1 text-xs font-bold text-accent hover:bg-accent hover:text-white transition-all shadow-sm"
            title="一键将K线图平移至最右边（最新一根K线与现价）"
            @click="scrollToLatest"
          >
            <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
              <polygon points="5 4 15 12 5 20 5 4"></polygon>
              <line x1="19" y1="5" x2="19" y2="19"></line>
            </svg>
            <span>到最右边</span>
            <span v-if="chartData?.last_price" class="font-mono text-[11px] opacity-90">
              ¥{{ fmtPrice(chartData.last_price, currentStock.code, currentStock.name) }}
            </span>
          </button>
        </div>

        <!-- 中间/右侧：默认处于预览模式；点击「画图」后展开完整画图与编辑工具栏 -->
        <div class="flex flex-wrap items-center gap-2">
          <button
            v-if="!isDrawingMode"
            type="button"
            class="flex items-center gap-1.5 rounded-lg border border-ui-hairline bg-ui-surface-2 px-3 py-1 text-xs font-semibold text-ui-text hover:border-accent/60 hover:text-accent transition-all shadow-sm"
            title="开启画图编辑模式（可添加、拖动、放大缩小、改色和删除画线）"
            @click="enterDrawingMode"
          >
            <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
              <path d="M11.5 2.5l2 2-7.5 7.5-2.8.8.8-2.8 7.5-7.5z" />
            </svg>
            <span>画图</span>
            <span
              v-if="userDrawings.length > 0"
              class="rounded-full bg-accent/15 px-1.5 py-0.5 text-[10px] font-mono text-accent"
            >
              {{ userDrawings.length }}
            </span>
          </button>

          <template v-else>
            <!-- 调色板 (提供 6 款经典交易色选择) -->
            <div class="flex items-center gap-1 rounded-lg bg-ui-surface-2 px-2 py-1 border border-ui-hairline" title="选择画线与标记的颜色">
              <span class="text-[11px] text-ui-text-3 mr-0.5">颜色:</span>
              <button
                v-for="c in DRAW_COLORS"
                :key="c.value"
                type="button"
                class="h-4 w-4 rounded-full transition-transform hover:scale-125"
                :class="selectedColor === c.value ? 'ring-2 ring-white ring-offset-1 ring-offset-ui-surface scale-110' : 'opacity-70 hover:opacity-100'"
                :style="{ backgroundColor: c.value }"
                :title="selectedDrawingId ? `${c.label}（点击修改当前选中图形颜色）` : c.label"
                @click="handlePickColor(c.value)"
              />
            </div>

            <!-- 工具按钮组 -->
            <div class="flex flex-wrap items-center gap-1 rounded-lg bg-ui-surface-2 p-0.5 border border-ui-hairline">
              <button
                type="button"
                class="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium transition-all"
                :class="
                  activeTool === 'pan'
                    ? 'bg-accent text-white shadow-sm'
                    : 'text-ui-text-2 hover:text-ui-text'
                "
                title="点击任意画线或矩形即可选中、拖动平移与缩放"
                @click="selectTool('pan')"
              >
                <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M3.5 2.5L12 8.2l-3.8.9-1.9 3.6-2.8-10.2z" />
                </svg>
                <span>编辑</span>
              </button>

            <button
              type="button"
              class="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'hline'
                  ? 'bg-amber-500 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击图表任意价位画水平支撑/阻力线（线体上方自动在右侧空隙显示价格）"
              @click="selectTool('hline')"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
                <line x1="2" y1="8" x2="14" y2="8" stroke-dasharray="3 2" />
                <circle cx="8" cy="8" r="1.5" fill="currentColor" stroke="none" />
              </svg>
              <span>水平线</span>
            </button>

            <!-- 划线支持线段 (两点连接自由线段，支持在右侧留白中划线) -->
            <button
              type="button"
              class="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'segment'
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="连续点击两点画线段/趋势线（支持在右侧留白空隙中延伸绘制）"
              @click="selectTool('segment')"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
                <line x1="3" y1="12.5" x2="13" y2="3.5" />
                <circle cx="3" cy="12.5" r="1.5" fill="currentColor" stroke="none" />
                <circle cx="13" cy="3.5" r="1.5" fill="currentColor" stroke="none" />
              </svg>
              <span>线段</span>
            </button>

            <!-- 矩形画框（两点确定对角框选，适合手动画中枢/震荡箱体） -->
            <button
              type="button"
              class="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'rect'
                  ? 'bg-cyan-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="连续点击两点画矩形框（支持框选中枢区间与右侧留白延伸）"
              @click="selectTool('rect')"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5">
                <rect x="2.5" y="3.5" width="11" height="9" rx="1" fill="currentColor" fill-opacity="0.16" />
                <circle cx="2.5" cy="3.5" r="1.2" fill="currentColor" stroke="none" />
                <circle cx="13.5" cy="12.5" r="1.2" fill="currentColor" stroke="none" />
              </svg>
              <span>矩形</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'target'
                  ? 'bg-purple-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击图表位置打上目标位标记"
              @click="selectTool('target')"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4">
                <circle cx="8" cy="8" r="5.5" />
                <circle cx="8" cy="8" r="2.2" />
                <circle cx="8" cy="8" r="0.8" fill="currentColor" stroke="none" />
              </svg>
              <span>目标位</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'arrow_up'
                  ? 'bg-red-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击添加买入多头箭头"
              @click="selectTool('arrow_up')"
            >
              <svg class="h-3.5 w-3.5 shrink-0 text-red-400" :class="activeTool === 'arrow_up' ? '!text-white' : ''" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <line x1="8" y1="13" x2="8" y2="3" />
                <polyline points="4.5 6.5 8 3 11.5 6.5" />
              </svg>
              <span>多箭头</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'arrow_down'
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击添加卖出空头箭头"
              @click="selectTool('arrow_down')"
            >
              <svg class="h-3.5 w-3.5 shrink-0 text-emerald-400" :class="activeTool === 'arrow_down' ? '!text-white' : ''" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <line x1="8" y1="3" x2="8" y2="13" />
                <polyline points="4.5 9.5 8 13 11.5 9.5" />
              </svg>
              <span>空箭头</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'label'
                  ? 'bg-blue-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击添加精准价格气泡"
              @click="selectTool('label')"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round">
                <path d="M2.5 8.2V3.5h4.7l6 6-4.7 4.7-6-6z" />
                <circle cx="5.2" cy="6.2" r="0.9" fill="currentColor" stroke="none" />
              </svg>
              <span>标价</span>
            </button>
          </div>

          <!-- 删除选中 / 撤销 / 清空 -->
          <div class="flex items-center gap-1.5">
            <button
              type="button"
              class="flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors disabled:opacity-40"
              :class="
                selectedDrawingId
                  ? 'border-ui-danger/50 bg-ui-danger/15 text-ui-danger hover:bg-ui-danger hover:text-white'
                  : 'border-ui-hairline bg-ui-surface-2 text-ui-text-2'
              "
              :disabled="!selectedDrawingId"
              title="删除当前选中的图形或画线（快捷键 Delete / Backspace）"
              @click="handleDeleteSelectedDrawing"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
                <line x1="4" y1="4" x2="12" y2="12" />
                <line x1="12" y1="4" x2="4" y2="12" />
              </svg>
              <span>删选中</span>
            </button>
            <button
              type="button"
              class="flex items-center gap-1 rounded-md border border-ui-hairline bg-ui-surface-2 px-2 py-1 text-xs text-ui-text-2 hover:text-ui-text disabled:opacity-40"
              :disabled="userDrawings.length === 0"
              title="撤销最近一次画线"
              @click="handleUndoDrawing"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
                <polyline points="5.5 4.5 2.5 7.5 5.5 10.5" />
                <path d="M3 7.5h7a3.5 3.5 0 1 1 0 7H8" />
              </svg>
              <span>撤销</span>
            </button>
            <button
              type="button"
              class="flex items-center gap-1 rounded-md border border-ui-hairline bg-ui-surface-2 px-2 py-1 text-xs text-ui-text-2 hover:text-ui-danger disabled:opacity-40"
              :disabled="userDrawings.length === 0"
              title="清空当前标的全部标记"
              @click="handleClearDrawings"
            >
              <svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
                <polyline points="3 4.5 13 4.5" />
                <path d="M6 4.5V3h4v1.5M5 4.5l.6 8.5h4.8l.6-8.5" />
              </svg>
              <span>清空</span>
            </button>
            <button
              type="button"
              class="flex items-center gap-1 rounded-md border border-ui-danger/50 bg-ui-danger/15 px-2.5 py-1 text-xs font-semibold text-ui-danger hover:bg-ui-danger hover:text-white transition-colors"
              title="退出画图，切回纯预览模式（Esc）"
              @click="exitDrawingMode"
            >
              <span>退出画图</span>
            </button>
          </div>
          </template>
        </div>
      </div>

      <!-- ECharts 容器 -->
      <div class="relative min-h-[640px] w-full" @mouseleave="hideStopLossHover">
        <!-- 画图编辑状态悬浮提示胶囊：采用绝对定位，不推挤图表高度，杜绝切换工具引发重绘闪烁 -->
        <div
          v-if="isDrawingMode"
          class="pointer-events-none absolute left-14 top-2.5 z-20 flex items-center gap-2 rounded-lg border border-accent/40 bg-slate-900/85 px-2.5 py-1 text-[11px] text-slate-100 shadow-lg backdrop-blur-md"
        >
          <span
            class="inline-block h-2.5 w-2.5 rounded-full border border-white/80 shrink-0"
            :style="{ backgroundColor: selectedColor }"
          />
          <span v-if="activeTool === 'pan'">
            编辑模式：点击选中图形，可拖动平移、拉四角放大缩小、点调色板换色，按 Delete 删除
          </span>
          <span v-else-if="activeTool === 'segment'">
            画线段：{{ segmentStartPoint ? `已定起点 ¥${segmentStartPoint.price.toFixed(pricePrecision.value)}，请点终点` : '请点击确定起点' }}
          </span>
          <span v-else-if="activeTool === 'rect'">
            画矩形：{{ segmentStartPoint ? `已定角点 ¥${segmentStartPoint.price.toFixed(pricePrecision.value)}，请点对角点` : '请点击确定第一角点' }}
          </span>
          <span v-else>
            请点击图表落点添加{{
              activeTool === 'hline'
                ? '水平线'
                : activeTool === 'target'
                ? '目标位'
                : activeTool === 'arrow_up'
                ? '多箭头'
                : activeTool === 'arrow_down'
                ? '空箭头'
                : '标价'
            }}
          </span>
        </div>
        <div
          v-if="loading"
          class="absolute inset-0 z-10 flex items-center justify-center bg-ui-surface/75 backdrop-blur-sm"
        >
          <div class="flex items-center gap-2 text-sm text-accent">
            <span class="inline-block h-5 w-5 animate-spin rounded-full border-2 border-accent border-t-transparent" />
            正在生成缠论多周期笔、中枢与买卖点标记…
          </div>
        </div>

        <div
          v-if="errorMsg"
          class="absolute inset-0 z-10 flex items-center justify-center p-8 text-center text-sm text-ui-danger"
        >
          {{ errorMsg }}
        </div>

        <div ref="chartEl" class="h-[640px] w-full cursor-crosshair" />

        <!-- 鼠标悬停止损线浮层：展示止损价与当前价距止损还需下跌幅度 -->
        <div
          v-if="stopLossHover.visible && stopLossTooltipInfo && !loading && !errorMsg"
          class="pointer-events-none absolute z-30 w-[204px] rounded-[10px] border px-3 py-2 text-xs text-gray-100 shadow-2xl"
          :style="{
            left: `${stopLossHover.left}px`,
            top: `${stopLossHover.top}px`,
            backgroundColor: 'rgba(15, 23, 42, 0.95)',
            borderColor: 'rgba(34, 197, 94, 0.5)',
            boxShadow: '0 10px 26px rgba(0, 0, 0, 0.45)',
            backdropFilter: 'blur(8px)',
            fontVariantNumeric: 'tabular-nums',
          }"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold text-down text-[11px]">🛡️ 止损</span>
            <span
              class="inline-flex items-center rounded px-1.5 py-0.5 font-mono text-[11px] font-bold"
              :style="{
                background: stopLossTooltipInfo.broken ? 'rgba(34, 197, 94, 0.24)' : 'rgba(34, 197, 94, 0.14)',
                color: '#22c55e',
              }"
            >
              {{ stopLossTooltipInfo.badgeText }}
            </span>
          </div>
          <div class="mt-1.5 flex items-baseline justify-between gap-2">
            <span class="font-mono text-lg font-bold leading-tight text-down">
              ¥{{ stopLossTooltipInfo.stopPriceText }}
            </span>
            <span v-if="stopLossTooltipInfo.diffText" class="font-mono text-[11px] font-semibold text-down">
              {{ stopLossTooltipInfo.diffText }}
            </span>
          </div>
          <div
            class="mt-1.5 flex items-center justify-between gap-2 border-t pt-1 text-[11px]"
            style="border-color: rgba(51, 65, 85, 0.8);"
          >
            <span class="text-slate-400">现价</span>
            <span class="font-mono font-medium text-slate-100">{{ stopLossTooltipInfo.lastPriceText }}</span>
          </div>
        </div>

        <!-- K线图内右下方浮动悬浮胶囊：到最右边 -->
        <button
          v-if="chartData && !loading"
          type="button"
          class="absolute bottom-16 right-5 z-20 flex items-center gap-1.5 rounded-full border border-accent/60 bg-ui-surface/90 backdrop-blur-md px-3.5 py-1.5 text-xs font-bold text-accent shadow-xl hover:bg-accent hover:text-white hover:border-accent transition-all group cursor-pointer"
          title="点击一键回到最新行情（到最右边）"
          @click="scrollToLatest"
        >
          <svg class="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
            <polygon points="5 4 15 12 5 20 5 4"></polygon>
            <line x1="19" y1="5" x2="19" y2="19"></line>
          </svg>
          <span>到最右边</span>
          <span v-if="chartData?.last_price" class="font-mono text-[11px] opacity-80">
            ¥{{ chartData.last_price }}
          </span>
        </button>
      </div>

      <!-- 底部图例与图示说明 -->
      <div class="flex flex-wrap items-center justify-between gap-3 border-t border-ui-hairline pt-3 text-xs text-ui-text-3">
        <div class="flex flex-wrap items-center gap-4">
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2 w-4 bg-[#ef4444]" />
            <span>向上笔</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2 w-4 bg-[#06b6d4]" />
            <span>向下笔</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2.5 w-4 border-2 border-[#f59e0b] bg-[#f59e0b]/30 shadow-sm" />
            <span class="font-bold text-amber-400">★ 最近中枢(高亮)</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2.5 w-4 border border-dashed border-[#9ca3af] bg-[#6b7280]/10" />
            <span>历史中枢</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2.5 w-2.5 rounded-full bg-red-500" />
            <span>1买/2买/3买</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2.5 w-2.5 rounded-full bg-emerald-500" />
            <span>1卖/2卖/3卖</span>
          </div>
          <div class="flex items-center gap-1.5" title="盘中曾触发但后续因跌破信号位或笔延伸结构重构而失效的历史留痕">
            <span class="inline-block h-2.5 w-2.5 rounded-full bg-red-500/70 border border-dashed border-red-200" />
            <span>失效信号(半透明留痕)</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2 w-4 border-b-2 border-dashed border-[#ef4444]" />
            <span>目标位</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2 w-4 border-b-2 border-dashed border-[#22c55e]" />
            <span>防守止损位</span>
          </div>
        </div>
        <div class="text-[11px]">
          提示: 默认预览模式不可误改画线；点击「画图」进入编辑状态并展开工具栏，可点击任意矩形/线段/水平线/标价拖动、拉角点放大缩小、换色及按 Delete 单个删除，点击「退出画图」恢复预览。
        </div>
      </div>
    </div>
  </div>
</template>
