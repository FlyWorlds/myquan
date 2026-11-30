<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { baiduStockUrl } from '~/utils/stockLink'

useHead({ title: 'ETF专项中心 · 标的/轮动/阶段性建仓' })

type EtfViewTab = 'universe' | 'rotation' | 'phased_buy'
const currentView = ref<EtfViewTab>('universe')

interface EtfItem {
  code: string
  symbol: string
  name: string
  category: string
  settlement?: 'T+0' | 'T+1'
  index_name?: string
  expense?: string
  last_price?: number
  prev_close?: number
  open?: number
  high?: number
  low?: number
  change_pct?: number
  amount_wan?: number
  turnover_pct?: number
}

interface PhasedPlan {
  plan_id: string
  symbol: string
  code: string
  name: string
  strategy_mode: string
  target_amount: number
  total_tranches: number
  completed_tranches: number
  tranche_amount: number
  base_price: number
  next_trigger_price?: number
  step_pct: number
  status: 'active' | 'paused' | 'completed'
  settlement?: string
  category?: string
  created_at: string
  execution_logs?: any[]
}

interface RotationData {
  leader_style: string
  leader_asset: string
  summary: string
  style_rotation: any[]
  all_weather_rotation: any[]
}

const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const etfList = ref<EtfItem[]>([])
const activeCategory = ref('全部')
const searchQuery = ref('')
const sortField = ref<'change_pct' | 'amount_wan' | 'code'>('change_pct')
const sortOrder = ref<'desc' | 'asc'>('desc')
const autoRefresh = ref(true)
const refreshIntervalSec = ref<number>(10)

// 动量轮动数据
const rotationData = ref<RotationData | null>(null)
const rotationLoading = ref(false)

// 阶段性建仓计划
const phasedPlans = ref<PhasedPlan[]>([])
const plansLoading = ref(false)
const showAddPlanModal = ref(false)
const newPlan = ref({
  code: '510300',
  name: '沪深300ETF',
  strategy_mode: 'grid_step',
  target_amount: 50000,
  total_tranches: 3,
  base_price: 4.00,
  step_pct: 2.5,
})

// 自选收藏 (⭐)
const favoriteCodes = ref<string[]>([])
const STORAGE_FAV_KEY = 'user_fav_etfs'

function loadFavorites() {
  if (!import.meta.client) return
  try {
    const raw = localStorage.getItem(STORAGE_FAV_KEY)
    if (raw) favoriteCodes.value = JSON.parse(raw)
  } catch {
    favoriteCodes.value = []
  }
}

function toggleFavorite(code: string) {
  const set = new Set(favoriteCodes.value)
  if (set.has(code)) {
    set.delete(code)
  } else {
    set.add(code)
  }
  favoriteCodes.value = Array.from(set)
  if (import.meta.client) {
    try {
      localStorage.setItem(STORAGE_FAV_KEY, JSON.stringify(favoriteCodes.value))
    } catch {
      /* ignore */
    }
  }
}

const categories = ['全部', '⭐ 自选标的', '宽基指数', '行业主题', '红利策略', '跨境海外', '大宗固收']

async function fetchEtfs(silent = false) {
  if (!silent) loading.value = true
  else refreshing.value = true
  error.value = ''
  try {
    const data = await $fetch<EtfItem[]>('/api/etf/list', { timeout: 30000, retry: 0 })
    if (Array.isArray(data)) {
      etfList.value = data
    }
  } catch (err: any) {
    if (!silent) error.value = err?.message || '获取 ETF 数据失败，请重试'
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

async function fetchRotation() {
  rotationLoading.value = true
  try {
    const res = await $fetch<RotationData>('/api/etf/momentum', { timeout: 10000 })
    if (res) rotationData.value = res
  } catch {
    /* ignore */
  } finally {
    rotationLoading.value = false
  }
}

async function fetchPlans() {
  plansLoading.value = true
  try {
    const res = await $fetch<PhasedPlan[]>('/api/etf/phased-buy/plans', { timeout: 8000 })
    if (Array.isArray(res)) phasedPlans.value = res
  } catch {
    /* ignore */
  } finally {
    plansLoading.value = false
  }
}

async function togglePlanStatus(planId: string) {
  try {
    await $fetch('/api/etf/phased-buy/plans/toggle', {
      method: 'POST',
      body: { plan_id: planId },
    })
    await fetchPlans()
  } catch (e: any) {
    alert(e?.message || '切换失败')
  }
}

async function deletePlan(planId: string) {
  if (!confirm('确定要删除此阶段性建仓计划吗？')) return
  try {
    await $fetch(`/api/etf/phased-buy/plans/${planId}`, { method: 'DELETE' })
    await fetchPlans()
  } catch (e: any) {
    alert(e?.message || '删除失败')
  }
}

async function submitCreatePlan() {
  try {
    await $fetch('/api/etf/phased-buy/plans', {
      method: 'POST',
      body: newPlan.value,
    })
    showAddPlanModal.value = false
    await fetchPlans()
  } catch (e: any) {
    alert(e?.message || '创建计划失败')
  }
}

let refreshTimer: any = null
function restartRefreshTimer() {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = null
  }
  if (!autoRefresh.value || refreshIntervalSec.value <= 0) return
  refreshTimer = setInterval(() => {
    if (autoRefresh.value) {
      if (currentView.value === 'universe') fetchEtfs(true)
      else if (currentView.value === 'rotation') fetchRotation()
    }
  }, refreshIntervalSec.value * 1000)
}

function setEtfRefreshSec(sec: number) {
  if (sec <= 0) {
    autoRefresh.value = false
  } else {
    autoRefresh.value = true
    refreshIntervalSec.value = sec
  }
  restartRefreshTimer()
}

onMounted(() => {
  loadFavorites()
  fetchEtfs()
  fetchRotation()
  fetchPlans()
  restartRefreshTimer()
})

onBeforeUnmount(() => {
  if (refreshTimer) clearInterval(refreshTimer)
})

const filteredList = computed(() => {
  let list = etfList.value
  if (activeCategory.value === '⭐ 自选标的') {
    const favSet = new Set(favoriteCodes.value)
    list = list.filter((it) => favSet.has(it.code))
  } else if (activeCategory.value !== '全部') {
    list = list.filter((it) => it.category === activeCategory.value)
  }

  const q = searchQuery.value.trim().toLowerCase()
  if (q) {
    list = list.filter(
      (it) =>
        it.code.toLowerCase().includes(q) ||
        it.name.toLowerCase().includes(q) ||
        (it.index_name && it.index_name.toLowerCase().includes(q)),
    )
  }

  // 排序
  return list.slice().sort((a, b) => {
    let va = a[sortField.value] ?? 0
    let vb = b[sortField.value] ?? 0
    if (sortField.value === 'code') {
      return sortOrder.value === 'asc'
        ? String(a.code).localeCompare(String(b.code))
        : String(b.code).localeCompare(String(a.code))
    }
    va = Number(va) || 0
    vb = Number(vb) || 0
    return sortOrder.value === 'desc' ? vb - va : va - vb
  })
})

// 统计
const stats = computed(() => {
  const all = etfList.value
  const up = all.filter((it) => (it.change_pct ?? 0) > 0).length
  const down = all.filter((it) => (it.change_pct ?? 0) < 0).length
  const flat = all.filter((it) => (it.change_pct ?? 0) === 0).length
  const t0Count = all.filter((it) => it.settlement === 'T+0').length
  const avgChg =
    all.length > 0
      ? (all.reduce((acc, cur) => acc + (cur.change_pct ?? 0), 0) / all.length).toFixed(2)
      : '0.00'
  return { total: all.length, up, down, flat, t0Count, avgChg }
})

function toggleSort(field: 'change_pct' | 'amount_wan' | 'code') {
  if (sortField.value === field) {
    sortOrder.value = sortOrder.value === 'desc' ? 'asc' : 'desc'
  } else {
    sortField.value = field
    sortOrder.value = 'desc'
  }
}

function fmtAmount(wan?: number): string {
  if (wan == null || wan === 0) return '—'
  if (wan >= 10000) {
    return (wan / 10000).toFixed(2) + ' 亿'
  }
  return wan.toFixed(0) + ' 万'
}

function categoryBadgeClass(cat: string): string {
  switch (cat) {
    case '宽基指数':
      return 'bg-blue-500/15 text-blue-300 border-blue-500/30'
    case '行业主题':
      return 'bg-purple-500/15 text-purple-300 border-purple-500/30'
    case '红利策略':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/30'
    case '跨境海外':
      return 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30'
    case '大宗固收':
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
    default:
      return 'bg-ui-surface-2 text-ui-text-2 border-ui-hairline'
  }
}
</script>

<template>
  <main class="page-shell py-6 space-y-6">
    <!-- 头部区域 -->
    <header class="flex flex-wrap items-end justify-between gap-4 border-b border-ui-hairline pb-4">
      <div>
        <p class="mb-1 text-xs font-semibold tracking-widest text-accent uppercase">
          ETF QUANTITATIVE CENTER / ETF 专项中心
        </p>
        <h1 class="text-2xl font-bold flex items-center gap-2">
          <span>ETF 专项中心</span>
          <span class="rounded-full border border-ui-hairline px-2.5 py-0.5 text-xs font-normal text-ui-text-2">
            收录 {{ stats.total }} 只
          </span>
          <span class="rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2.5 py-0.5 text-xs font-semibold text-emerald-400">
            T+0 标的 {{ stats.t0Count }} 只
          </span>
        </h1>
        <p class="mt-2 text-sm text-ui-text-2">
          A 股全市场 ETF 实时行情、多周期大小盘与全天候动量轮动、阶段性分批建仓与缠论 2 走势深度分析。
        </p>
      </div>

      <!-- 三重视角切换与刷新工具 -->
      <div class="flex flex-wrap items-center gap-2.5">
        <div class="flex rounded-lg border border-ui-hairline bg-ui-surface p-0.5" role="tablist">
          <button
            type="button"
            class="rounded-md px-3 py-1.5 text-xs font-semibold transition-all"
            :class="currentView === 'universe' ? 'bg-accent text-white shadow-xs' : 'text-ui-text-2 hover:text-ui-text'"
            @click="currentView = 'universe'"
          >
            📋 标的行情池
          </button>
          <button
            type="button"
            class="rounded-md px-3 py-1.5 text-xs font-semibold transition-all"
            :class="currentView === 'rotation' ? 'bg-accent text-white shadow-xs' : 'text-ui-text-2 hover:text-ui-text'"
            @click="currentView = 'rotation'"
          >
            🔄 动量轮动榜
          </button>
          <button
            type="button"
            class="rounded-md px-3 py-1.5 text-xs font-semibold transition-all"
            :class="currentView === 'phased_buy' ? 'bg-accent text-white shadow-xs' : 'text-ui-text-2 hover:text-ui-text'"
            @click="currentView = 'phased_buy'"
          >
            🎯 阶段性建仓 ({{ phasedPlans.length }})
          </button>
        </div>

        <!-- 自动刷新开关与档位 -->
        <div class="flex items-center gap-1 rounded-lg border border-ui-hairline bg-ui-surface-2 px-2 py-1 text-xs">
          <span class="inline-block h-2 w-2 rounded-full" :class="autoRefresh ? 'bg-emerald-400 animate-pulse' : 'bg-ui-text-3'" />
          <span class="text-[11px] text-ui-text-3 mr-0.5">自动刷新:</span>
          <button
            v-for="sec in [5, 10, 30, 0]"
            :key="sec"
            type="button"
            class="rounded px-1.5 py-0.5 text-[11px] font-mono transition-colors"
            :class="
              (sec === 0 ? !autoRefresh : autoRefresh && refreshIntervalSec === sec)
                ? 'bg-accent text-white font-semibold'
                : 'text-ui-text-2 hover:text-ui-text'
            "
            @click="setEtfRefreshSec(sec)"
          >
            {{ sec === 0 ? '关' : `${sec}s` }}
          </button>
        </div>

        <button
          type="button"
          class="btn btn-secondary text-xs"
          :disabled="refreshing || rotationLoading || plansLoading"
          @click="currentView === 'universe' ? fetchEtfs(false) : (currentView === 'rotation' ? fetchRotation() : fetchPlans())"
        >
          <span v-if="refreshing || rotationLoading || plansLoading" class="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent mr-1" />
          <span>刷新数据</span>
        </button>
      </div>
    </header>

    <!-- 视角 1: 标的行情池 (Universe) -->
    <section v-if="currentView === 'universe'" class="space-y-6">
      <!-- 市场概况卡片 -->
      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
        <div class="card p-4 rounded-xl border border-ui-hairline bg-ui-surface">
          <p class="text-xs text-ui-text-3">收录标的 / T+0品种</p>
          <p class="mt-2 text-2xl font-bold font-mono">
            {{ stats.total }}
            <span class="text-xs font-semibold text-emerald-400 ml-1">({{ stats.t0Count }} 只 T+0)</span>
          </p>
        </div>
        <div class="card p-4 rounded-xl border border-ui-hairline bg-ui-surface">
          <p class="text-xs text-ui-text-3">上涨标的</p>
          <p class="mt-2 text-2xl font-bold font-mono text-ui-danger">{{ stats.up }} <span class="text-xs font-normal text-ui-text-3">只</span></p>
        </div>
        <div class="card p-4 rounded-xl border border-ui-hairline bg-ui-surface">
          <p class="text-xs text-ui-text-3">下跌标的</p>
          <p class="mt-2 text-2xl font-bold font-mono text-ui-success">{{ stats.down }} <span class="text-xs font-normal text-ui-text-3">只</span></p>
        </div>
        <div class="card p-4 rounded-xl border border-ui-hairline bg-ui-surface">
          <p class="text-xs text-ui-text-3">自选关注</p>
          <p class="mt-2 text-2xl font-bold font-mono text-amber-400">{{ favoriteCodes.length }} <span class="text-xs font-normal text-ui-text-3">只</span></p>
        </div>
        <div class="card p-4 rounded-xl border border-ui-hairline bg-ui-surface col-span-2 sm:col-span-1">
          <p class="text-xs text-ui-text-3">板块平均涨跌</p>
          <p
            class="mt-2 text-2xl font-bold font-mono"
            :class="Number(stats.avgChg) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
          >
            {{ Number(stats.avgChg) >= 0 ? '+' : '' }}{{ stats.avgChg }}%
          </p>
        </div>
      </div>

      <!-- 分类标签与搜索工具条 -->
      <div class="card p-4 rounded-2xl border border-ui-hairline bg-ui-surface space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <!-- 分类切换 -->
          <div class="flex flex-wrap gap-1.5" role="tablist">
            <button
              v-for="cat in categories"
              :key="cat"
              type="button"
              class="rounded-lg px-3 py-1.5 text-xs font-semibold transition-all flex items-center gap-1"
              :class="
                activeCategory === cat
                  ? (cat.startsWith('⭐') ? 'bg-amber-500 text-black shadow-sm' : 'bg-accent text-white shadow-sm')
                  : 'bg-ui-surface-2 text-ui-text-3 hover:text-ui-text'
              "
              @click="activeCategory = cat"
            >
              <span>{{ cat }}</span>
              <span v-if="cat === '⭐ 自选标的'" class="text-[10px] opacity-80">({{ favoriteCodes.length }})</span>
            </button>
          </div>

          <!-- 搜索框 -->
          <div class="relative w-full sm:w-64">
            <input
              v-model="searchQuery"
              type="text"
              placeholder="搜索代码、名称或指数..."
              class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-1.5 text-xs text-ui-text placeholder:text-ui-text-3 outline-none focus:border-accent"
            />
            <button
              v-if="searchQuery"
              type="button"
              class="absolute right-2.5 top-1.5 text-xs text-ui-text-3 hover:text-ui-text"
              @click="searchQuery = ''"
            >
              ✕
            </button>
          </div>
        </div>
      </div>

      <!-- 加载与错误状态 -->
      <div v-if="loading && !etfList.length" class="card p-12 text-center text-sm text-ui-text-2">
        <span class="inline-block h-6 w-6 animate-spin rounded-full border-2 border-ui-text-3 border-t-accent mb-3" />
        <p>正在获取 ETF 实时行情数据...</p>
      </div>

      <div v-else-if="error" class="card p-6 text-center text-sm text-ui-danger">
        <p>{{ error }}</p>
        <button type="button" class="mt-3 btn btn-ghost text-xs underline" @click="fetchEtfs(false)">重试</button>
      </div>

      <!-- ETF 数据表格 -->
      <div v-else class="card rounded-2xl border border-ui-hairline bg-ui-surface overflow-hidden">
        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs whitespace-nowrap">
            <thead class="border-b border-ui-hairline bg-ui-surface-2/60 text-ui-text-3">
              <tr>
                <th class="py-3.5 pl-3 pr-2 w-8 text-center">⭐</th>
                <th class="py-3.5 px-3 font-semibold cursor-pointer hover:text-ui-text" @click="toggleSort('code')">
                  代码 / 标的 {{ sortField === 'code' ? (sortOrder === 'desc' ? '↓' : '↑') : '' }}
                </th>
                <th class="px-3 py-3.5 font-semibold text-center">制度</th>
                <th class="px-3 py-3.5 font-semibold">分类</th>
                <th class="px-3 py-3.5 font-semibold">跟踪指数</th>
                <th class="px-3 py-3.5 font-semibold text-right">最新价</th>
                <th
                  class="px-3 py-3.5 font-semibold text-right cursor-pointer hover:text-ui-text"
                  @click="toggleSort('change_pct')"
                >
                  涨跌幅 {{ sortField === 'change_pct' ? (sortOrder === 'desc' ? '↓' : '↑') : '' }}
                </th>
                <th class="px-3 py-3.5 font-semibold text-right">今开</th>
                <th class="px-3 py-3.5 font-semibold text-right">最高</th>
                <th class="px-3 py-3.5 font-semibold text-right">最低</th>
                <th class="px-3 py-3.5 font-semibold text-right">昨收</th>
                <th
                  class="px-3 py-3.5 font-semibold text-right cursor-pointer hover:text-ui-text"
                  @click="toggleSort('amount_wan')"
                >
                  成交额 {{ sortField === 'amount_wan' ? (sortOrder === 'desc' ? '↓' : '↑') : '' }}
                </th>
                <th class="py-3.5 pl-3 pr-4 font-semibold text-center">专项操作</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-ui-hairline font-mono">
              <tr
                v-for="row in filteredList"
                :key="row.code"
                class="hover:bg-ui-fill-hover transition-colors"
              >
                <!-- 收藏星标 -->
                <td class="py-3 pl-3 pr-2 text-center font-sans">
                  <button
                    type="button"
                    class="text-sm transition-transform hover:scale-125 focus:outline-none"
                    :class="favoriteCodes.includes(row.code) ? 'text-amber-400' : 'text-ui-text-3 hover:text-amber-300'"
                    :title="favoriteCodes.includes(row.code) ? '取消收藏' : '加入自选收藏'"
                    @click="toggleFavorite(row.code)"
                  >
                    {{ favoriteCodes.includes(row.code) ? '★' : '☆' }}
                  </button>
                </td>

                <!-- 标的代码与名称 -->
                <td class="py-3 px-3 font-sans">
                  <div class="flex items-center gap-2">
                    <span
                      class="rounded px-1.5 py-0.5 text-[10px] font-bold"
                      :class="row.symbol.startsWith('sh') ? 'bg-red-500/15 text-red-400' : 'bg-blue-500/15 text-blue-400'"
                    >
                      {{ row.symbol.startsWith('sh') ? '沪' : '深' }}
                    </span>
                    <div>
                      <div class="font-bold text-sm text-ui-text flex items-center gap-1.5">
                        <span>{{ row.name }}</span>
                      </div>
                      <div class="font-mono text-xs text-ui-text-3">{{ row.code }}</div>
                    </div>
                  </div>
                </td>

                <!-- 结算制度：T+0 或 T+1 -->
                <td class="px-3 py-3 text-center font-sans">
                  <span
                    class="rounded px-1.5 py-0.5 text-[10px] font-bold tracking-tight inline-block"
                    :class="row.settlement === 'T+0' ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/40' : 'bg-ui-surface-2 text-ui-text-3 border border-ui-hairline'"
                    :title="row.settlement === 'T+0' ? '支持日内 T+0 回转交易（当日买入可当日卖出）' : '普通 T+1 交易（当日买入次日可卖）'"
                  >
                    {{ row.settlement || 'T+1' }}
                  </span>
                </td>

                <!-- 分类 -->
                <td class="px-3 py-3 font-sans">
                  <span class="rounded-full border px-2 py-0.5 text-[11px] font-medium" :class="categoryBadgeClass(row.category)">
                    {{ row.category }}
                  </span>
                </td>

                <!-- 跟踪指数 -->
                <td class="px-3 py-3 font-sans text-ui-text-2 text-xs">
                  {{ row.index_name || '—' }}
                </td>

                <!-- 最新价 (ETF 统一保留 3 位小数) -->
                <td
                  class="px-3 py-3 text-right font-bold text-sm tabular-nums"
                  :class="(row.change_pct ?? 0) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
                >
                  ¥{{ row.last_price != null ? row.last_price.toFixed(3) : '—' }}
                </td>

                <!-- 涨跌幅 -->
                <td
                  class="px-3 py-3 text-right font-bold tabular-nums"
                  :class="(row.change_pct ?? 0) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
                >
                  {{ (row.change_pct ?? 0) >= 0 ? '+' : '' }}{{ row.change_pct != null ? row.change_pct.toFixed(2) : '0.00' }}%
                </td>

                <!-- 开高低昨收 -->
                <td class="px-3 py-3 text-right text-ui-text-2 tabular-nums">
                  {{ row.open != null && row.open > 0 ? row.open.toFixed(3) : '—' }}
                </td>
                <td class="px-3 py-3 text-right text-ui-text-2 tabular-nums">
                  {{ row.high != null && row.high > 0 ? row.high.toFixed(3) : '—' }}
                </td>
                <td class="px-3 py-3 text-right text-ui-text-2 tabular-nums">
                  {{ row.low != null && row.low > 0 ? row.low.toFixed(3) : '—' }}
                </td>
                <td class="px-3 py-3 text-right text-ui-text-3 tabular-nums">
                  {{ row.prev_close != null ? row.prev_close.toFixed(3) : '—' }}
                </td>

                <!-- 成交额 -->
                <td class="px-3 py-3 text-right text-ui-text font-medium tabular-nums font-sans">
                  {{ fmtAmount(row.amount_wan) }}
                </td>

                <!-- 专项操作 -->
                <td class="py-3 pl-3 pr-4 text-center font-sans">
                  <div class="flex items-center justify-center gap-2">
                    <NuxtLink
                      :to="{ path: '/', query: { tab: 'strategy2', symbol: row.symbol || row.code } }"
                      class="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/20 transition-all flex items-center gap-1 shadow-xs"
                      title="载入缠论 2 进行走势中枢与买卖点分析"
                    >
                      <span>📊</span>
                      <span>缠论分析</span>
                    </NuxtLink>
                    <a
                      :href="baiduStockUrl(row.code, row.name)"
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

        <div v-if="!filteredList.length" class="p-12 text-center text-sm text-ui-text-3">
          没有找到符合条件的 ETF 标的。
        </div>
      </div>
    </section>

    <!-- 视角 2: 动量轮动榜单 (Momentum Rotation) -->
    <section v-else-if="currentView === 'rotation'" class="space-y-6">
      <!-- 轮动核心结论 Banner -->
      <div class="card p-5 rounded-2xl border border-accent/40 bg-gradient-to-r from-accent/10 via-ui-surface to-ui-surface">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <span class="rounded-full bg-accent/20 px-2.5 py-0.5 text-xs font-bold text-accent">
              动量轮动核心研判
            </span>
            <h2 class="mt-2 text-lg font-bold text-ui-text">
              {{ rotationData?.summary || '正在测算多周期风格与大类资产动量...' }}
            </h2>
          </div>
          <div class="flex items-center gap-4 text-xs font-mono">
            <div class="rounded-xl border border-ui-hairline bg-ui-surface p-2.5 text-center">
              <div class="text-ui-text-3">风格领涨标的</div>
              <div class="text-sm font-bold text-ui-danger mt-0.5">{{ rotationData?.leader_style || '—' }}</div>
            </div>
            <div class="rounded-xl border border-ui-hairline bg-ui-surface p-2.5 text-center">
              <div class="text-ui-text-3">跨资产首选</div>
              <div class="text-sm font-bold text-emerald-400 mt-0.5">{{ rotationData?.leader_asset || '—' }}</div>
            </div>
          </div>
        </div>
      </div>

      <div class="grid gap-6 lg:grid-cols-2">
        <!-- 宽基大小盘风格轮动 -->
        <div class="card p-5 rounded-2xl border border-ui-hairline bg-ui-surface space-y-4">
          <div class="flex items-center justify-between border-b border-ui-hairline pb-3">
            <div>
              <h3 class="font-bold text-base flex items-center gap-1.5">
                <span>🔄 宽基大小盘风格轮动榜</span>
              </h3>
              <p class="text-xs text-ui-text-3 mt-1">
                沪深300 vs 中证500 vs 中证1000 vs 创业板 vs 科创50 vs 红利
              </p>
            </div>
            <span class="text-xs text-ui-text-3">按动量强弱排序</span>
          </div>

          <div class="space-y-2.5">
            <div
              v-for="item in rotationData?.style_rotation || []"
              :key="item.code"
              class="flex items-center justify-between p-3 rounded-xl border border-ui-hairline hover:border-accent/40 transition-colors bg-ui-surface-2/40"
            >
              <div class="flex items-center gap-3">
                <span
                  class="h-6 w-6 rounded-full flex items-center justify-center text-xs font-bold font-mono"
                  :class="item.rank === 1 ? 'bg-amber-500 text-black' : (item.rank === 2 ? 'bg-accent/30 text-accent' : 'bg-ui-surface text-ui-text-3')"
                >
                  {{ item.rank }}
                </span>
                <div>
                  <div class="font-bold text-sm text-ui-text flex items-center gap-1.5">
                    <span>{{ item.name }}</span>
                    <span class="text-xs text-ui-text-3 font-mono">({{ item.code }})</span>
                  </div>
                  <div class="text-xs text-ui-text-3 font-sans">{{ item.style }}</div>
                </div>
              </div>

              <div class="text-right">
                <div class="font-bold text-sm font-mono" :class="item.change_pct >= 0 ? 'text-ui-danger' : 'text-ui-success'">
                  {{ item.change_pct >= 0 ? '+' : '' }}{{ item.change_pct }}%
                </div>
                <div class="flex items-center justify-end gap-1.5 mt-0.5">
                  <span
                    class="rounded px-1.5 py-0.2 text-[10px] font-bold"
                    :class="item.rank === 1 ? 'bg-red-500/15 text-red-400 border border-red-500/30' : (item.rank === 2 ? 'bg-blue-500/15 text-blue-300' : 'bg-ui-surface text-ui-text-3')"
                  >
                    {{ item.signal }}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 跨市场全天候大类资产轮动 -->
        <div class="card p-5 rounded-2xl border border-ui-hairline bg-ui-surface space-y-4">
          <div class="flex items-center justify-between border-b border-ui-hairline pb-3">
            <div>
              <h3 class="font-bold text-base flex items-center gap-1.5">
                <span>🌐 全球全天候资产配置轮动</span>
              </h3>
              <p class="text-xs text-ui-text-3 mt-1">
                A股权益 vs 纳斯达克 (美股) vs 黄金 (大宗) vs 国债 (固收)
              </p>
            </div>
            <span class="text-xs text-ui-text-3">支持 T+0 资产识别</span>
          </div>

          <div class="space-y-2.5">
            <div
              v-for="item in rotationData?.all_weather_rotation || []"
              :key="item.code"
              class="flex items-center justify-between p-3 rounded-xl border border-ui-hairline hover:border-accent/40 transition-colors bg-ui-surface-2/40"
            >
              <div class="flex items-center gap-3">
                <span
                  class="h-6 w-6 rounded-full flex items-center justify-center text-xs font-bold font-mono"
                  :class="item.rank === 1 ? 'bg-emerald-500 text-black' : 'bg-ui-surface text-ui-text-3'"
                >
                  {{ item.rank }}
                </span>
                <div>
                  <div class="font-bold text-sm text-ui-text flex items-center gap-1.5">
                    <span>{{ item.name }}</span>
                    <span
                      class="rounded px-1 py-0.2 text-[9px] font-bold"
                      :class="item.settlement === 'T+0' ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/40' : 'bg-ui-surface text-ui-text-3'"
                    >
                      {{ item.settlement }}
                    </span>
                  </div>
                  <div class="text-xs text-ui-text-3 font-sans">{{ item.asset_class }}</div>
                </div>
              </div>

              <div class="text-right">
                <div class="font-bold text-sm font-mono" :class="item.change_pct >= 0 ? 'text-ui-danger' : 'text-ui-success'">
                  {{ item.change_pct >= 0 ? '+' : '' }}{{ item.change_pct }}%
                </div>
                <div class="flex items-center justify-end gap-1.5 mt-0.5">
                  <span
                    class="rounded px-1.5 py-0.2 text-[10px] font-bold"
                    :class="item.rank === 1 ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30' : 'bg-ui-surface text-ui-text-3'"
                  >
                    {{ item.signal }}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 视角 3: 阶段性建仓计划 (Phased DCA Planner) -->
    <section v-else-if="currentView === 'phased_buy'" class="space-y-6">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-lg font-bold text-ui-text">阶段性分批建仓计划</h2>
          <p class="text-xs text-ui-text-3 mt-1">
            取代一次性自动买入追高，采用网格档位与缠论买点按阶段分批建仓，有效控制回撤风险。
          </p>
        </div>
        <button
          type="button"
          class="btn btn-primary text-xs flex items-center gap-1.5"
          @click="showAddPlanModal = true"
        >
          <span>＋ 新建建仓计划</span>
        </button>
      </div>

      <!-- 计划列表 -->
      <div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <div
          v-for="plan in phasedPlans"
          :key="plan.plan_id"
          class="card p-5 rounded-2xl border border-ui-hairline bg-ui-surface space-y-4 hover:border-accent/40 transition-colors"
        >
          <div class="flex items-start justify-between">
            <div>
              <div class="flex items-center gap-2">
                <span class="font-bold text-base text-ui-text">{{ plan.name }}</span>
                <span class="font-mono text-xs text-ui-text-3">{{ plan.code }}</span>
                <span
                  class="rounded px-1.5 py-0.2 text-[10px] font-bold"
                  :class="plan.status === 'active' ? 'bg-emerald-500/15 text-emerald-400' : 'bg-amber-500/15 text-amber-400'"
                >
                  {{ plan.status === 'active' ? '运行中' : '已暂停' }}
                </span>
              </div>
              <p class="text-xs text-ui-text-3 mt-1">
                模式：{{ plan.strategy_mode === 'grid_step' ? `逢低网格档位 (每跌 ${plan.step_pct}%)` : (plan.strategy_mode === 'chan_pullback' ? '缠论底分型买点' : '均线回踩企稳') }}
              </p>
            </div>
            <div class="flex items-center gap-1">
              <button
                type="button"
                class="btn btn-ghost text-xs p-1"
                :title="plan.status === 'active' ? '暂停计划' : '启动计划'"
                @click="togglePlanStatus(plan.plan_id)"
              >
                {{ plan.status === 'active' ? '⏸️' : '▶️' }}
              </button>
              <button
                type="button"
                class="btn btn-ghost text-xs p-1 text-ui-danger hover:bg-red-500/10"
                title="删除计划"
                @click="deletePlan(plan.plan_id)"
              >
                🗑️
              </button>
            </div>
          </div>

          <!-- 建仓进度条 -->
          <div>
            <div class="flex justify-between text-xs mb-1.5">
              <span class="text-ui-text-3">建仓进度 (批次)</span>
              <span class="font-mono font-bold text-ui-text">
                {{ plan.completed_tranches }} / {{ plan.total_tranches }} 批
                ({{ Math.round((plan.completed_tranches / plan.total_tranches) * 100) }}%)
              </span>
            </div>
            <div class="h-2 w-full overflow-hidden rounded-full bg-ui-surface-2">
              <div
                class="h-full bg-accent transition-all duration-300"
                :style="{ width: `${(plan.completed_tranches / plan.total_tranches) * 100}%` }"
              />
            </div>
          </div>

          <!-- 计划数据统计 -->
          <div class="grid grid-cols-2 gap-2 text-xs font-mono rounded-xl bg-ui-surface-2/60 p-3">
            <div>
              <span class="text-ui-text-3">总目标预算</span>
              <div class="font-bold text-ui-text mt-0.5">¥{{ plan.target_amount.toLocaleString() }}</div>
            </div>
            <div>
              <span class="text-ui-text-3">单批建仓金额</span>
              <div class="font-bold text-accent mt-0.5">¥{{ plan.tranche_amount.toLocaleString() }}</div>
            </div>
            <div class="mt-2">
              <span class="text-ui-text-3">基准参考价</span>
              <div class="font-bold text-ui-text mt-0.5">¥{{ plan.base_price.toFixed(3) }}</div>
            </div>
            <div class="mt-2">
              <span class="text-ui-text-3">下一批触发价</span>
              <div class="font-bold text-emerald-400 mt-0.5">
                {{ plan.next_trigger_price != null ? `¥${plan.next_trigger_price.toFixed(3)}` : '已完成' }}
              </div>
            </div>
          </div>

          <!-- 快捷操作与缠论联动 -->
          <div class="flex items-center justify-between pt-2 border-t border-ui-hairline">
            <span class="text-[11px] text-ui-text-3">建于 {{ plan.created_at.slice(0, 10) }}</span>
            <NuxtLink
              :to="{ path: '/', query: { tab: 'strategy2', symbol: plan.symbol || plan.code } }"
              class="text-xs text-accent hover:underline flex items-center gap-1 font-semibold"
            >
              <span>📊 缠论走势核对</span>
            </NuxtLink>
          </div>
        </div>
      </div>
    </section>

    <!-- 新建建仓计划弹窗 -->
    <div
      v-if="showAddPlanModal"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs"
    >
      <div class="card w-full max-w-md p-6 rounded-2xl border border-ui-hairline bg-ui-surface space-y-4 shadow-xl">
        <div class="flex items-center justify-between border-b border-ui-hairline pb-3">
          <h3 class="text-base font-bold text-ui-text">新建 ETF 阶段性建仓计划</h3>
          <button type="button" class="btn btn-ghost text-xs" @click="showAddPlanModal = false">✕</button>
        </div>

        <form class="space-y-4 text-xs" @submit.prevent="submitCreatePlan">
          <div>
            <label class="block text-ui-text-3 mb-1">标的代码</label>
            <input
              v-model="newPlan.code"
              type="text"
              required
              placeholder="例如 510300"
              class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-ui-text outline-none focus:border-accent"
            />
          </div>

          <div>
            <label class="block text-ui-text-3 mb-1">策略模式</label>
            <select
              v-model="newPlan.strategy_mode"
              class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-ui-text outline-none focus:border-accent"
            >
              <option value="grid_step">逢低网格档位建仓</option>
              <option value="chan_pullback">缠论底分型 / 笔背驰买点</option>
              <option value="ma_pullback">均线回踩企稳建仓</option>
            </select>
          </div>

          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="block text-ui-text-3 mb-1">总预算金额 (元)</label>
              <input
                v-model.number="newPlan.target_amount"
                type="number"
                step="1000"
                required
                class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-ui-text outline-none focus:border-accent"
              />
            </div>
            <div>
              <label class="block text-ui-text-3 mb-1">分批批次 (总档位)</label>
              <input
                v-model.number="newPlan.total_tranches"
                type="number"
                min="2"
                max="10"
                required
                class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-ui-text outline-none focus:border-accent"
              />
            </div>
          </div>

          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="block text-ui-text-3 mb-1">初始参考基准价 (元)</label>
              <input
                v-model.number="newPlan.base_price"
                type="number"
                step="0.001"
                required
                class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-ui-text outline-none focus:border-accent"
              />
            </div>
            <div>
              <label class="block text-ui-text-3 mb-1">每档回调幅度 (%)</label>
              <input
                v-model.number="newPlan.step_pct"
                type="number"
                step="0.5"
                required
                class="w-full rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-ui-text outline-none focus:border-accent"
              />
            </div>
          </div>

          <div class="flex items-center justify-end gap-2 pt-3 border-t border-ui-hairline">
            <button type="button" class="btn btn-secondary text-xs" @click="showAddPlanModal = false">取消</button>
            <button type="submit" class="btn btn-primary text-xs">保存并创建</button>
          </div>
        </form>
      </div>
    </div>
  </main>
</template>
