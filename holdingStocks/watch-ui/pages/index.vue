<script setup lang="ts">
import type { HoldingRow } from '~/types/snapshot'

const route = useRoute()
const store = useWatchStore()
const { error: databaseError } = useDatabaseHoldings()
const { snapshot, strategies, wsStatus, wsDisconnected, privacyHidden } = storeToRefs(store)

function requestedTabFromQuery(): string | null {
  const qTab = typeof route.query.tab === 'string' ? route.query.tab.trim() : ''
  if (qTab) return qTab
  if (typeof route.query.symbol === 'string' && route.query.symbol.trim()) {
    return 'strategy2'
  }
  return null
}

const activeTab = ref('holdings')

if (import.meta.client) {
  activeTab.value = requestedTabFromQuery() || localStorage.getItem('holdings_active_tab') || 'holdings'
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

const REMOVED_STRATEGIES = new Set(['strategy1', 'strategy3', 'strategy37', 'strategy38', 'strategy17'])

/** 过滤已下线策略（援军战法/鲍鱼捞饭/跌停板/地量），只保留ETF专项策略 */
const strategyTabs = computed(() => {
  const tabs = strategies.value.length ? strategies.value : snapshot.value?.strategies || []
  return tabs.filter((tab) => !REMOVED_STRATEGIES.has(tab.id))
})

const validTabIds = computed(() => new Set(['holdings', 'strategy2', 'chan_analysis', 'national_team', 'chan_stock', ...strategyTabs.value.map((t) => t.id)]))

watch(
  strategyTabs,
  () => {
    if (!validTabIds.value.has(activeTab.value)) activeTab.value = 'holdings'
  },
  { immediate: true },
)

watch(
  () => [route.query.tab, route.query.symbol],
  () => {
    const target = requestedTabFromQuery()
    if (target && validTabIds.value.has(target)) {
      activeTab.value = target
    }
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
  if (v === 'strategy2' || v === 'chan_analysis' || v === 'national_team' || v === 'chan_stock') {
    nextTick(() => {
      window.dispatchEvent(new Event('resize'))
    })
  }
})

function tabLabel(id: string) {
  if (id === 'strategy2' || id === 'chan_analysis') return '缠论2分析 (ETF)'
  if (id === 'national_team') return '国家队ETF持仓'
  if (id === 'chan_stock') return '缠论个股'
  return strategyTabs.value.find((t) => t.id === id)?.label || id
}

const strategy2Tab = computed(() => strategyTabs.value.find((t) => t.id === 'strategy2'))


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

function byBuyTime(a: HoldingRow, b: HoldingRow): number {
  const key = (row: HoldingRow) => String(row.买入时间 || row.buy_time || row.策略入场时间 || '').trim().replace('T', ' ') || '9999-99-99 99:99:99'
  return key(a).localeCompare(key(b)) || String(a.代码 || '').localeCompare(String(b.代码 || ''))
}

const slotHoldings = computed(() => rawSlotHoldings.value.slice().sort(byBuyTime))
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
          <span class="sensitive">{{ snapshot?.strategy?.name || 'ETF专项量化 · 阶段性策略' }}</span>
          · {{ snapshot?.strategy?.factorsLabel || 'ETF核心标的池 + 缠论2走势 + 阶段性建仓' }}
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
        <button type="button" class="btn btn-ghost" @click="store.togglePrivacy()">
          {{ privacyHidden ? '显示持仓' : '隐藏持仓' }}
        </button>
      </div>
    </header>

    <div class="mb-4 flex flex-wrap items-center justify-between gap-2">
      <nav class="flex flex-wrap gap-2" role="tablist" aria-label="盯盘视图">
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
        <button
          type="button"
          role="tab"
          class="tab-pill flex items-center gap-1.5"
          :class="activeTab === 'strategy2' || activeTab === 'chan_analysis' ? 'tab-pill-active' : 'tab-pill-idle'"
          :aria-selected="activeTab === 'strategy2' || activeTab === 'chan_analysis'"
          @click="activeTab = 'strategy2'"
        >
          <span class="inline-block h-2 w-2 rounded-full bg-emerald-400"></span>
          缠论2分析 (ETF)
        </button>
        <button
          type="button"
          role="tab"
          class="tab-pill flex items-center gap-1.5"
          :class="activeTab === 'national_team' ? 'tab-pill-active' : 'tab-pill-idle'"
          :aria-selected="activeTab === 'national_team'"
          @click="activeTab = 'national_team'"
        >
          <span class="inline-block h-2 w-2 rounded-full bg-amber-400"></span>
          国家队ETF持仓
        </button>
        <button
          type="button"
          role="tab"
          class="tab-pill flex items-center gap-1.5"
          :class="activeTab === 'chan_stock' ? 'tab-pill-active' : 'tab-pill-idle'"
          :aria-selected="activeTab === 'chan_stock'"
          @click="activeTab = 'chan_stock'"
        >
          <span class="inline-block h-2 w-2 rounded-full bg-cyan-400"></span>
          缠论个股
        </button>
        <template v-for="tab in strategyTabs" :key="tab.id">
          <button
            v-if="tab.id !== 'strategy2'"
            type="button"
            role="tab"
            class="tab-pill"
            :class="activeTab === tab.id ? 'tab-pill-active' : 'tab-pill-idle'"
            :aria-selected="activeTab === tab.id"
            @click="activeTab = tab.id"
          >
            {{ tab.label }}
          </button>
        </template>
      </nav>

      <!-- 仅保留单个建议仓位入口，点击进入多维空仓板块 -->
      <CashGateAlertBanner :account="snapshot?.account" compact />
    </div>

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
        <p v-if="snapshot && !slotHoldings.length && !closedHoldings.length" class="text-sm text-ui-text-2">暂无实仓持仓；可在「缠论2分析 (ETF)」与「自选池」跟踪关注标的。</p>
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
              <p class="text-xs text-ui-text-3">按买入时间先后排序</p>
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
        </template>
      </section>

      <!-- 缠论2分析 (ETF 专项) -->
      <section v-show="activeTab === 'strategy2' || activeTab === 'chan_analysis'">
        <ChanAnalysisWorkbench />
      </section>

      <!-- 国家队宽基 ETF 持仓 -->
      <section v-show="activeTab === 'national_team'">
        <NationalTeamEtfPanel />
      </section>

      <!-- 缠论个股（自选 + 多因子缠论筛选） -->
      <section v-show="activeTab === 'chan_stock'">
        <ChanStockWorkbench />
      </section>
    </template>

    <p class="mt-6 text-xs leading-relaxed text-ui-text-3">
      盯盘 Tab 已切换为 ETF 专项：实盘持仓监控与缠论2 (ETF) 分析。多维空仓择时见顶部导航
      <NuxtLink to="/cash-gate" class="text-accent hover:underline">多维空仓</NuxtLink>
      ；ETF 全景列表见
      <NuxtLink to="/etf" class="text-accent hover:underline">ETF列表</NuxtLink>
      。
      当前 Tab：{{ activeTab === 'holdings' ? '持仓' : tabLabel(activeTab) }}。
    </p>
  </div>
</template>
