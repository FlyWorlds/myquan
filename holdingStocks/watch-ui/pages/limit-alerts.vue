<script setup lang="ts">
import * as echarts from 'echarts'
import { baiduStockUrl } from '~/utils/stockLink'
import { fmtNum } from '~/utils/format'
import type { RadarStock, SentimentHistoryItem, DownStock, DownAnalysis } from '~/types/marketRadar'
import LimitDownWorkbench from '~/components/LimitDownWorkbench.vue'

useHead({ title: '短线情绪 · 持仓盯盘' })

const { data, loading, error, refresh } = useMarketRadar()
const query = ref('')
const pool = ref<'sealed' | 'broken' | 'down'>('sealed')
const board = ref('全部')
const theme = ref('')
const sort = ref('height')
const downFilter = ref<'all' | 'sealed' | 'touched' | 'open_down'>('all')
const limitDownWorkbenchRef = ref<any>(null)

// 情绪时序下方的子模块切换 Tab（由折叠板改为 Tab 选项卡，更加紧凑直观）
const activeSubTab = ref<'s37_backtest' | 'promotion_loss' | 'ladder' | 'resonance' | 'dragon'>('s37_backtest')

// 时间提取与升序比较：09:25 最早开盘或集合竞价封板/跌停排在最前，正序向后排，无时间的排最后
function extractTime(t?: string | null): string {
  if (!t || t === '—' || t === '-') return ''
  const m = t.match(/(\d{2}:\d{2}(?::\d{2})?)/)
  return m ? m[1] : t.trim()
}

function compareTimeAsc(timeA?: string | null, timeB?: string | null): number {
  const tA = extractTime(timeA)
  const tB = extractTime(timeB)
  if (tA && tB) return tA.localeCompare(tB)
  if (tA && !tB) return -1
  if (!tA && tB) return 1
  return 0
}

const summary = computed(() => data.value?.summary)
const sentiment = computed(() => data.value?.sentiment)
const historyData = computed(() => data.value?.history || [])
const downAnalysis = computed(() => data.value?.down_analysis)
const downStocks = computed<DownStock[]>(() => data.value?.down_stocks || [])

const filteredDownStocks = computed(() => {
  return downStocks.value
    .filter((s) => {
      const matchFilter =
        downFilter.value === 'all' ||
        (downFilter.value === 'sealed' && s.is_sealed) ||
        (downFilter.value === 'touched' && s.is_touched) ||
        (downFilter.value === 'open_down' && s.is_open_down)

      const matchTheme = !theme.value || s.themes?.includes(theme.value) || s.industry === theme.value

      const keyword = query.value.trim().toLowerCase()
      const matchQuery =
        !keyword ||
        `${s.code} ${s.name} ${s.industry || ''} ${s.reason || ''} ${s.status_label || ''}`
          .toLowerCase()
          .includes(keyword)

      return matchFilter && matchTheme && matchQuery
    })
    .slice()
    .sort((a, b) => {
      if (sort.value === 'change') return (a.pct ?? 0) - (b.pct ?? 0)
      if (sort.value === 'time') return compareTimeAsc(a.first_seal || a.quote_at, b.first_seal || b.quote_at)
      return (b.seal_fund_yi ?? 0) - (a.seal_fund_yi ?? 0)
    })
})

function openStockBacktest(code: string) {
  activeSubTab.value = 's37_backtest'
  nextTick(() => {
    limitDownWorkbenchRef.value?.inspectStock(code)
    const el = document.getElementById('s37-workbench-section')
    if (el) {
      el.scrollIntoView({ behavior: 'smooth' })
    }
  })
}

// 连板梯队
const ladder = computed(() => {
  if (sentiment.value?.ladder?.length) {
    return sentiment.value.ladder
  }
  const groups = new Map<number, RadarStock[]>()
  for (const s of data.value?.stocks || []) {
    const h = s.limit_days ?? 1
    if (!groups.has(h)) groups.set(h, [])
    groups.get(h)!.push(s)
  }
  return [...groups.entries()]
    .sort((a, b) => b[0] - a[0])
    .map(([h, stks]) => ({
      height: h,
      label: h === 1 ? '首板' : `${h}连板`,
      count: stks.length,
      stocks: stks,
    }))
})

// 梯队与题材共振
const themeResonance = computed(() => {
  return sentiment.value?.theme_resonance || []
})

// 强势股与空间龙【X天X板】
const strongDragons = computed(() => {
  if (sentiment.value?.strong_dragons?.length) {
    return sentiment.value.strong_dragons
  }
  return (data.value?.stocks || []).filter((s) => (s.limit_days ?? 0) >= 2)
})

// 情绪周期、晋级天梯与日内大面
const emotionCycle = computed(() => sentiment.value?.emotion_cycle)
const promotionLadder = computed(() => sentiment.value?.promotion_ladder || [])
const badDrawdownStats = computed(() => sentiment.value?.bad_drawdown_stats)
const showBadApples = ref(false)

// 数据源表格
const sourceRows = computed(() => (pool.value === 'sealed' ? data.value?.stocks || [] : data.value?.broken || []))
const rows = computed(() => {
  return sourceRows.value
    .filter((s) => {
      const height = s.limit_days ?? 1
      const matchBoard =
        board.value === '全部' ||
        (board.value === '首板' && height === 1) ||
        (board.value === '连板' && height >= 2) ||
        (board.value.endsWith('板') && Number.parseInt(board.value) === height)

      const matchTheme = !theme.value || s.themes?.includes(theme.value)
      const keyword = query.value.trim().toLowerCase()
      const matchQuery =
        !keyword ||
        `${s.code} ${s.name} ${s.industry || ''} ${s.reason || ''} ${s.reason_detail || ''} ${s.zt_stat || ''}`
          .toLowerCase()
          .includes(keyword)

      return matchBoard && matchTheme && matchQuery
    })
    .slice()
    .sort((a, b) => {
      if (sort.value === 'change') return (b.pct ?? -Infinity) - (a.pct ?? -Infinity)
      if (sort.value === 'time') return compareTimeAsc(a.first_seal || a.quote_at, b.first_seal || b.quote_at)
      return (b.limit_days ?? 0) - (a.limit_days ?? 0) || (b.pct ?? 0) - (a.pct ?? 0)
    })
})

const leadingThemes = computed(() => (data.value?.themes || []).slice(0, 10))
const hasMicrostructure = computed(() => rows.value.some((s) => s.seal_fund_yi != null || s.first_seal != null || s.break_times != null))

function switchPool(value: 'sealed' | 'broken' | 'down') {
  pool.value = value
  board.value = '全部'
  theme.value = ''
  downFilter.value = 'all'
}

function selectTheme(tName: string) {
  theme.value = theme.value === tName ? '' : tName
  pool.value = 'sealed'
}

// 情绪走势图 ECharts 渲染
const chartEl = ref<HTMLElement | null>(null)
let myChart: echarts.ECharts | null = null

function initOrUpdateChart() {
  if (!chartEl.value) return
  if (!myChart) {
    myChart = echarts.init(chartEl.value)
  }
  const hist = historyData.value
  if (!hist || !hist.length) return

  const dates = hist.map((h: SentimentHistoryItem) => h.date.slice(5))
  const sealedList = hist.map((h: SentimentHistoryItem) => h.sealed)
  const downList = hist.map((h: SentimentHistoryItem) => h.down)
  const ratioList = hist.map((h: SentimentHistoryItem) => h.ratio)
  const heightList = hist.map((h: SentimentHistoryItem) => h.max_height)

  myChart.setOption(
    {
      backgroundColor: 'transparent',
      animation: false,
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        formatter: (params: any) => {
          let s = `<div class="font-bold border-b border-gray-600/50 pb-1 mb-1">${params[0]?.name || ''} 短线情绪快照</div>`
          for (const item of params) {
            const val = item.value != null ? item.value : '—'
            s += `<div class="flex items-center justify-between gap-4 py-0.5 text-xs">
              <span class="inline-flex items-center gap-1.5">${item.marker} ${item.seriesName}</span>
              <span class="font-mono font-bold">${val}</span>
            </div>`
          }
          return s
        },
      },
      legend: {
        data: ['涨停家数', '跌停家数', '涨跌停比', '最高连板'],
        textStyle: { color: '#9ca3af', fontSize: 11 },
        top: 4,
        right: 12,
      },
      grid: { left: 16, right: 36, bottom: 20, top: 40, containLabel: true },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: '#4b5563' } },
        axisLabel: { color: '#9ca3af', fontSize: 10 },
      },
      yAxis: [
        {
          type: 'value',
          name: '涨/跌停家数',
          axisLabel: { color: '#9ca3af', fontSize: 10 },
          splitLine: { lineStyle: { color: 'rgba(75, 85, 99, 0.2)', type: 'dashed' } },
        },
        {
          type: 'value',
          name: '涨跌停比 / 板数',
          position: 'right',
          axisLabel: { color: '#eab308', fontSize: 10 },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '涨停家数',
          type: 'bar',
          data: sealedList,
          barMaxWidth: 16,
          itemStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: '#f87171' },
              { offset: 1, color: '#dc2626' },
            ]),
            borderRadius: [3, 3, 0, 0],
          },
        },
        {
          name: '跌停家数',
          type: 'bar',
          data: downList,
          barMaxWidth: 16,
          itemStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: '#34d399' },
              { offset: 1, color: '#059669' },
            ]),
            borderRadius: [3, 3, 0, 0],
          },
        },
        {
          name: '涨跌停比',
          type: 'line',
          yAxisIndex: 1,
          data: ratioList,
          smooth: true,
          lineStyle: { width: 2.2, color: '#eab308' },
          itemStyle: { color: '#eab308' },
          markLine: {
            symbol: ['none', 'none'],
            data: [
              {
                yAxis: 1.0,
                lineStyle: { color: '#ef4444', width: 1.5, type: 'dashed' },
                label: {
                  position: 'insideEndTop',
                  formatter: '1:1 倒挂红线(跌停>涨停)',
                  color: '#f87171',
                  fontSize: 10,
                  backgroundColor: 'rgba(15, 23, 42, 0.85)',
                  padding: [2, 4],
                  borderRadius: 3,
                },
              },
            ],
          },
        },
        {
          name: '最高连板',
          type: 'line',
          yAxisIndex: 1,
          data: heightList,
          smooth: true,
          lineStyle: { width: 1.8, color: '#a855f7', type: 'dotted' },
          itemStyle: { color: '#a855f7' },
        },
      ],
    },
    true,
  )
}

watch(
  () => [historyData.value, data.value?.trade_date],
  () => {
    nextTick(initOrUpdateChart)
  },
  { deep: true },
)

function onResize() {
  myChart?.resize()
}

onMounted(() => {
  nextTick(initOrUpdateChart)
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  myChart?.dispose()
  myChart = null
})
</script>

<template>
  <main class="page-shell py-6 space-y-6">
    <!-- 头部说明与操作区 -->
    <header class="flex flex-wrap items-end justify-between gap-4 border-b border-ui-hairline pb-4">
      <div>
        <div class="flex flex-wrap items-center gap-2">
          <p class="text-xs font-semibold tracking-widest text-accent">SHORT-TERM SENTIMENT & DRAGON RADAR</p>
          <span
            v-if="data?.trade_date"
            class="rounded-full bg-ui-surface-2 px-2.5 py-0.5 font-mono text-[11px] text-ui-text-2 border border-ui-hairline font-semibold"
          >
            交易日 {{ data.trade_date }}
          </span>
          <span
            v-if="data?.session_context"
            class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium border"
            :class="{
              'bg-emerald-500/15 border-emerald-500/30 text-emerald-300': data.session_context.phase === 'intraday_live',
              'bg-amber-500/15 border-amber-500/30 text-amber-300': data.session_context.phase === 'pre_market_replay' || data.session_context.phase === 'auction_transition',
              'bg-slate-500/15 border-slate-500/30 text-slate-300': data.session_context.phase === 'post_market_closed',
              'bg-purple-500/15 border-purple-500/30 text-purple-300': data.session_context.phase === 'holiday_closed',
            }"
          >
            <span
              v-if="data.session_context.phase === 'intraday_live'"
              class="inline-block h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse"
            />
            {{ data.session_context.phase_label }}
          </span>
          <span v-if="data?.fetched_at" class="text-[11px] text-ui-text-3 font-mono">
            更新于 {{ data.fetched_at.slice(11) }}
          </span>
        </div>
        <h1 class="mt-1.5 text-2xl font-bold flex items-center gap-2">
          <span>短线情绪看板</span>
        </h1>
        <p class="mt-1 text-sm text-ui-text-2">
          全景监测连板梯队高度、题材共振主线与情绪周期。严格执行跌停倒挂风控熔断，指引短线开仓纪律。
        </p>
      </div>

      <div class="flex items-center gap-2.5">
        <NuxtLink to="/theme-heat" class="btn text-xs text-ui-text-2 hover:text-accent">
          题材热度 ↗
        </NuxtLink>
        <button
          class="btn inline-flex items-center gap-1.5 text-xs font-semibold text-accent"
          :disabled="loading || data?.refreshing"
          @click="refresh(true)"
        >
          <svg
            v-if="loading || data?.refreshing"
            class="h-3.5 w-3.5 animate-spin text-accent"
            viewBox="0 0 24 24"
            fill="none"
          >
            <circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="3" opacity=".25" />
            <path d="M12 3a9 9 0 0 1 9 9" stroke="currentColor" stroke-width="3" stroke-linecap="round" />
          </svg>
          <svg
            v-else
            class="h-3.5 w-3.5"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
          >
            <path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67" />
          </svg>
          <span>{{ loading || data?.refreshing ? '更新中…' : '刷新情绪数据' }}</span>
        </button>
      </div>
    </header>

    <!-- 时间节点把控提示条 -->
    <div
      v-if="data?.session_context?.tip"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-ui-surface-2/70 border border-ui-hairline px-3.5 py-2 text-xs text-ui-text-2"
    >
      <div class="flex items-center gap-2">
        <span class="font-semibold text-accent">时间节点机制：</span>
        <span>{{ data.session_context.tip }}</span>
      </div>
      <span class="text-[11px] text-ui-text-3 font-mono">
        规则：9:25后实时分笔更新 | 0:00~9:20盘前锁定上一日 | 节假日自动定位上一日
      </span>
    </div>

    <MarketRadarStatus :data="data" :error="error" />

    <!-- 1. 核心风控一票否决警报卡（用户核心诉求：跌停数 > 涨停数，次日禁止开仓） -->
    <div
      class="rounded-xl border p-4 shadow-sm transition-all"
      :class="
        sentiment?.is_down_gt_up
          ? 'border-red-500/50 bg-red-950/25 text-red-100'
          : (sentiment?.risk_level === 'warning'
              ? 'border-amber-500/40 bg-amber-950/20 text-amber-100'
              : 'border-emerald-500/40 bg-emerald-950/20 text-emerald-100')
      "
    >
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-start gap-3">
          <div class="mt-0.5 rounded-lg p-2" :class="sentiment?.is_down_gt_up ? 'bg-red-500/20 text-red-400' : 'bg-emerald-500/20 text-emerald-400'">
            <svg class="h-6 w-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path v-if="sentiment?.is_down_gt_up" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
              <path v-else d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
          <div>
            <div class="flex items-center gap-2">
              <span
                class="rounded px-2 py-0.5 text-xs font-bold"
                :class="sentiment?.is_down_gt_up ? 'bg-red-500 text-white animate-pulse' : 'bg-emerald-500/30 text-emerald-300'"
              >
                {{ sentiment?.is_down_gt_up ? '核心风控触发 · 一票否决' : '风控放行' }}
              </span>
              <h2 class="text-base font-bold sm:text-lg">
                {{ sentiment?.risk_verdict || (summary?.down && summary?.sealed && summary.down > summary.sealed ? `⚠️ 跌停数(${summary.down}) > 涨停数(${summary.sealed}) · 次日禁止开仓！` : '✓ 短线情绪平稳') }}
              </h2>
            </div>
            <p class="mt-1 text-xs opacity-90 leading-relaxed">
              {{
                sentiment?.is_down_gt_up
                  ? `【硬风控规则】：跌停家数 (${summary?.down ?? 0}家) 已经超越涨停家数 (${summary?.sealed ?? 0}家)，涨跌停比严重倒挂 (${sentiment?.ratio ?? 0}:1)。微观流动性发生挤兑踩踏，短线接力容错极低，次日全天严禁打板或新开仓，全面空仓防守！`
                  : `【赚钱效应健康】：涨停家数 (${summary?.sealed ?? 0}家) 保持对跌停家数 (${summary?.down ?? 0}家) 的压制，涨跌停比维持在 ${sentiment?.ratio ?? '—'}:1，允许围绕主线梯队龙头执行正常操作。`
              }}
            </p>
          </div>
        </div>
        <div class="text-right">
          <div class="text-[11px] text-ui-text-3">当前涨跌停比</div>
          <div
            class="text-2xl font-bold font-mono"
            :class="sentiment?.is_down_gt_up ? 'text-red-400' : 'text-emerald-400'"
          >
            {{ sentiment?.ratio_label || `${summary?.sealed ?? 0}:${summary?.down ?? 0}` }}
          </div>
        </div>
      </div>
    </div>

    <!-- 2. 核心情绪微缩指标栏 (Compact Metric Bar - 针对用户反馈原图3占用空间太多进行的极度紧凑重构) -->
    <div class="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
      <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/50 px-3 py-2 flex items-center justify-between shadow-sm">
        <div>
          <div class="text-[11px] text-ui-text-3 font-medium">涨跌停比</div>
          <div class="text-[10px] text-ui-text-3/80 font-mono">{{ sentiment?.ratio_label || '—' }}</div>
        </div>
        <div
          class="text-lg font-black font-mono tracking-tight"
          :class="(sentiment?.ratio ?? 1) >= 1 ? 'text-up' : 'text-emerald-400'"
        >
          {{ sentiment?.ratio ?? '—' }}
        </div>
      </div>

      <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/50 px-3 py-2 flex items-center justify-between shadow-sm">
        <div>
          <div class="text-[11px] text-ui-text-3 font-medium">封板家数</div>
          <div class="text-[10px] text-ui-text-3/80">赚钱效应</div>
        </div>
        <div class="text-lg font-black font-mono tracking-tight text-up">
          {{ summary?.sealed ?? '—' }}<span class="text-xs font-normal ml-0.5">只</span>
        </div>
      </div>

      <!-- 跌停家数紧凑卡：一律醒目的绿色 -->
      <div
        class="rounded-lg border px-3 py-2 flex items-center justify-between transition-all shadow-sm"
        :class="sentiment?.is_down_gt_up ? 'border-emerald-500/70 bg-emerald-950/30 shadow-[0_0_16px_rgba(16,185,129,0.3)] ring-1 ring-emerald-500/50' : 'border-emerald-500/30 bg-emerald-950/15'"
      >
        <div>
          <div class="text-[11px] font-bold text-emerald-400">跌停家数</div>
          <div class="mt-0.5">
            <span
              v-if="sentiment?.is_down_gt_up"
              class="inline-block rounded px-1.5 py-0.2 text-[10px] font-black bg-emerald-500/25 text-emerald-300 border border-emerald-400/60 shadow-[0_0_6px_rgba(52,211,153,0.4)]"
            >
              倒挂熔断
            </span>
            <span v-else class="text-[10px] text-emerald-400/80">
              风险可控
            </span>
          </div>
        </div>
        <div class="text-xl font-black font-mono tracking-tight text-emerald-300 drop-shadow-[0_0_10px_rgba(52,211,153,0.5)]">
          {{ summary?.down ?? '—' }}<span class="text-xs font-normal ml-0.5 text-emerald-400">只</span>
        </div>
      </div>

      <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/50 px-3 py-2 flex items-center justify-between shadow-sm">
        <div>
          <div class="text-[11px] text-ui-text-3 font-medium">炸板率</div>
          <div class="text-[10px] text-ui-text-3/80">炸板 {{ summary?.broken ?? '—' }}只</div>
        </div>
        <div class="text-lg font-black font-mono tracking-tight" :class="(summary?.break_rate ?? 0) > 30 ? 'text-amber-400' : 'text-ui-text'">
          {{ summary?.break_rate == null ? '—' : summary.break_rate + '%' }}
        </div>
      </div>

      <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/50 px-3 py-2 flex items-center justify-between shadow-sm">
        <div>
          <div class="text-[11px] text-ui-text-3 font-medium">最高连板</div>
          <div class="text-[10px] text-ui-text-3/80">空间压制</div>
        </div>
        <div class="text-lg font-black font-mono tracking-tight text-purple-400">
          {{ summary?.max_height == null ? '—' : summary.max_height + '板' }}
        </div>
      </div>

      <div class="rounded-lg border border-ui-hairline bg-ui-surface-2/50 px-3 py-2 flex items-center justify-between shadow-sm">
        <div>
          <div class="text-[11px] text-ui-text-3 font-medium">连板总数</div>
          <div class="text-[10px] text-ui-text-3/80">纵深梯队</div>
        </div>
        <div class="text-lg font-black font-mono tracking-tight text-accent">
          {{ strongDragons.length }}<span class="text-xs font-normal ml-0.5">只</span>
        </div>
      </div>
    </div>

    <!-- 3. 短线情绪周期定位仪与实战操盘指南 (不用折叠，直接展示) -->
    <section v-if="emotionCycle" class="card rounded-2xl p-4 sm:p-5 relative overflow-hidden border transition-all"
      :class="{
        'border-emerald-500/50 bg-emerald-950/20 shadow-[0_0_20px_rgba(16,185,129,0.12)]': emotionCycle.key === 'freeze',
        'border-amber-500/50 bg-amber-950/20 shadow-[0_0_20px_rgba(245,158,11,0.12)]': emotionCycle.key === 'chaos',
        'border-rose-500/50 bg-rose-950/20 shadow-[0_0_20px_rgba(244,63,94,0.12)]': emotionCycle.key === 'rise',
        'border-purple-500/50 bg-purple-950/20 shadow-[0_0_20px_rgba(168,85,247,0.12)]': emotionCycle.key === 'climax',
      }"
    >
      <div class="flex flex-wrap items-center justify-between gap-4 border-b border-ui-hairline pb-4">
        <div class="flex items-center gap-3">
          <span class="text-3xl select-none">{{ emotionCycle.icon }}</span>
          <div>
            <div class="flex items-center gap-2">
              <span
                class="text-xs font-bold px-2 py-0.5 rounded uppercase tracking-wider"
                :class="{
                  'bg-emerald-500/25 text-emerald-300 border border-emerald-500/40': emotionCycle.key === 'freeze',
                  'bg-amber-500/25 text-amber-300 border border-amber-500/40': emotionCycle.key === 'chaos',
                  'bg-rose-500/25 text-rose-300 border border-rose-500/40': emotionCycle.key === 'rise',
                  'bg-purple-500/25 text-purple-300 border border-purple-500/40': emotionCycle.key === 'climax',
                }"
              >
                情绪周期定位
              </span>
              <h2 class="text-base font-black sm:text-lg text-ui-text">
                {{ emotionCycle.name }}
              </h2>
            </div>
            <p class="mt-0.5 text-xs text-ui-text-3 font-mono">
              量化情绪温度：<span class="font-bold text-accent text-sm">{{ emotionCycle.temperature }}℃</span>
              <span class="text-[11px] text-ui-text-3/80 ml-2">（0℃极寒冰点 · 35℃混沌分歧 · 65℃主升共振 · 100℃亢奋高潮）</span>
            </p>
          </div>
        </div>

        <!-- 操盘建议胶囊 -->
        <div class="flex flex-wrap items-center gap-3">
          <div class="rounded-xl border border-ui-hairline bg-ui-surface-2/70 px-3.5 py-2 text-right">
            <div class="text-[10px] text-ui-text-3 uppercase tracking-wider">建议总仓位上限</div>
            <div
              class="text-sm font-black font-mono"
              :class="emotionCycle.key === 'freeze' ? 'text-emerald-400' : 'text-accent'"
            >
              {{ emotionCycle.suggested_position }}
            </div>
          </div>
          <div class="rounded-xl border border-accent/40 bg-accent/15 px-4 py-2">
            <div class="text-[10px] text-accent font-medium">实战战术指令</div>
            <div class="text-sm font-black text-accent">
              {{ emotionCycle.action_guide }}
            </div>
          </div>
        </div>
      </div>

      <!-- 情绪温度进度条与详细操盘指引 -->
      <div class="mt-4 space-y-3">
        <div>
          <div class="flex items-center justify-between text-[11px] text-ui-text-3 font-mono mb-1.5">
            <span class="text-emerald-400 font-medium">❄️ 极寒冰点 (0℃)</span>
            <span class="text-amber-400 font-medium">🌫️ 混沌分歧 (35℃)</span>
            <span class="text-rose-400 font-medium">🚀 主升共振 (65℃)</span>
            <span class="text-purple-400 font-medium">🌋 极度亢奋 (100℃)</span>
          </div>
          <div class="relative h-2.5 w-full rounded-full bg-ui-surface-2 overflow-hidden border border-ui-hairline">
            <div
              class="h-full rounded-full transition-all duration-700"
              :style="{ width: `${emotionCycle.temperature}%` }"
              :class="{
                'bg-gradient-to-r from-emerald-500 to-teal-400': emotionCycle.key === 'freeze',
                'bg-gradient-to-r from-teal-400 to-amber-400': emotionCycle.key === 'chaos',
                'bg-gradient-to-r from-amber-400 to-rose-500': emotionCycle.key === 'rise',
                'bg-gradient-to-r from-rose-500 to-purple-500': emotionCycle.key === 'climax',
              }"
            />
          </div>
        </div>

        <div class="rounded-xl bg-ui-surface-2/60 border border-ui-hairline p-3 text-xs leading-relaxed text-ui-text-2">
          <span class="font-bold text-accent">【操盘纪律指南】：</span>
          {{ emotionCycle.detail_guide }}
        </div>
      </div>
    </section>

    <!-- 4. 情绪时序走势图 (涨停/跌停双轴走势，紧接在情绪周期定位正下方，默认展示) -->
    <section class="card rounded-2xl p-4 sm:p-5">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-ui-hairline pb-3">
        <div class="flex items-center gap-2">
          <span class="rounded bg-accent/20 px-2 py-0.5 text-xs font-bold text-accent">情绪时序</span>
          <h2 class="text-sm font-bold text-ui-text">涨停 / 跌停家数双轴走势与情绪周期</h2>
        </div>
        <div class="flex items-center gap-3 text-xs text-ui-text-3">
          <span class="inline-flex items-center gap-1.5">
            <span class="h-2 w-2 rounded-full bg-red-500"></span> 涨停家数(红柱)
          </span>
          <span class="inline-flex items-center gap-1.5">
            <span class="h-2 w-2 rounded-full bg-emerald-500"></span> 跌停家数(绿柱)
          </span>
          <span class="inline-flex items-center gap-1.5">
            <span class="h-1.5 w-3 bg-yellow-500 rounded"></span> 涨跌停比(折线)
          </span>
          <span class="inline-flex items-center gap-1.5">
            <span class="h-1.5 w-3 bg-purple-500 rounded"></span> 最高板(虚线)
          </span>
        </div>
      </div>

      <div class="mt-4 h-64 sm:h-72 w-full">
        <div ref="chartEl" class="h-full w-full" />
      </div>
      <p class="mt-2 text-[11px] text-ui-text-3 border-t border-ui-hairline/60 pt-2">
        ※ 红色虚线为 1:1 倒挂分水岭。当金色涨跌停比折线跌落至 1.0 下方时（跌停数 > 涨停数），确立短线极度冰点溃退，触发次日严禁开仓风控。
      </p>
    </section>

    <!-- 5. 情绪下级子模块：Tab 切换栏 (替代原垂直堆叠的5个折叠板，结构更紧凑直观) -->
    <section id="s37-workbench-section" class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-ui-hairline pb-2.5">
        <!-- Tab 切换按钮组 -->
        <div class="flex flex-wrap items-center gap-1.5 rounded-xl bg-ui-surface-2/70 p-1.5 border border-ui-hairline">
          <button
            type="button"
            class="rounded-lg px-3.5 py-1.5 text-xs font-semibold transition"
            :class="activeSubTab === 's37_backtest' ? 'bg-emerald-500/25 text-emerald-300 font-bold border border-emerald-500/50 shadow-[0_0_12px_rgba(16,185,129,0.25)]' : 'text-ui-text-3 hover:text-ui-text hover:bg-ui-fill-hover'"
            @click="activeSubTab = 's37_backtest'"
          >
            📉 跌停次日D1~D5回测 (策略37)
          </button>
          <button
            type="button"
            class="rounded-lg px-3.5 py-1.5 text-xs font-semibold transition"
            :class="activeSubTab === 'promotion_loss' ? 'bg-accent/20 text-accent font-bold border border-accent/40 shadow-sm' : 'text-ui-text-3 hover:text-ui-text hover:bg-ui-fill-hover'"
            @click="activeSubTab = 'promotion_loss'"
          >
            🪜 晋级天梯 & 亏钱效应
          </button>
          <button
            type="button"
            class="rounded-lg px-3.5 py-1.5 text-xs font-semibold transition"
            :class="activeSubTab === 'ladder' ? 'bg-accent/20 text-accent font-bold border border-accent/40 shadow-sm' : 'text-ui-text-3 hover:text-ui-text hover:bg-ui-fill-hover'"
            @click="activeSubTab = 'ladder'"
          >
            🏗️ 梯队全景结构
          </button>
          <button
            type="button"
            class="rounded-lg px-3.5 py-1.5 text-xs font-semibold transition"
            :class="activeSubTab === 'resonance' ? 'bg-amber-500/20 text-amber-300 font-bold border border-amber-500/40 shadow-sm' : 'text-ui-text-3 hover:text-ui-text hover:bg-ui-fill-hover'"
            @click="activeSubTab = 'resonance'"
          >
            ⚡ 题材共振矩阵
          </button>
          <button
            v-if="strongDragons.length"
            type="button"
            class="rounded-lg px-3.5 py-1.5 text-xs font-semibold transition"
            :class="activeSubTab === 'dragon' ? 'bg-rose-500/20 text-rose-300 font-bold border border-rose-500/40 shadow-sm' : 'text-ui-text-3 hover:text-ui-text hover:bg-ui-fill-hover'"
            @click="activeSubTab = 'dragon'"
          >
            🐉 空间龙头追踪 ({{ strongDragons.length }})
          </button>
        </div>

        <span class="text-xs text-ui-text-3 font-mono">
          {{
            activeSubTab === 's37_backtest'
              ? '每天跌停次日买入 D1~D5 走势曲线与多周期回测诊断'
              : activeSubTab === 'promotion_loss'
              ? '连板梯队晋级天梯与日内炸板核按钮大面监控'
              : activeSubTab === 'ladder'
              ? '按首板、2板、3板及以上梯队高度全景分布'
              : activeSubTab === 'resonance'
              ? '梯队题材共振主线与核心分支标的'
              : '市场空间板龙头与强势股追踪'
          }}
        </span>
      </div>

      <!-- Tab 内容区域 -->
      <div>
        <!-- Tab 1: 策略37联动与跌停回测工作台 (默认激活) -->
        <div v-show="activeSubTab === 's37_backtest'">
          <LimitDownWorkbench ref="limitDownWorkbenchRef" />
        </div>

        <!-- Tab 2: 连板梯队晋级天梯 & 日内大面监控 -->
        <div v-show="activeSubTab === 'promotion_loss'" class="card p-4 sm:p-5 border border-ui-hairline">
          <div class="grid gap-5 lg:grid-cols-2">
            <!-- 连板梯队晋级天梯 -->
            <section v-if="promotionLadder.length" class="space-y-3">
              <div class="flex items-center justify-between border-b border-ui-hairline pb-2">
                <div class="flex items-center gap-2">
                  <span class="rounded bg-accent/20 px-2 py-0.5 text-xs font-bold text-accent">晋级天梯</span>
                  <h3 class="text-sm font-semibold text-ui-text">连板晋级率与接力胜率</h3>
                </div>
                <span class="text-xs text-ui-text-3 font-mono">反映短线接力意愿</span>
              </div>

              <div class="space-y-2">
                <div
                  v-for="item in promotionLadder"
                  :key="item.stage"
                  class="rounded-xl border border-ui-hairline bg-ui-surface-2/40 p-2.5 space-y-1"
                >
                  <div class="flex items-center justify-between text-xs">
                    <span class="font-bold text-ui-text">{{ item.stage }}</span>
                    <div class="flex items-center gap-2">
                      <span class="font-mono text-ui-text-3">{{ item.count }} 只晋级</span>
                      <span
                        class="rounded px-2 py-0.5 font-mono text-xs font-bold"
                        :class="item.rate_pct >= 25 ? 'bg-rose-500/20 text-rose-300' : 'bg-ui-surface text-ui-text-2 border border-ui-hairline'"
                      >
                        晋级率 {{ item.rate_pct }}%
                      </span>
                    </div>
                  </div>
                  <div class="flex flex-wrap gap-1.5 pt-0.5">
                    <span
                      v-for="stk in item.stocks"
                      :key="stk"
                      class="rounded bg-ui-page px-2 py-0.5 text-[11px] font-mono text-ui-text-2 border border-ui-hairline"
                    >
                      {{ stk }}
                    </span>
                    <span v-if="!item.stocks.length" class="text-[11px] text-ui-text-3 italic">暂无在榜标的</span>
                  </div>
                  <div class="text-[10px] text-ui-text-3">{{ item.desc }}</div>
                </div>
              </div>
            </section>

            <!-- 日内大面与亏钱效应监控 -->
            <section v-if="badDrawdownStats" class="space-y-3">
              <div class="flex items-center justify-between border-b border-ui-hairline pb-2">
                <div class="flex items-center gap-2">
                  <span class="rounded bg-emerald-500/20 px-2 py-0.5 text-xs font-bold text-emerald-300">亏钱效应</span>
                  <h3 class="text-sm font-semibold text-ui-text">日内大面与炸板踩踏监控</h3>
                </div>
                <button
                  class="text-xs text-accent hover:underline inline-flex items-center gap-1"
                  @click="showBadApples = !showBadApples"
                >
                  {{ showBadApples ? '收起大面榜 ▲' : '查看大面恶性榜 ▼' }}
                </button>
              </div>

              <div class="grid grid-cols-3 gap-2 text-center">
                <div class="rounded-xl border border-ui-hairline bg-ui-surface-2/40 p-2.5">
                  <div class="text-[11px] text-ui-text-3">回落>7%大面</div>
                  <div class="text-lg font-bold font-mono text-emerald-400">
                    {{ badDrawdownStats.deep_drop_count }} 只
                  </div>
                </div>
                <div class="rounded-xl border border-ui-hairline bg-ui-surface-2/40 p-2.5">
                  <div class="text-[11px] text-ui-text-3">炸板翻绿翻阴</div>
                  <div class="text-lg font-bold font-mono text-emerald-300">
                    {{ badDrawdownStats.green_count }} 只
                  </div>
                </div>
                <div class="rounded-xl border border-ui-hairline bg-ui-surface-2/40 p-2.5">
                  <div class="text-[11px] text-ui-text-3">炸板翻跌停</div>
                  <div class="text-lg font-bold font-mono" :class="badDrawdownStats.limit_down_count > 0 ? 'text-red-500 animate-pulse' : 'text-ui-text-3'">
                    {{ badDrawdownStats.limit_down_count }} 只
                  </div>
                </div>
              </div>

              <!-- 大面股票清单 -->
              <div v-if="showBadApples" class="space-y-1.5 border border-ui-hairline rounded-xl p-2.5 bg-ui-surface-2/20">
                <div class="text-xs font-bold text-ui-text border-b border-ui-hairline/60 pb-1 flex justify-between">
                  <span>高位回撤极端亏损标的</span>
                  <span class="text-[10px] text-ui-text-3 font-normal">日内最高点至现价回落幅度</span>
                </div>
                <div class="max-h-48 overflow-y-auto space-y-1">
                  <div
                    v-for="b in badDrawdownStats.apples"
                    :key="b.code"
                    class="flex items-center justify-between text-xs p-1.5 rounded hover:bg-ui-fill-hover font-mono"
                  >
                    <div class="flex items-center gap-2">
                      <a :href="baiduStockUrl(b.code, b.name)" target="_blank" rel="noopener" class="font-bold font-sans text-ui-text hover:text-accent">
                        {{ b.name }}
                      </a>
                      <span class="text-ui-text-3 text-[11px]">{{ b.code }}</span>
                      <span class="rounded bg-ui-page px-1 text-[10px] text-ui-text-3">{{ b.industry }}</span>
                    </div>
                    <div class="flex items-center gap-3">
                      <span class="text-ui-text-3">现价 {{ fmtNum(b.price, 2) }}</span>
                      <span class="font-bold text-emerald-400">回撤 -{{ b.drawdown_pct }}%</span>
                      <span class="text-emerald-500 text-[11px]">跌 {{ fmtNum(b.pct, 2) }}%</span>
                    </div>
                  </div>
                </div>
              </div>
            </section>
          </div>
        </div>

        <!-- Tab 3: 梯队全景结构 -->
        <div v-show="activeSubTab === 'ladder'" class="card p-4 sm:p-5 border border-ui-hairline space-y-3">
          <div class="flex items-center justify-between border-b border-ui-hairline pb-2.5">
            <div class="flex items-center gap-2">
              <span class="rounded bg-accent/20 px-2 py-0.5 text-xs font-bold text-accent">全景分布</span>
              <h3 class="text-sm font-semibold text-ui-text">各高度梯队标的分布 (点击可快速筛选下方表格)</h3>
            </div>
            <span class="text-xs text-ui-text-3">共 {{ summary?.sealed ?? 0 }} 只封板</span>
          </div>

          <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div
              v-for="item in ladder"
              :key="item.height"
              class="rounded-xl border p-3 cursor-pointer transition hover:border-accent hover:bg-ui-fill-hover"
              :class="board === (item.height === 1 ? '首板' : `${item.height}板`) ? 'border-accent bg-accent/15' : 'border-ui-hairline bg-ui-surface-2/40'"
              @click="board = board === (item.height === 1 ? '首板' : `${item.height}板`) ? '全部' : (item.height === 1 ? '首板' : `${item.height}板`); pool = 'sealed'"
            >
              <div class="flex items-center justify-between">
                <span class="font-bold text-sm" :class="item.height >= 3 ? 'text-rose-400' : (item.height === 2 ? 'text-amber-300' : 'text-ui-text')">
                  {{ item.label }}
                </span>
                <span class="rounded bg-ui-surface px-2 py-0.5 font-mono text-xs font-bold text-accent border border-ui-hairline">
                  {{ item.count }} 只
                </span>
              </div>
              <div class="mt-2 flex flex-wrap gap-1.5">
                <span
                  v-for="stk in (item.stocks || []).slice(0, 4)"
                  :key="stk.code"
                  class="rounded bg-ui-page px-1.5 py-0.5 text-[11px] font-mono text-ui-text-2 border border-ui-hairline"
                >
                  {{ stk.name }}
                </span>
                <span v-if="(item.stocks?.length || 0) > 4" class="text-[10px] text-ui-text-3 self-center">
                  +{{ (item.stocks?.length || 0) - 4 }}只
                </span>
              </div>
            </div>
          </div>
        </div>

        <!-- Tab 4: 题材共振矩阵 -->
        <div v-show="activeSubTab === 'resonance'" class="card p-4 sm:p-5 border border-ui-hairline space-y-3">
          <div class="flex items-center justify-between border-b border-ui-hairline pb-2.5">
            <div class="flex items-center gap-2">
              <span class="rounded bg-amber-500/20 px-2 py-0.5 text-xs font-bold text-amber-300">题材主线</span>
              <h3 class="text-sm font-semibold text-ui-text">梯度题材关系与共振评级矩阵</h3>
            </div>
            <span class="text-xs text-ui-text-3">点击题材标签可筛选涨停池</span>
          </div>

          <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div
              v-for="t in themeResonance"
              :key="t.name"
              class="rounded-xl border border-ui-hairline bg-ui-surface-2/40 p-3.5 space-y-2 hover:border-accent transition cursor-pointer"
              :class="theme === t.name ? 'border-accent bg-accent/15' : ''"
              @click="selectTheme(t.name)"
            >
              <div class="flex items-center justify-between">
                <span class="font-bold text-sm text-ui-text hover:text-accent">{{ t.name }}</span>
                <span
                  class="rounded px-2 py-0.5 text-[10px] font-bold"
                  :class="t.resonance_tag === 'high' ? 'bg-red-500/25 text-red-300 border border-red-500/40' : (t.resonance_tag === 'medium' ? 'bg-amber-500/25 text-amber-300 border border-amber-500/40' : 'bg-ui-surface text-ui-text-3 border border-ui-hairline')"
                >
                  {{ t.resonance_level }}
                </span>
              </div>

              <div class="flex items-center justify-between text-xs text-ui-text-3 font-mono">
                <span>涨停总数: <b class="text-accent">{{ t.count }}</b> 只</span>
                <span>最高板: <b class="text-rose-400">{{ t.max_height }}</b> 板</span>
              </div>

              <p class="text-[11px] text-ui-text-3 leading-relaxed">
                {{ t.resonance_desc }}
              </p>

              <div class="flex flex-wrap gap-1 pt-1 border-t border-ui-hairline/60">
                <span
                  v-for="s in (t.stocks || []).slice(0, 3)"
                  :key="s.code"
                  class="rounded bg-ui-page px-1.5 py-0.5 text-[10px] text-ui-text-2 border border-ui-hairline"
                >
                  {{ s.name }} ({{ s.limit_days || 1 }}板)
                </span>
              </div>
            </div>
          </div>
        </div>

        <!-- Tab 5: 空间龙头追踪 -->
        <div v-show="activeSubTab === 'dragon' && strongDragons.length" class="card p-4 sm:p-5 border border-ui-hairline space-y-3">
          <div class="flex items-center justify-between border-b border-ui-hairline pb-2.5">
            <div class="flex items-center gap-2">
              <span class="rounded bg-rose-500/20 px-2 py-0.5 text-xs font-bold text-rose-300">空间龙头</span>
              <h3 class="text-sm font-semibold text-ui-text">强势股【X天X板】龙虎追踪 (共 {{ strongDragons.length }} 只标的)</h3>
            </div>
            <span class="text-xs text-ui-text-3">高辨识度连板空间标的</span>
          </div>

          <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            <div
              v-for="s in strongDragons"
              :key="s.code"
              class="rounded-xl border border-ui-hairline bg-ui-surface-2/40 p-3 space-y-2 hover:border-rose-500/60 transition"
            >
              <div class="flex items-start justify-between">
                <div>
                  <a
                    :href="baiduStockUrl(s.code, s.name)"
                    target="_blank"
                    rel="noopener"
                    class="font-bold text-base hover:text-accent"
                  >
                    {{ s.name }}
                  </a>
                  <div class="text-xs font-mono text-ui-text-3">{{ s.code }}</div>
                </div>
                <span
                  class="rounded-lg bg-rose-500/20 border border-rose-500/50 px-2 py-0.5 text-xs font-bold font-mono text-rose-400"
                >
                  {{ s.zt_stat || (s.limit_days ? `${s.limit_days}连板` : '首板') }}
                </span>
              </div>

              <div class="flex items-baseline justify-between text-xs">
                <span class="font-mono text-base font-bold tabular-nums">{{ fmtNum(s.price, 2) }}</span>
                <span class="text-up font-bold font-mono">{{ s.pct == null ? '—' : `+${fmtNum(s.pct, 2)}%` }}</span>
              </div>

              <div class="grid grid-cols-2 gap-1 text-[11px] text-ui-text-3 border-t border-ui-hairline/60 pt-2 font-mono">
                <div>封单: <b class="text-ui-text">{{ s.seal_fund_yi != null ? `${fmtNum(s.seal_fund_yi, 2)}亿` : '—' }}</b></div>
                <div>首封: <b class="text-ui-text">{{ s.first_seal || '—' }}</b></div>
              </div>

              <div v-if="s.reason" class="text-[11px] text-ui-text-2 line-clamp-1">
                <span class="text-accent font-medium">题材：</span>{{ s.reason }}
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 8. 全量涨停池、炸板与跌停全景跟踪明细 -->
    <section class="card overflow-hidden">
      <div class="space-y-3 border-b border-ui-hairline p-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex flex-wrap gap-2">
            <button
              class="btn"
              :class="pool === 'sealed' ? 'btn-primary text-accent font-bold' : ''"
              @click="switchPool('sealed')"
            >
              已封板 {{ summary?.sealed ?? '—' }}
            </button>
            <button
              class="btn"
              :class="pool === 'broken' ? 'btn-primary text-amber-300 font-bold' : ''"
              @click="switchPool('broken')"
            >
              炸板跟踪 {{ summary?.broken ?? '—' }}
            </button>
            <button
              class="btn transition-all"
              :class="pool === 'down' ? 'btn-primary text-emerald-200 font-black border-emerald-400 bg-emerald-600/30 shadow-[0_0_14px_rgba(16,185,129,0.35)] ring-1 ring-emerald-400/50' : 'text-emerald-400/80 hover:text-emerald-300 hover:bg-emerald-500/10 border-emerald-500/20'"
              @click="switchPool('down')"
            >
              跌停分析 {{ downAnalysis?.total_down || summary?.down || '—' }}
            </button>
          </div>
          <span class="text-xs text-ui-text-3">
            显示 {{ pool === 'down' ? filteredDownStocks.length : rows.length }} / {{ pool === 'down' ? downStocks.length : sourceRows.length }} 只标的
          </span>
        </div>

        <!-- 跌停池专属概览横幅 (醒目翠绿主调) -->
        <div
          v-if="pool === 'down' && downAnalysis"
          class="grid gap-2 sm:grid-cols-2 lg:grid-cols-5 rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-3 text-xs"
        >
          <div class="flex items-center justify-between p-1.5 border-r border-emerald-500/20">
            <span class="text-emerald-400/90 font-medium">跌停总计:</span>
            <span class="font-mono font-black text-base text-emerald-300 drop-shadow-[0_0_8px_rgba(52,211,153,0.4)]">{{ downAnalysis.total_down }} 只</span>
          </div>
          <div class="flex items-center justify-between p-1.5 border-r border-emerald-500/20">
            <span class="text-emerald-400/90 font-medium">封死跌停:</span>
            <span class="font-mono font-bold text-sm text-emerald-400">{{ downAnalysis.sealed_count }} 只</span>
          </div>
          <div class="flex items-center justify-between p-1.5 border-r border-emerald-500/20">
            <span class="text-emerald-400/90 font-medium">触及跌停开板:</span>
            <span class="font-mono font-bold text-sm text-yellow-300">{{ downAnalysis.touched_count }} 只</span>
          </div>
          <div class="flex items-center justify-between p-1.5 border-r border-emerald-500/20">
            <span class="text-emerald-400/90 font-medium">跌停开盘(一字):</span>
            <span class="font-mono font-black text-sm text-emerald-300 drop-shadow-[0_0_6px_rgba(52,211,153,0.3)]">{{ downAnalysis.open_down_count }} 只</span>
          </div>
          <div class="flex items-center justify-between p-1.5">
            <span class="text-emerald-400/90 font-medium">跌停总封单:</span>
            <span class="font-mono font-bold text-sm text-emerald-200">{{ downAnalysis.total_seal_fund_yi }} 亿</span>
          </div>
        </div>

        <!-- 搜索与筛选工具栏 -->
        <div class="flex flex-wrap gap-2">
          <input
            v-model="query"
            class="min-w-60 flex-1 rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-sm"
            :placeholder="pool === 'down' ? '搜索跌停股票代码、名称、行业或原因' : '搜索股票代码、名称、题材标签或涨停原因'"
            aria-label="搜索股票"
          />

          <!-- 跌停池专属状态筛选 (醒目翠绿主调) -->
          <div v-if="pool === 'down'" class="flex items-center gap-1 rounded-lg border border-emerald-500/30 bg-emerald-950/25 p-1">
            <button
              v-for="df in [
                { key: 'all', label: '全部' },
                { key: 'sealed', label: '封死跌停' },
                { key: 'touched', label: '触及开板' },
                { key: 'open_down', label: '跌停开盘' },
              ]"
              :key="df.key"
              type="button"
              class="rounded px-2.5 py-1 text-xs font-semibold transition"
              :class="downFilter === df.key ? 'bg-emerald-600 text-white font-black shadow-md shadow-emerald-500/30' : 'text-emerald-400/80 hover:text-emerald-300 hover:bg-emerald-500/15'"
              @click="downFilter = df.key as any"
            >
              {{ df.label }}
            </button>
          </div>

          <!-- 涨停池/连板筛选 -->
          <select
            v-if="pool !== 'down'"
            v-model="board"
            class="rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-sm"
            aria-label="连板筛选"
          >
            <option>全部</option>
            <option>首板</option>
            <option>连板</option>
            <option v-for="item in ladder.filter((l) => l.height > 1)" :key="item.height">
              {{ item.height }}板
            </option>
          </select>

          <select v-model="sort" class="rounded-lg border border-ui-hairline bg-ui-page px-3 py-2 text-sm" aria-label="排序方式">
            <option value="height">{{ pool === 'down' ? '封单金额优先' : '连板高度优先' }}</option>
            <option value="change">{{ pool === 'down' ? '跌幅优先' : '涨幅优先' }}</option>
            <option value="time">时间排序 (09:25起)</option>
          </select>

          <button
            v-if="query || theme || board !== '全部' || downFilter !== 'all'"
            class="btn text-ui-text-2 hover:text-accent"
            @click="query = ''; theme = ''; board = '全部'; downFilter = 'all'"
          >
            清除筛选{{ theme ? ' · ' + theme : '' }}
          </button>
        </div>
      </div>

      <!-- A. 跌停分析专属表格视图 (视觉高度与已封板表格统一保持一致，吸顶表头与内部平滑滚动) -->
      <div v-if="pool === 'down'" class="overflow-x-auto max-h-[460px] overflow-y-auto border-t border-ui-hairline/60">
        <table class="w-full text-left text-sm">
          <thead class="sticky top-0 z-10 border-b border-emerald-500/30 text-xs text-emerald-300 bg-ui-surface-2 shadow-sm">
            <tr>
              <th class="whitespace-nowrap py-2.5 px-3">标的 / 跌停形态</th>
              <th class="whitespace-nowrap py-2.5 px-3">现价 / 跌幅</th>
              <th class="min-w-80 py-2.5 px-3">跌停题材与详细归因</th>
              <th class="whitespace-nowrap py-2.5 px-3">跌停 / 记录时间</th>
              <th class="whitespace-nowrap py-2.5 px-3">跌停封单 / 撬板反弹</th>
              <th class="whitespace-nowrap py-2.5 px-3 text-center">策略37联动</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-ui-hairline">
            <tr v-for="s in filteredDownStocks" :key="s.code" class="align-middle hover:bg-emerald-950/15">
              <td class="whitespace-nowrap py-2 px-3">
                <div class="flex items-center gap-2">
                  <a
                    :href="baiduStockUrl(s.code, s.name)"
                    target="_blank"
                    rel="noopener"
                    class="font-semibold text-sm hover:text-emerald-400"
                  >
                    {{ s.name }}
                  </a>
                  <span class="font-mono text-xs text-ui-text-3">{{ s.code }}</span>
                  <span
                    class="rounded px-1.5 py-0.5 text-xs font-mono"
                    :class="{
                      'bg-emerald-500/25 text-emerald-300 border border-emerald-500/50 font-bold': s.status_label === '封死跌停',
                      'bg-emerald-500/35 text-emerald-200 border border-emerald-400 font-black shadow-[0_0_8px_rgba(52,211,153,0.35)]': s.status_label === '一字跌停',
                      'bg-amber-500/25 text-amber-300 border border-amber-500/40 font-bold': s.status_label.includes('撬板') || s.status_label.includes('触及'),
                      'bg-teal-500/25 text-teal-300 border border-teal-500/40 font-bold': s.status_label === '跌停开盘',
                      'bg-emerald-950/40 text-emerald-400/90 border border-emerald-900/60 font-medium': s.status_label === '大幅杀跌',
                    }"
                  >
                    {{ s.status_label }}
                  </span>
                  <span v-if="s.is_open_down && s.status_label !== '一字跌停'" class="rounded bg-emerald-500/20 px-1 py-0.5 text-[10px] text-emerald-300 border border-emerald-500/40 font-mono font-bold">
                    竞价跌停
                  </span>
                </div>
              </td>
              <td class="whitespace-nowrap py-2 px-3">
                <div class="font-semibold font-mono tabular-nums text-sm text-ui-text">{{ fmtNum(s.price, 2) }}</div>
                <div class="text-xs text-emerald-400 font-bold font-mono">
                  {{ s.pct == null ? '—' : `${fmtNum(s.pct, 2)}%` }}
                </div>
              </td>
              <td class="py-2 px-3">
                <!-- 跌停所属核心题材概念 Chips（支持点击快速筛选） -->
                <div v-if="s.themes?.length" class="mb-1 flex flex-wrap gap-1">
                  <button
                    v-for="tag in s.themes"
                    :key="tag"
                    class="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[11px] text-emerald-300 transition hover:bg-emerald-500/20"
                    @click="theme = theme === tag ? '' : tag; pool = 'down'"
                  >
                    {{ tag }}
                  </button>
                </div>
                <p v-else class="text-xs text-ui-text-3">暂无核心细分题材</p>

                <!-- 跌停原因与详细归因（支持展开收起完整理由） -->
                <details v-if="s.reason_detail" class="mt-0.5 text-xs leading-5 text-ui-text-2">
                  <summary class="cursor-pointer truncate max-w-lg hover:text-emerald-400">
                    <span>{{ s.reason_detail.slice(0, 50) }}…</span>
                    <span class="ml-1.5 text-emerald-400 font-medium">展开详细归因</span>
                  </summary>
                  <p class="mt-1.5 whitespace-pre-line rounded-lg bg-ui-page p-2.5 border border-ui-hairline text-[11px] text-ui-text-2">
                    {{ s.reason_detail }}
                  </p>
                </details>
                <p v-else-if="s.reason" class="mt-0.5 text-xs text-ui-text-3 truncate max-w-lg">{{ s.reason }}</p>
                <p v-if="s.industry" class="text-[10px] text-ui-text-3">行业 · {{ s.industry }}</p>
              </td>
              <td class="whitespace-nowrap py-2 px-3 font-mono text-xs text-ui-text-2">
                <div>首跌: <b class="text-ui-text">{{ s.first_seal || s.quote_at?.slice(11) || '09:25:00' }}</b></div>
                <div class="text-[10px] text-ui-text-3">{{ s.quote_at?.slice(11) || '—' }}</div>
              </td>
              <td class="whitespace-nowrap py-2 px-3 text-xs leading-5">
                <div v-if="s.seal_fund_yi">
                  封单: <b class="text-emerald-400 font-bold font-mono">{{ fmtNum(s.seal_fund_yi, 3) }}</b> 亿
                </div>
                <div v-else class="text-ui-text-3">封单量较轻</div>
                <div v-if="s.rebound_pct != null" class="text-yellow-400 font-bold font-mono">
                  撬板反弹: +{{ s.rebound_pct }}%
                </div>
                <div class="text-[10px] text-ui-text-3">跌停价: <b class="text-emerald-400 font-mono">{{ fmtNum(s.limit_down, 2) }}</b></div>
              </td>
              <td class="whitespace-nowrap py-2 px-3 text-center">
                <button
                  type="button"
                  class="rounded px-2.5 py-1 text-xs font-bold text-emerald-300 hover:text-white bg-emerald-500/20 hover:bg-emerald-600 border border-emerald-500/40 transition shadow-xs"
                  @click="openStockBacktest(s.code)"
                >
                  回测历史 ↗
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- B. 涨停池 / 炸板跟踪表格视图 (视觉高度与跌停表格统一保持一致为 max-h-[460px]，支持平滑滚动与吸顶) -->
      <div v-else class="overflow-x-auto max-h-[460px] overflow-y-auto border-t border-ui-hairline/60">
        <table class="w-full text-left text-sm">
          <thead class="sticky top-0 z-10 border-b border-ui-hairline text-xs text-ui-text-2 bg-ui-surface-2 shadow-sm">
            <tr>
              <th class="whitespace-nowrap py-2.5 px-3">标的 / X天X板</th>
              <th class="whitespace-nowrap py-2.5 px-3">现价 / 涨跌幅</th>
              <th class="min-w-80 py-2.5 px-3">涨停题材与详细归因</th>
              <th class="whitespace-nowrap py-2.5 px-3">首封 / 记录时间</th>
              <th v-if="hasMicrostructure" class="whitespace-nowrap py-2.5 px-3">封单 / 炸板</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-ui-hairline">
            <tr v-for="s in rows" :key="s.code" class="align-middle hover:bg-ui-fill-hover">
              <td class="whitespace-nowrap py-2 px-3">
                <div class="flex items-center gap-2">
                  <a
                    :href="baiduStockUrl(s.code, s.name)"
                    target="_blank"
                    rel="noopener"
                    class="font-semibold text-sm hover:text-accent"
                  >
                    {{ s.name }}
                  </a>
                  <span class="font-mono text-xs text-ui-text-3">{{ s.code }}</span>
                  <!-- X天X板 / 连板高度 -->
                  <span
                    v-if="s.zt_stat || s.limit_days"
                    class="rounded px-1.5 py-0.5 text-xs font-bold font-mono"
                    :class="(s.limit_days ?? 1) >= 2 ? 'bg-rose-500/20 text-rose-400 border border-rose-500/40' : 'bg-accent/15 text-accent'"
                  >
                    {{ s.zt_stat || (s.limit_days === 1 ? '首板' : `${s.limit_days}连板`) }}
                  </span>
                </div>
              </td>
              <td class="whitespace-nowrap py-2 px-3">
                <div class="font-semibold font-mono tabular-nums text-sm">{{ fmtNum(s.price, 2) }}</div>
                <div class="text-xs">
                  <ChgText :chg="s.pct">
                    {{ s.pct == null ? '—' : (s.pct > 0 ? '+' : '') + fmtNum(s.pct, 2) + '%' }}
                  </ChgText>
                </div>
              </td>
              <td class="py-2 px-3">
                <div v-if="s.themes?.length" class="mb-1 flex flex-wrap gap-1">
                  <button
                    v-for="tag in s.themes"
                    :key="tag"
                    class="rounded border border-ui-hairline px-1.5 py-0.5 text-[11px] text-accent transition hover:bg-accent/15"
                    @click="theme = theme === tag ? '' : tag"
                  >
                    {{ tag }}
                  </button>
                </div>
                <p v-else class="text-xs text-ui-text-3">数据源暂无题材标签</p>
                <details v-if="s.reason_detail" class="mt-0.5 text-xs leading-5 text-ui-text-2">
                  <summary class="cursor-pointer truncate max-w-lg hover:text-accent">
                    <span>{{ s.reason_detail.slice(0, 60) }}…</span>
                    <span class="ml-1.5 text-accent font-medium">展开</span>
                  </summary>
                  <p class="mt-1.5 whitespace-pre-line rounded-lg bg-ui-page p-2.5 border border-ui-hairline text-[11px]">
                    {{ s.reason_detail }}
                  </p>
                </details>
                <p v-else-if="s.reason" class="mt-0.5 text-xs text-ui-text-3 truncate max-w-lg">{{ s.reason }}</p>
                <p v-if="s.industry" class="text-[10px] text-ui-text-3">行业 · {{ s.industry }}</p>
              </td>
              <td class="whitespace-nowrap py-2 px-3 font-mono text-xs text-ui-text-2">
                <div>首封: <b class="text-ui-text">{{ s.first_seal || '—' }}</b></div>
                <div class="text-[10px] text-ui-text-3">{{ s.quote_at?.slice(11) || '—' }}</div>
              </td>
              <td v-if="hasMicrostructure" class="whitespace-nowrap py-2 px-3 text-xs leading-5 text-ui-text-2">
                <div>封单 <b class="text-ui-text font-mono">{{ fmtNum(s.seal_fund_yi, 3) }}</b> 亿</div>
                <div>炸板 <b class="text-amber-400 font-mono">{{ s.break_times ?? 0 }}</b> 次</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="pool === 'down' ? !filteredDownStocks.length : !rows.length" class="px-4 py-12 text-center text-sm text-ui-text-2">
        {{ !data?.trade_date ? '实时数据暂不可用，正在尝试更新' : '当前筛选下暂无股票，可清除筛选查看完整列表' }}
      </p>
      <p class="border-t border-ui-hairline p-4 text-xs leading-relaxed text-ui-text-3">
        ※ 短线情绪看板整合了连板梯队、题材共振主线与涨跌停比。当全市场跌停数超过涨停数时，触发一票否决硬纪律，次日禁止开仓。
      </p>
    </section>
  </main>
</template>
