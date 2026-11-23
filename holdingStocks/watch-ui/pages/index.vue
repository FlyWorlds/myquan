<script setup lang="ts">
import type { HoldingRow, StrategyPicks } from '~/types/snapshot'
import { otherAlertRows } from '~/utils/buyAlerts'
import { sellAlerts } from '~/utils/sellAlerts'
import { selectionRows } from '~/utils/selectionRows'
import { createAlertPriceOrder, stickAlertRows } from '~/utils/alertBoard'

const store = useWatchStore()
const { error: databaseError } = useDatabaseHoldings()
const { snapshot, strategies, wsStatus, wsDisconnected, privacyHidden } = storeToRefs(store)

const activeTab = ref('holdings')

if (import.meta.client) {
  activeTab.value = localStorage.getItem('holdings_active_tab') || 'holdings'
}

function storedOption<T extends string>(key: string, fallback: T, allowed: readonly T[]): T {
  if (!import.meta.client) return fallback
  const val = localStorage.getItem(key) as T | null
  return val && allowed.includes(val) ? val : fallback
}

function storedNumber(key: string, fallback: number): number {
  if (!import.meta.client) return fallback
  const val = Number(localStorage.getItem(key))
  return Number.isFinite(val) && val > 0 ? val : fallback
}

function storedBool(key: string, fallback: boolean): boolean {
  if (!import.meta.client) return fallback
  const val = localStorage.getItem(key)
  if (val === '1') return true
  if (val === '0') return false
  return fallback
}

const showPlanModal = ref(false)
const pendingPlanCount = ref(0)
async function fetchPlanCount() {
  try {
    const res = await $fetch<{ items: any[] }>('/api/trading-plans')
    pendingPlanCount.value = (res.items || []).filter(x => x.status === 'pending').length
  } catch {
    /* ignore */
  }
}
onMounted(fetchPlanCount)

// 多账户切换与记忆
const { reloadSnapshot } = useWatchWs()
const {
  accounts: accountsList,
  activeAccountId: currentAccountId,
  initActiveAccount,
  fetchAccounts,
  switchAccount,
} = useAccounts()

onMounted(() => {
  initActiveAccount()
  void fetchAccounts()
  if (currentAccountId.value && currentAccountId.value !== 'acc_default') {
    void reloadSnapshot(currentAccountId.value)
  }
})

function onAccountChange(aid: string) {
  void switchAccount(aid)
  void reloadSnapshot(aid)
}

function onAccountRefresh() {
  void fetchAccounts()
  void reloadSnapshot(currentAccountId.value)
}

/** 策略一固定紧随持仓；其它策略保留服务端顺序。 */
const strategyTabs = computed(() => {
  const tabs = strategies.value.length ? strategies.value : snapshot.value?.strategies || []
  return [...tabs.filter((tab) => tab.id === 'strategy1'), ...tabs.filter((tab) => tab.id !== 'strategy1' && tab.id !== 'strategy17')]
})

const validTabIds = computed(() => new Set(['holdings', 'chan_analysis', ...strategyTabs.value.map((t) => t.id)]))

watch(
  strategyTabs,
  () => {
    if (!validTabIds.value.has(activeTab.value)) activeTab.value = 'holdings'
  },
  { immediate: true },
)

watch(activeTab, (v) => {
  if (!import.meta.client) return
  try {
    localStorage.setItem('holdings_active_tab', v)
  } catch {
    /* ignore */
  }
})

function tabLabel(id: string) {
  return strategyTabs.value.find((t) => t.id === id)?.label || id
}

const strategy1Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy1'))
const strategy2Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy2'))
const strategy3Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy3'))
const strategy8Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy8'))
const strategy15Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy15'))
const strategy16Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy16'))
const strategy16bTab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy16b'))
const strategy17Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy17'))
const strategy37Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy37'))
const strategy38Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy38'))


type Strategy16BPriceMax = '50' | '100' | '200' | 'none'

interface Strategy16BSelectResponse {
  params?: Record<string, unknown>
  pool?: {
    label?: string
    n_picks?: number
    n_concepts?: number
    n_used_concepts?: number
    source?: string
    note?: string
    errors?: string[]
  }
  picks?: StrategyPicks
  rows?: HoldingRow[]
  error?: string
  detail?: string
}

const strategy16bHorizonMonths = ref(storedNumber('strategy16b_horizon_months', 3))
const strategy16bMaxConcepts = ref(storedNumber('strategy16b_max_concepts', 40))
const strategy16bPerConcept = ref(storedNumber('strategy16b_per_concept', 2))
const strategy16bTargetPool = ref(storedNumber('strategy16b_target_pool', 30))
const strategy16bPriceMax = ref<Strategy16BPriceMax>(
  storedOption('strategy16b_price_max', '100', ['50', '100', '200', 'none'] as const),
)
const strategy16bExcludeSt = ref(storedBool('strategy16b_exclude_st', true))
const strategy16bExcludeChinext = ref(storedBool('strategy16b_exclude_chinext', true))
const strategy16bExcludeStar = ref(storedBool('strategy16b_exclude_star', true))
const strategy16bExcludeBse = ref(storedBool('strategy16b_exclude_bse', true))
const strategy16bLoading = ref(false)
const strategy16bGroupLoading = ref(false)
const strategy16bElapsed = ref(0)
let strategy16bRequest = 0
const strategy16bError = ref('')
const strategy16bResult = ref<Strategy16BSelectResponse | null>(null)

watch(strategy16bHorizonMonths, (v) => import.meta.client && localStorage.setItem('strategy16b_horizon_months', String(v)))
watch(strategy16bMaxConcepts, (v) => import.meta.client && localStorage.setItem('strategy16b_max_concepts', String(v)))
watch(strategy16bPerConcept, (v) => import.meta.client && localStorage.setItem('strategy16b_per_concept', String(v)))
watch(strategy16bTargetPool, (v) => import.meta.client && localStorage.setItem('strategy16b_target_pool', String(v)))
watch(strategy16bPriceMax, (v) => import.meta.client && localStorage.setItem('strategy16b_price_max', v))
watch(strategy16bExcludeSt, (v) => import.meta.client && localStorage.setItem('strategy16b_exclude_st', v ? '1' : '0'))
watch(strategy16bExcludeChinext, (v) => import.meta.client && localStorage.setItem('strategy16b_exclude_chinext', v ? '1' : '0'))
watch(strategy16bExcludeStar, (v) => import.meta.client && localStorage.setItem('strategy16b_exclude_star', v ? '1' : '0'))
watch(strategy16bExcludeBse, (v) => import.meta.client && localStorage.setItem('strategy16b_exclude_bse', v ? '1' : '0'))

const strategy16bParamsDirty = computed(() => {
  const p = strategy16bResult.value?.params as Record<string, unknown> | undefined
  if (!p) return true
  const pPrice = p.price_max == null ? 'none' : String(Number(p.price_max))
  return (
    Number(p.horizon_months ?? 3) !== Number(strategy16bHorizonMonths.value) ||
    Number(p.max_concepts ?? 40) !== Number(strategy16bMaxConcepts.value) ||
    Number(p.per_concept ?? 2) !== Number(strategy16bPerConcept.value) ||
    Number(p.target_pool ?? 30) !== Number(strategy16bTargetPool.value) ||
    pPrice !== strategy16bPriceMax.value ||
    Boolean(p.exclude_st ?? true) !== Boolean(strategy16bExcludeSt.value) ||
    Boolean(p.exclude_chinext ?? true) !== Boolean(strategy16bExcludeChinext.value) ||
    Boolean(p.exclude_star ?? true) !== Boolean(strategy16bExcludeStar.value) ||
    Boolean(p.exclude_bse ?? true) !== Boolean(strategy16bExcludeBse.value)
  )
})

const strategy16bDynamicPicks = computed(() => strategy16bResult.value?.picks || strategy16bTab.value?.picks)
const strategy16bListVersion = ref(0)
const strategy16bDynamicRows = computed(() => {
  const snapRows = snapshot.value?.strategy16b || []
  const resultRows = strategy16bResult.value?.rows || []
  const mergedRows = [...resultRows, ...snapRows]
  let base: any[] = []
  if (strategy16bResult.value) {
    base = selectionRows(strategy16bResult.value.picks, mergedRows)
  } else if (snapRows.length) {
    base = snapRows
  } else {
    const codes = new Set((strategy16bDynamicPicks.value?.items || []).map((it) => String(it.code || '').slice(-6)))
    base = (snapshot.value?.strategy16 || []).filter((row) => codes.has(String(row.代码 || '')))
  }
  // 公共自选池额外追加合并：不占策略限定配额
  const seenCodes = new Set(base.map((r) => String(r.代码 || '').slice(-6)))
  const poolForSelf = (snapshot.value?.strategy16 || snapshot.value?.strategy1 || snapRows) as any[]
  const selfRows = poolForSelf.filter((r) => {
    const isSelf = r.pool_src === 'self' || r.池来源 === '自选' || r.self_watch
    return isSelf && !seenCodes.has(String(r.代码 || '').slice(-6))
  })
  return [...base, ...selfRows]
})

function strategy16bQuery() {
  const qs = new URLSearchParams({
    horizonMonths: String(strategy16bHorizonMonths.value),
    maxConcepts: String(strategy16bMaxConcepts.value),
    perConcept: String(strategy16bPerConcept.value),
    targetPool: String(strategy16bTargetPool.value),
    priceMax: strategy16bPriceMax.value === 'none' ? 'none' : strategy16bPriceMax.value,
    excludeSt: strategy16bExcludeSt.value ? '1' : '0',
    excludeChinext: strategy16bExcludeChinext.value ? '1' : '0',
    excludeStar: strategy16bExcludeStar.value ? '1' : '0',
    excludeBse: strategy16bExcludeBse.value ? '1' : '0',
  })
  return `/api/strategy16b/select?${qs.toString()}`
}

async function runStrategy16bSelect(): Promise<Strategy16BSelectResponse | null> {
  if (strategy16bLoading.value) return null
  const request = ++strategy16bRequest
  strategy16bElapsed.value = 0
  const timer = setInterval(() => { strategy16bElapsed.value++ }, 1000)
  strategy16bLoading.value = true
  strategy16bError.value = ''
  try {
    const res = await $fetch<Strategy16BSelectResponse>(strategy16bQuery(), { cache: 'no-store', timeout: 180_000, retry: 0 })
    if (request !== strategy16bRequest) return null
    if (res.error) throw new Error(res.detail || res.error)
    strategy16bResult.value = res
    strategy16bListVersion.value++
    return res
  } catch (err) {
    if (request === strategy16bRequest) strategy16bError.value = (err as any)?.data?.detail || (err as any)?.data?.error || (err instanceof Error ? err.message : String(err))
    return null
  } finally {
    clearInterval(timer)
    strategy16bLoading.value = false
  }
}

async function ensureStrategy16bSelection(): Promise<Strategy16BSelectResponse | null> {
  if (!strategy16bResult.value || strategy16bParamsDirty.value) {
    return await runStrategy16bSelect()
  }
  return strategy16bResult.value
}

function loadStrategy16bSelection(selection: Strategy16BSelectResponse) {
  strategy16bRequest++
  strategy16bError.value = ''
  strategy16bResult.value = selection
  strategy16bListVersion.value++
  const p = selection.params as any
  if (!p) return
  if (p.horizon_months != null) strategy16bHorizonMonths.value = Number(p.horizon_months)
  if (p.max_concepts != null) strategy16bMaxConcepts.value = Number(p.max_concepts)
  if (p.per_concept != null) strategy16bPerConcept.value = Number(p.per_concept)
  if (p.target_pool != null) strategy16bTargetPool.value = Number(p.target_pool)
  strategy16bPriceMax.value = (p.price_max == null ? 'none' : String(Number(p.price_max))) as Strategy16BPriceMax
  if (p.exclude_st != null) strategy16bExcludeSt.value = Boolean(p.exclude_st)
  if (p.exclude_chinext != null) strategy16bExcludeChinext.value = Boolean(p.exclude_chinext)
  if (p.exclude_star != null) strategy16bExcludeStar.value = Boolean(p.exclude_star)
  if (p.exclude_bse != null) strategy16bExcludeBse.value = Boolean(p.exclude_bse)
}

function resetStrategy16bParams() {
  strategy16bHorizonMonths.value = 3
  strategy16bMaxConcepts.value = 40
  strategy16bPerConcept.value = 2
  strategy16bTargetPool.value = 30
  strategy16bPriceMax.value = '100'
  strategy16bExcludeSt.value = true
  strategy16bExcludeChinext.value = true
  strategy16bExcludeStar.value = true
  strategy16bExcludeBse.value = true
}
const loading = computed(() => {
  // 仅「还没有任何快照」时全屏挡；boot 预热中仍展示 Tab，避免午休/收盘卡死在连接页
  if (snapshot.value) return false
  return wsStatus.value.includes('连接') || wsStatus.value.includes('加载')
})
const bootWarming = computed(() => Boolean(snapshot.value?.boot))

const rawSlotHoldings = computed(() =>
  (snapshot.value?.holdings || []).filter(
    (r) => Boolean(r.置顶) && Number(r.持仓) > 0,
  ),
)

function closedTimeKey(r: Record<string, any>): string {
  for (const k of ['平仓时间', '卖出时间', '卖信号时间', '策略出场时间', '信号时刻', '信号时间']) {
    const v = r[k]
    if (v != null && String(v).trim()) {
      return String(v).trim()
    }
  }
  return '9999-99-99 99:99:99'
}

const closedHoldings = computed(() => {
  const rawList = (snapshot.value?.closedHoldings ?? snapshot.value?.holdings ?? []).filter((r) => {
    if (Number(r.持仓) > 0) return false
    // 今日平仓：纸面卖出（已实现）或三槽留痕；策略回放止损不进
    return Boolean(r.已实现) || Boolean(r.三槽平仓)
  })
  const deduped = new Map<string, typeof rawList[0]>()
  for (const r of rawList) {
    const code = String(r.代码 || '')
    if (!code) continue
    const existing = deduped.get(code)
    if (!existing || closedTimeKey(r) >= closedTimeKey(existing)) {
      deduped.set(code, r)
    }
  }
  return Array.from(deduped.values()).sort((a, b) => {
    const ta = closedTimeKey(a)
    const tb = closedTimeKey(b)
    if (ta !== tb) return ta.localeCompare(tb)
    return String(a.代码 || '').localeCompare(String(b.代码 || ''))
  })
})

const sellAlertRows = computed(() => sellAlerts(snapshot.value?.holdings || [], closedHoldings.value))

function isPaperHoldRow(r: (typeof rawSlotHoldings.value)[number]) {
  return Number(r.持仓) <= 0 && String(r.持仓状态 || '') === '策略持有'
}

const rawPaperHoldings = computed(() => {
  const taken = new Set(
    [...rawSlotHoldings.value, ...closedHoldings.value].map((r) => String(r.代码 || '')),
  )
  return (snapshot.value?.holdings || []).filter(
    (r) => !taken.has(String(r.代码 || '')) && isPaperHoldRow(r),
  )
})

function byBuyTime(a: HoldingRow, b: HoldingRow): number {
  const key = (row: HoldingRow) => String(row.买入时间 || row.buy_time || row.策略入场时间 || '').trim().replace('T', ' ') || '9999-99-99 99:99:99'
  return key(a).localeCompare(key(b)) || String(a.代码 || '').localeCompare(String(b.代码 || ''))
}

const slotHoldings = computed(() => rawSlotHoldings.value.slice().sort(byBuyTime))
const paperHoldings = computed(() => rawPaperHoldings.value.slice().sort(byBuyTime))
const alertCards = ref<HoldingRow[]>([])
const buyEventCards = computed(() => snapshot.value?.buySignals || [])
const otherAlertCards = computed(() => {
  const sellCodes = new Set(sellAlertRows.value.map((item) => String(item.row.代码 || '')))
  const slotCodes = new Set(slotHoldings.value.map((item) => String(item.代码 || '')))
  const candidates = otherAlertRows(alertCards.value, buyEventCards.value)
  const seen = new Set<string>()
  return candidates.filter((row) => {
    const c = String(row.代码 || '')
    if (!c || sellCodes.has(c) || slotCodes.has(c) || seen.has(c)) return false
    seen.add(c)
    return true
  })
})
const alertPoolCount = computed(() => sellAlertRows.value.length + buyEventCards.value.length + otherAlertCards.value.length)
const alertPriceOrder = createAlertPriceOrder(5_000, 3_000)
let alertSortTimer: ReturnType<typeof setTimeout> | undefined
onBeforeUnmount(() => {
  if (alertSortTimer != null) clearTimeout(alertSortTimer)
})

function armAlertTimer(now: number) {
  if (!import.meta.client || alertSortTimer != null || !alertCards.value.length) return
  const wait = alertPriceOrder.remaining(now)
  if (wait <= 0) return
  alertSortTimer = setTimeout(() => {
    alertSortTimer = undefined
    const t = performance.now()
    alertCards.value = alertPriceOrder.update(alertCards.value, t)
    armAlertTimer(t)
  }, wait)
}

watch(
  snapshot,
  (snap) => {
    const now = performance.now()
    const taken = new Set([
      ...rawPaperHoldings.value.map((row) => String(row.代码 || '')),
      ...rawSlotHoldings.value.map((row) => String(row.代码 || '')),
      ...closedHoldings.value.map((row) => String(row.代码 || '')),
    ])
    const incoming = (snap?.holdings || [])
      .filter((row) => !taken.has(String(row.代码 || '')) && !row.已实现 && !row.槽位留痕)
      .map((row) => Number(row.持仓 || 0) > 0 ? { ...row, 置顶: true } : row)
    const quotes = new Map<string, HoldingRow>()
    for (const row of [...(snap?.strategy1 || []), ...(snap?.strategy16 || [])]) {
      const code = String(row.代码 || '')
      if (code && !quotes.has(code)) quotes.set(code, row)
    }
    const latest = stickAlertRows(alertCards.value, incoming, taken, quotes)
    alertCards.value = alertPriceOrder.update(latest, now)
    // Never debounce the snapshot or restart this timer on each quote.
    armAlertTimer(now)
  },
  { immediate: true },
)
const slotMeta = computed(() => snapshot.value?.slotMeta)
const closedCount = computed(() => closedHoldings.value.length)
</script>

<template>
  <div class="page-shell" :class="{ 'privacy-hidden': privacyHidden }">
    <header class="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-ui-hairline pb-4">
      <div>
        <div class="flex flex-wrap items-center gap-2.5">
          <h1 class="text-2xl font-bold text-ui-text">持仓盯盘</h1>
          <span class="text-sm font-bold text-red-500">义无反顾地执行自己的决策，并坦然承担决策带来的后果。</span>
        </div>
        <p class="text-xs" :class="databaseError ? 'text-ui-danger' : 'text-ui-text-2'">
          {{ databaseError || (store.paperState ? `数据库持仓 · 版本 ${store.paperState.revision}` : '连接数据库持仓…') }}
        </p>
        <p class="text-sm text-ui-text-2">
          <span class="sensitive">{{ snapshot?.strategy?.name || '策略一' }}</span>
          · {{ snapshot?.strategy?.factorsLabel }}
          <span v-if="snapshot?.latencyProfile?.mode === 'opening_fast'" class="ml-2 rounded-full bg-accent/15 px-2 py-0.5 text-xs font-semibold text-accent" title="9:25–9:40 优先更新行情和触发信号">开盘加速</span>
          · <span :class="wsDisconnected ? 'font-semibold text-ui-danger' : ''">{{ snapshot?.clock || '—' }}</span>
          <span class="ml-2 rounded-full bg-accent/15 px-2 py-0.5 text-xs font-semibold text-accent">{{ snapshot?.phase }}</span>
          ·
          <span
            class="text-xs"
            :class="wsDisconnected ? 'font-semibold text-ui-danger' : 'text-ui-text-3'"
          >
            {{ wsStatus }}
          </span>
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <!-- 交易计划按钮（开盘前必看，高亮显眼设计） -->
        <button
          type="button"
          class="btn-plan-hero group"
          title="开盘交易计划（支持编辑、删除、置顶）"
          @click="showPlanModal = true"
        >
          <svg
            class="h-4 w-4 text-amber-300 transition-transform group-hover:scale-110"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2.2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" />
            <rect x="8" y="2" width="8" height="4" rx="1" ry="1" />
            <path d="M9 14l2 2 4-4" />
          </svg>
          <span class="font-bold tracking-wide">交易计划</span>
          <span
            v-if="pendingPlanCount > 0"
            class="plan-count-badge"
          >
            {{ pendingPlanCount }}
          </span>
        </button>

        <button type="button" class="btn btn-ghost" @click="store.togglePrivacy()">
          {{ privacyHidden ? '显示持仓' : '隐藏持仓' }}
        </button>
      </div>
    </header>

    <!-- 多维空仓全局风控与仓位控制警示条 -->
    <CashGateAlertBanner :account="snapshot?.account" />

    <nav class="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="盯盘视图">
      <button
        type="button"
        role="tab"
        class="tab-pill"
        :class="activeTab === 'holdings' ? 'tab-pill-active' : 'tab-pill-idle'"
        :aria-selected="activeTab === 'holdings'"
        @click="activeTab = 'holdings'"
      >
        持仓
      </button>
      <template v-for="tab in strategyTabs" :key="tab.id">
        <button
          type="button"
          role="tab"
          class="tab-pill"
          :class="activeTab === tab.id ? 'tab-pill-active' : 'tab-pill-idle'"
          :aria-selected="activeTab === tab.id"
          @click="activeTab = tab.id"
        >
          {{ tab.label }}
        </button>
        <button
          v-if="tab.id === 'strategy2'"
          type="button"
          role="tab"
          class="tab-pill flex items-center gap-1.5"
          :class="activeTab === 'chan_analysis' ? 'tab-pill-active' : 'tab-pill-idle'"
          :aria-selected="activeTab === 'chan_analysis'"
          @click="activeTab = 'chan_analysis'"
        >
          <span class="inline-block h-2 w-2 rounded-full bg-emerald-400"></span>
          缠论分析
        </button>
      </template>
    </nav>

    <div v-if="loading" class="card flex items-center justify-center gap-3 p-8 text-sm text-ui-text-2">
      <span class="inline-block h-5 w-5 animate-spin rounded-full border-2 border-ui-text-3 border-t-accent" />
      正在连接盯盘服务…
    </div>

    <div
      v-else-if="bootWarming"
      class="mb-4 overflow-hidden rounded-xl border border-accent/40 bg-ui-surface p-4 shadow-sm"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2.5">
          <span class="inline-block h-4 w-4 animate-spin rounded-full border-2 border-ui-text-3 border-t-accent" />
          <span class="text-sm font-semibold text-ui-text">
            系统正在启动与预热行情
            <span v-if="snapshot?.bootProgress?.step" class="ml-1 text-xs font-normal text-ui-text-2">
              (第 {{ snapshot.bootProgress.step }}/{{ snapshot.bootProgress.totalSteps || 4 }} 步)
            </span>
          </span>
        </div>
        <div class="flex items-center gap-3 text-xs tabular-nums text-ui-text-3">
          <span v-if="snapshot?.bootProgress?.elapsedSec != null">已耗时 {{ snapshot.bootProgress.elapsedSec }}s</span>
          <span class="font-bold text-accent">{{ snapshot?.bootProgress?.percent ?? 30 }}%</span>
        </div>
      </div>

      <!-- 动态进度条 -->
      <div class="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-ui-hairline">
        <div
          class="h-full rounded-full bg-accent transition-all duration-300"
          :style="{ width: `${snapshot?.bootProgress?.percent ?? 30}%` }"
        />
      </div>

      <div class="mt-2 flex flex-wrap items-center justify-between gap-1 text-xs text-ui-text-2">
        <span>{{ snapshot?.bootProgress?.message || '行情预热中（午休/收盘也可用）· 首屏数据稍后自动刷新' }}</span>
        <span class="text-[11px] text-ui-text-3">非开市时段自动拉取上个交易日收盘基准，准备完毕后自动进入盯盘</span>
      </div>
    </div>

    <template v-if="!loading">
      <section v-show="activeTab === 'holdings'" class="space-y-4">
        <!-- 多账户胶囊切换与管理 -->
        <AccountSwitcher
          :accounts="accountsList"
          :active-account-id="currentAccountId"
          @change="onAccountChange"
          @refresh="onAccountRefresh"
        />

        <AccountSummary v-if="snapshot" :account="snapshot.account" :holdings="snapshot.holdings">
          <template v-if="snapshot.indices?.length" #aside>
            <IndexBar compact :indices="snapshot.indices" />
          </template>
        </AccountSummary>
        <SelfWatchlistManager />
        <p v-if="snapshot && !snapshot.holdings?.length" class="text-sm text-ui-text-2">暂无持仓/当日预警；实仓登记或定盘池出现买入预警后显示于此。</p>
        <template v-else>
          <div v-if="slotHoldings.length" class="space-y-2">
            <div class="flex flex-wrap items-baseline justify-between gap-2">
              <h2 class="text-sm font-semibold text-ui-text">
                纸面持仓（置顶）
                <span class="ml-1 font-normal text-ui-text-2">
                  占槽 {{ slotMeta?.occupiedCount ?? 0 }}/{{ slotMeta?.max ?? 5 }}
                  <template v-if="slotMeta?.maxNewSymbolsPerSession != null">
                    · 今日新增 {{ slotMeta?.buysToday ?? 0 }}/{{ slotMeta?.maxNewSymbolsPerSession ?? 2 }}
                  </template>
                </span>
              </h2>
              <p class="text-xs text-ui-text-3">按买入时间先后排序 · 仅默认策略池入槽</p>
            </div>
            <div class="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              <HoldingCard v-for="row in slotHoldings" :key="'slot-' + String(row.代码)" :row="row" :account-total="snapshot?.account?.accountTotal" />
            </div>
          </div>
          <div v-if="closedHoldings.length" class="space-y-2">
            <div class="flex flex-wrap items-baseline justify-between gap-2">
              <h2 class="text-sm font-semibold text-ui-text">
                今日平仓
                <span class="ml-1 font-normal text-ui-text-2">
                  {{ closedCount }} · 不占槽
                </span>
              </h2>
              <p class="text-xs text-ui-text-3">保留当日平仓记录，买回后仍显示 · 不占槽</p>
            </div>
            <div class="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              <HoldingCard v-for="row in closedHoldings" :key="'closed-' + String(row.记录ID || `${row.代码}-${row.平仓时间 || row.卖出时间 || ''}`)" :row="row" :account-total="snapshot?.account?.accountTotal" />
            </div>
          </div>
          <div v-if="alertPoolCount" class="space-y-2">
            <div class="flex flex-wrap items-baseline justify-between gap-2">
              <h2 class="text-sm font-semibold text-ui-text-2">
                {{ slotHoldings.length || closedHoldings.length || paperHoldings.length ? '预警' : '持仓列表' }}
                <span class="ml-1 font-normal text-ui-text-3">{{ alertPoolCount }}</span>
              </h2>
              <p class="text-xs text-ui-text-3">排序每5秒更新 · 触买当天保留 · 红色线内、灰色线外</p>
            </div>
            <div class="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              <HoldingCard
                v-for="item in sellAlertRows"
                :key="'sell-' + String(item.row.记录ID || item.row.代码) + item.state"
                dense
                band="inside"
                :sell-state="item.state"
                :sell-filled="item.filled"
                :row="item.row"
                :account-total="snapshot?.account?.accountTotal"
              />
              <HoldingCard
                v-for="row in buyEventCards"
                :key="'buy-event-' + String(row.记录ID)"
                dense band="inside" :row="row"
                :account-total="snapshot?.account?.accountTotal"
              />
              <HoldingCard
                v-for="row in otherAlertCards"
                :key="'other-' + String(row.代码)"
                dense
                :band="row.预警线内 === false ? 'outside' : 'inside'"
                :row="row"
                :account-total="snapshot?.account?.accountTotal"
              />
            </div>
          </div>
          <div v-if="paperHoldings.length" class="space-y-2">
            <div class="flex flex-wrap items-baseline justify-between gap-2">
              <h2 class="text-sm font-semibold text-ui-text-2">
                策略持有
                <span class="ml-1 font-normal text-ui-text-3">{{ paperHoldings.length }}</span>
              </h2>
              <p class="text-xs text-ui-text-3">日线回放仍持有、未入四槽 · 与策略十六「策略持有」同步</p>
            </div>
            <div class="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              <HoldingCard v-for="row in paperHoldings" :key="'paper-' + String(row.代码)" :row="row" :account-total="snapshot?.account?.accountTotal" />
            </div>
          </div>
        </template>
      </section>

      <section v-show="activeTab === 'strategy1'">
        <StrategyInfoPanel v-if="strategy1Tab" :tab="strategy1Tab" class="mb-4" />
        <Strategy1Selection />
        <Strategy1Panel
          v-if="snapshot"
          :rows="snapshot.strategy1 || []"
          signal-priority
          :phase="snapshot.phase"
          :slot-meta="snapshot.slotMeta"
          pool-category="策略池"
          status-mode="strategy"
          hide-position-high
          hide-buy-distance
          day-change-after-name
          trade-sides-after-day-high
        />
      </section>

      <section v-show="activeTab === 'strategy2'">
        <StrategyInfoPanel v-if="strategy2Tab" :tab="strategy2Tab" class="mb-4" />
        <Strategy2Panel
          v-if="snapshot"
          :tab="strategy2Tab"
          :payload="(snapshot as any)?.strategy2"
        />
      </section>

      <section v-show="activeTab === 'chan_analysis'">
        <ChanAnalysisWorkbench />
      </section>

      <section v-show="activeTab === 'strategy3'">
        <StrategyInfoPanel v-if="strategy3Tab" :tab="strategy3Tab" class="mb-4" />
        <Strategy3Panel
          v-if="snapshot"
          :tab="strategy3Tab"
          :payload="snapshot.strategy3"
          :phase="snapshot.phase"
        />
      </section>

      <section v-show="activeTab === 'strategy8'">
        <StrategyInfoPanel v-if="strategy8Tab" :tab="strategy8Tab" class="mb-4" />
        <Strategy8Panel
          v-if="snapshot"
          :tab="strategy8Tab"
          :payload="snapshot.strategy8"
          :phase="snapshot.phase"
        />
      </section>
      <section v-show="activeTab === 'strategy15'">
        <StrategyInfoPanel v-if="strategy15Tab" :tab="strategy15Tab" class="mb-4" />
        <Strategy15Panel
          v-if="snapshot"
          :payload="snapshot.strategy15"
          :phase="snapshot.phase"
        />
      </section>
      <section v-show="activeTab === 'strategy16'">
        <StrategyInfoPanel v-if="strategy16Tab" :tab="strategy16Tab" class="mb-4" />
        <Strategy1Panel
          v-if="snapshot"
          :rows="snapshot.strategy16 || []"
          signal-priority
          :phase="snapshot.phase"
          :slot-meta="snapshot.slotMeta"
          pool-category="因子27"
          status-mode="strategy"
          hide-position-high
          hide-buy-distance
          day-change-after-name
          trade-sides-after-day-high
        />
      </section>
      <section v-show="activeTab === 'strategy16b'">
        <StrategyInfoPanel v-if="strategy16bTab" :tab="strategy16bTab" class="mb-4" />
        <div class="card mb-4 rounded-2xl p-4 sm:p-5 space-y-5">
          <header class="flex flex-wrap items-center justify-between gap-3">
            <div><p class="text-xs text-ui-text-3">策略 16B / 股票池</p><h2 class="mt-1 text-lg font-semibold">构建你的选股分组</h2><p class="mt-1 text-xs text-ui-text-3">调整条件筛选，或载入保存的股票池继续研究。</p></div>
            <span v-if="strategy16bResult" class="rounded-full border border-ui-hairline px-3 py-1 text-xs text-ui-text-2">{{ strategy16bDynamicPicks?.items?.length || 0 }} 只股票</span>
          </header>
          <div class="grid gap-3 md:grid-cols-3 xl:grid-cols-6">
            <label class="text-xs font-semibold text-ui-text-2">
              回看月份
              <select v-model.number="strategy16bHorizonMonths" class="mt-1 w-full rounded-md border border-ui-hairline bg-ui-surface px-2 py-1.5 text-sm text-ui-text">
                <option :value="1">近1个月</option>
                <option :value="2">近2个月</option>
                <option :value="3">近3个月</option>
                <option :value="6">近6个月</option>
              </select>
            </label>
            <label class="text-xs font-semibold text-ui-text-2">
              概念数
              <select v-model.number="strategy16bMaxConcepts" class="mt-1 w-full rounded-md border border-ui-hairline bg-ui-surface px-2 py-1.5 text-sm text-ui-text">
                <option :value="20">Top20</option>
                <option :value="40">Top40</option>
                <option :value="80">Top80</option>
              </select>
            </label>
            <label class="text-xs font-semibold text-ui-text-2">
              每概念
              <select v-model.number="strategy16bPerConcept" class="mt-1 w-full rounded-md border border-ui-hairline bg-ui-surface px-2 py-1.5 text-sm text-ui-text">
                <option :value="1">1只</option>
                <option :value="2">2只</option>
                <option :value="3">3只</option>
              </select>
            </label>
            <label class="text-xs font-semibold text-ui-text-2">
              目标池
              <select v-model.number="strategy16bTargetPool" class="mt-1 w-full rounded-md border border-ui-hairline bg-ui-surface px-2 py-1.5 text-sm text-ui-text">
                <option :value="20">20只</option>
                <option :value="30">30只</option>
                <option :value="50">50只</option>
              </select>
            </label>
            <label class="text-xs font-semibold text-ui-text-2">
              价格上限
              <select v-model="strategy16bPriceMax" class="mt-1 w-full rounded-md border border-ui-hairline bg-ui-surface px-2 py-1.5 text-sm text-ui-text">
                <option value="50">50以下</option>
                <option value="100">100以下</option>
                <option value="200">200以下</option>
                <option value="none">不限</option>
              </select>
            </label>
            <div class="flex items-end gap-2">
              <button type="button" class="btn btn-primary" :disabled="strategy16bLoading || strategy16bGroupLoading" :aria-busy="strategy16bLoading" @click="runStrategy16bSelect">
                <svg v-if="strategy16bLoading" class="mr-2 inline-block h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="3" opacity=".25" /><path d="M12 3a9 9 0 0 1 9 9" stroke="currentColor" stroke-width="3" stroke-linecap="round" /></svg>
                {{ strategy16bLoading ? `筛选中 ${strategy16bElapsed}s` : '从全A筛选' }}
              </button>
              <button type="button" class="btn btn-ghost" :disabled="strategy16bLoading || strategy16bGroupLoading" @click="resetStrategy16bParams">
                重置
              </button>
            </div>
          </div>
          <div class="flex flex-wrap gap-x-4 gap-y-2 text-xs text-ui-text-2">
            <label class="inline-flex items-center gap-1">
              <input v-model="strategy16bExcludeSt" type="checkbox" class="h-4 w-4">
              非ST
            </label>
            <label class="inline-flex items-center gap-1">
              <input v-model="strategy16bExcludeChinext" type="checkbox" class="h-4 w-4">
              排除创业板
            </label>
            <label class="inline-flex items-center gap-1">
              <input v-model="strategy16bExcludeStar" type="checkbox" class="h-4 w-4">
              排除科创板
            </label>
            <label class="inline-flex items-center gap-1">
              <input v-model="strategy16bExcludeBse" type="checkbox" class="h-4 w-4">
              排除北交所
            </label>
          </div>
          <div class="text-xs text-ui-text-3">
            <template v-if="strategy16bResult?.pool">
              当前条件生成 {{ strategy16bResult.pool.n_picks ?? 0 }} 只 / {{ strategy16bResult.pool.n_used_concepts ?? 0 }} 个概念 · 来源 {{ strategy16bResult.pool.source || '—' }}
              <span v-if="strategy16bParamsDirty" class="ml-2 text-accent">（上方筛选条件已变更，点击「从全A筛选」或直接「保存分组」将按新条件重新筛选）</span>
            </template>
            <template v-else>
              默认等同策略16参数；点击生成后从全A概念成分重新选股，不覆盖策略16正式池。
            </template>
          </div>
          <p v-if="strategy16bError" class="text-xs text-ui-danger">{{ strategy16bError }}</p>
          <p v-if="strategy16bLoading" role="status" aria-live="polite" class="text-sm text-accent">正在获取概念与成分股行情并应用筛选条件，请稍候；完成后更新股票池。</p>
          <SelectionGroups :selection="strategy16bResult" :params-dirty="strategy16bParamsDirty" :prepare-selection="ensureStrategy16bSelection" :disabled="strategy16bLoading" @busy="strategy16bGroupLoading = $event" @load="loadStrategy16bSelection" />
        </div>
        <Strategy1Panel
          :key="strategy16bListVersion"
          v-if="snapshot && strategy16bDynamicRows.length"
          :rows="strategy16bDynamicRows"
          :phase="snapshot.phase"
          :slot-meta="snapshot.slotMeta"
          pool-category="条件选股"
          status-mode="strategy"
        />
      </section>

      <section v-show="activeTab === 'strategy37'">
        <StrategyInfoPanel v-if="strategy37Tab" :tab="strategy37Tab" class="mb-4" />
        <Strategy37Panel
          v-if="snapshot"
          :tab="strategy37Tab"
          :payload="snapshot.strategy37"
          :phase="snapshot.phase"
        />
      </section>

      <section v-show="activeTab === 'strategy38'">
        <StrategyInfoPanel v-if="strategy38Tab" :tab="strategy38Tab" class="mb-4" />
        <Strategy38Panel
          v-if="snapshot"
          :tab="strategy38Tab"
          :payload="snapshot.strategy38"
          :phase="snapshot.phase"
        />
      </section>
    </template>


    <p class="mt-6 text-xs leading-relaxed text-ui-text-3">
      盯盘 Tab 仅展示实盘交易策略（策略1 / 2 / 3 / 17 / 37 / 38）。多维空仓择时已升级为全局风控，请前往顶部导航

      <NuxtLink to="/cash-gate" class="text-accent hover:underline">多维空仓</NuxtLink>
      ；因子持有模板、研究型条目见
      <NuxtLink to="/strategies" class="text-accent hover:underline">策略说明</NuxtLink>
      、
      <NuxtLink to="/factors" class="text-accent hover:underline">因子说明</NuxtLink>
      。
      当前 Tab：{{ activeTab === 'holdings' ? '持仓' : tabLabel(activeTab) }}。
    </p>

    <!-- 开盘交易计划弹窗 -->
    <div
      v-if="showPlanModal"
      class="fixed inset-0 z-50 bg-black/80 backdrop-blur-md flex items-center justify-center p-3 sm:p-6"
      @keydown.esc="showPlanModal = false"
    >
      <div class="bg-ui-surface border border-ui-border rounded-2xl w-full max-w-4xl max-h-[92vh] flex flex-col p-5 sm:p-6 shadow-2xl relative overflow-hidden">
        <div class="overflow-y-auto flex-1 pr-1">
          <TradingPlanManager
            :compact="true"
            @close="showPlanModal = false"
            @update:count="cnt => pendingPlanCount = cnt"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.btn-plan-hero {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  font-size: 13px;
  border-radius: 9px;
  background: linear-gradient(135deg, rgba(245, 158, 11, 0.18), rgba(217, 119, 6, 0.28));
  border: 1.5px solid #f59e0b;
  color: #fbbf24;
  box-shadow: 0 0 12px rgba(245, 158, 11, 0.25);
  transition: all 0.2s ease;
  cursor: pointer;
}

.btn-plan-hero:hover {
  background: linear-gradient(135deg, rgba(245, 158, 11, 0.3), rgba(217, 119, 6, 0.45));
  border-color: #fbbf24;
  box-shadow: 0 0 18px rgba(245, 158, 11, 0.5);
  transform: translateY(-1px);
}

.plan-count-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 9999px;
  background: #ef4444;
  color: #ffffff;
  font-size: 11px;
  font-weight: 800;
  line-height: 1;
  box-shadow: 0 0 8px rgba(239, 68, 68, 0.6);
  animation: pulse-badge 2s infinite;
}

@keyframes pulse-badge {
  0%, 100% {
    transform: scale(1);
  }
  50% {
    transform: scale(1.12);
  }
}
</style>
