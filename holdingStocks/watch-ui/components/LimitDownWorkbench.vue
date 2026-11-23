<script setup lang="ts">
import * as echarts from 'echarts'
import { fmtNum } from '~/utils/format'
import type { LimitDownBacktestReport, SingleStockHistoryReport } from '~/types/marketRadar'

const props = defineProps<{
  initialTimeframe?: string
}>()

const timeframe = ref(props.initialTimeframe || 'half_year')
const curveMode = ref<'compound' | 'additive'>('compound') // 复合净值走势 或 单利累加走势
const showDailyDetails = ref(false)
const report = ref<LimitDownBacktestReport | null>(null)
const loading = ref(false)
const error = ref('')

// 单股回测弹窗状态
const showStockModal = ref(false)
const singleStockReport = ref<SingleStockHistoryReport | null>(null)
const singleStockLoading = ref(false)
const singleStockError = ref('')

// 图表 DOM 引用
const curveChartEl = ref<HTMLElement | null>(null)
const holdingBarChartEl = ref<HTMLElement | null>(null)
let curveChart: echarts.ECharts | null = null
let holdingBarChart: echarts.ECharts | null = null

async function fetchReport(tf: string) {
  loading.value = true
  error.value = ''
  try {
    const res = await fetch(`/api/limit-down/backtest?timeframe=${tf}`)
    const contentType = res.headers.get('content-type') || ''
    if (!res.ok || !contentType.includes('application/json')) {
      throw new Error(`回测服务正在连接（HTTP ${res.status}），请稍后重试`)
    }
    const d = await res.json()
    if (d.error) throw new Error(d.error)
    report.value = d
    nextTick(() => {
      renderCurveChart()
      renderHoldingBarChart()
    })
  } catch (e: any) {
    error.value = e?.message || '读取回测数据失败，请确认服务已启动'
  } finally {
    loading.value = false
  }
}

function handleTimeframeChange(tf: string) {
  timeframe.value = tf
  void fetchReport(tf)
}

function toggleCurveMode(mode: 'compound' | 'additive') {
  curveMode.value = mode
  renderCurveChart()
}

// 暴露给父组件调用：打开某只股票的单股历史回测
async function inspectStock(code: string) {
  showStockModal.value = true
  singleStockLoading.value = true
  singleStockError.value = ''
  singleStockReport.value = null
  try {
    const res = await fetch(`/api/limit-down/stock-history?code=${code}`)
    const contentType = res.headers.get('content-type') || ''
    if (!res.ok || !contentType.includes('application/json')) {
      throw new Error(`单股历史服务正在连接（HTTP ${res.status}），请稍后重试`)
    }
    const d = await res.json()
    if (d.error && !d.events?.length) throw new Error(d.error)
    singleStockReport.value = d
  } catch (e: any) {
    singleStockError.value = e?.message || '单股数据获取失败'
  } finally {
    singleStockLoading.value = false
  }
}

defineExpose({
  inspectStock,
  fetchReport,
})

// 绘制 D1~D5 随时间推移的走势曲线图（核心需求）
function renderCurveChart() {
  if (!curveChartEl.value || !report.value?.daily_curves) return
  if (!curveChart) {
    curveChart = echarts.init(curveChartEl.value)
  }

  const curves = report.value.daily_curves
  const dates = curves.dates || []
  const seriesSource = curveMode.value === 'compound' ? curves.compound_series : curves.additive_series
  const details = curves.daily_details || []

  // 颜色定义：D1(天蓝), D2(薄荷绿), D3(琥珀黄), D4(珊瑚橙), D5(玫瑰红)
  const colors = {
    d1: '#38bdf8', // sky-400
    d2: '#34d399', // emerald-400
    d3: '#fbbf24', // amber-400
    d4: '#fb923c', // orange-400
    d5: '#f43f5e', // rose-500
  }

  const series = [
    {
      name: 'D1 走势 (持1天)',
      type: 'line',
      smooth: true,
      data: seriesSource?.d1 || [],
      symbol: 'circle',
      symbolSize: dates.length > 50 ? 2 : 5,
      itemStyle: { color: colors.d1 },
      lineStyle: { width: 3, color: colors.d1 },
    },
    {
      name: 'D2 走势 (持2天)',
      type: 'line',
      smooth: true,
      data: seriesSource?.d2 || [],
      symbol: 'circle',
      symbolSize: dates.length > 50 ? 2 : 4,
      itemStyle: { color: colors.d2 },
      lineStyle: { width: 2, color: colors.d2 },
    },
    {
      name: 'D3 走势 (持3天)',
      type: 'line',
      smooth: true,
      data: seriesSource?.d3 || [],
      symbol: 'circle',
      symbolSize: dates.length > 50 ? 2 : 4,
      itemStyle: { color: colors.d3 },
      lineStyle: { width: 2, color: colors.d3 },
    },
    {
      name: 'D4 走势 (持4天)',
      type: 'line',
      smooth: true,
      data: seriesSource?.d4 || [],
      symbol: 'circle',
      symbolSize: dates.length > 50 ? 2 : 4,
      itemStyle: { color: colors.d4 },
      lineStyle: { width: 2, color: colors.d4 },
    },
    {
      name: 'D5 走势 (持5天)',
      type: 'line',
      smooth: true,
      data: seriesSource?.d5 || [],
      symbol: 'circle',
      symbolSize: dates.length > 50 ? 2 : 5,
      itemStyle: { color: colors.d5 },
      lineStyle: { width: 3, color: colors.d5 },
    },
  ]

  curveChart.setOption({
    backgroundColor: 'transparent',
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross', lineStyle: { color: '#64748b', type: 'dashed' } },
      backgroundColor: 'rgba(15, 23, 42, 0.94)',
      borderColor: '#334155',
      borderWidth: 1,
      textStyle: { color: '#e2e8f0', fontSize: 12 },
      formatter: (params: any) => {
        if (!params?.length) return ''
        const idx = params[0].dataIndex
        const dt = dates[idx] || '—'
        const detail = details[idx]
        const sampleList = detail?.sample_stocks || detail?.sample_names || []
        const sampleStr = sampleList.length ? sampleList.join('、') : '无'
        const count = detail?.stock_count ?? detail?.buy_count ?? 0

        let html = `<div class="font-bold border-b border-slate-700 pb-1 mb-1.5 flex items-center justify-between gap-4">
          <span class="text-white">${dt} 买入执行</span>
          <span class="text-xs font-mono text-cyan-400">当日跌停买入 ${count} 只</span>
        </div>`
        html += `<div class="text-[11px] text-slate-400 mb-2 truncate max-w-xs">标的抽样: ${sampleStr}</div>`
        html += `<div class="space-y-1 font-mono text-xs">`

        const labels = ['D1 (持1天)', 'D2 (持2天)', 'D3 (持3天)', 'D4 (持4天)', 'D5 (持5天)']
        const keys = ['d1', 'd2', 'd3', 'd4', 'd5'] as const
        const clrKeys = [colors.d1, colors.d2, colors.d3, colors.d4, colors.d5]

        keys.forEach((k, i) => {
          const cumVal = seriesSource[k]?.[idx]
          const singleRet = detail ? ((detail as any)[`mean_${k}`] ?? (detail as any)[`${k}_ret`]) : null
          const isPos = (cumVal ?? 0) >= 0
          html += `<div class="flex items-center justify-between gap-4">
            <span style="color: ${clrKeys[i]}" class="font-bold">● ${labels[i]}:</span>
            <span class="flex items-center gap-2">
              <b class="${isPos ? 'text-red-400' : 'text-emerald-400'}">${cumVal != null ? `${cumVal > 0 ? '+' : ''}${cumVal.toFixed(2)}%` : '—'}</b>
              <span class="text-[10px] text-slate-400">单笔: ${singleRet != null ? `${singleRet > 0 ? '+' : ''}${singleRet.toFixed(2)}%` : '—'}</span>
            </span>
          </div>`
        })
        html += `</div>`
        return html
      },
    },
    legend: {
      data: ['D1 走势 (持1天)', 'D2 走势 (持2天)', 'D3 走势 (持3天)', 'D4 走势 (持4天)', 'D5 走势 (持5天)'],
      textStyle: { color: '#94a3b8', fontSize: 11 },
      top: 6,
      right: 16,
    },
    grid: { left: 16, right: 32, bottom: 24, top: 46, containLabel: true },
    xAxis: {
      type: 'category',
      data: dates,
      axisLine: { lineStyle: { color: '#334155' } },
      axisLabel: { color: '#94a3b8', fontSize: 10, rotate: dates.length > 20 ? 30 : 0 },
    },
    yAxis: {
      type: 'value',
      name: curveMode.value === 'compound' ? '复合收益 (%)' : '累加收益 (%)',
      axisLabel: { color: '#94a3b8', fontSize: 10, formatter: '{value}%' },
      splitLine: { lineStyle: { color: 'rgba(51, 65, 85, 0.4)', type: 'dashed' } },
    },
    series: [
      ...series,
      {
        name: '0% 保本基准',
        type: 'line',
        data: [],
        markLine: {
          symbol: 'none',
          data: [{ yAxis: 0, lineStyle: { color: '#ef4444', type: 'dashed', width: 1.5 } }],
          label: { formatter: '0% 保本基准', color: '#f87171', fontSize: 10, position: 'insideEndTop' },
        },
      },
    ],
  })
}

// 辅助图：D1~D5 平均收益与胜率柱状图
function renderHoldingBarChart() {
  if (!holdingBarChartEl.value || !report.value?.holding_metrics) return
  if (!holdingBarChart) {
    holdingBarChart = echarts.init(holdingBarChartEl.value)
  }

  const m = report.value.holding_metrics
  const days = ['D1 (次日)', 'D2 (持2日)', 'D3 (持3日)', 'D4 (持4日)', 'D5 (持5日)']
  const keys = ['d1', 'd2', 'd3', 'd4', 'd5']

  const meanRets = keys.map((k) => m[k]?.mean_ret_pct ?? 0)
  const winRates = keys.map((k) => m[k]?.win_rate_pct ?? 0)

  holdingBarChart.setOption({
    backgroundColor: 'transparent',
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      formatter: (params: any) => {
        const idx = params[0]?.dataIndex ?? 0
        const k = keys[idx]
        const met = m[k] || {}
        let s = `<div class="font-bold border-b border-gray-600/50 pb-1 mb-1">${days[idx]} 持仓表现</div>`
        s += `<div class="text-xs space-y-1">
          <div class="flex justify-between gap-4"><span>平均收益率:</span> <b class="${(met.mean_ret_pct || 0) >= 0 ? 'text-red-400' : 'text-emerald-400'}">${met.mean_ret_pct ?? '—'}%</b></div>
          <div class="flex justify-between gap-4"><span>胜率:</span> <b class="text-yellow-400">${met.win_rate_pct ?? '—'}%</b></div>
          <div class="flex justify-between gap-4"><span>盈亏比:</span> <b class="text-accent">${met.profit_factor ?? '—'}</b></div>
          <div class="flex justify-between gap-4"><span>有效样本数:</span> <span>${met.count ?? 0} 次</span></div>
        </div>`
        return s
      },
    },
    legend: {
      data: ['平均收益率 (%)', '胜率 (%)'],
      textStyle: { color: '#9ca3af', fontSize: 11 },
      top: 4,
      right: 12,
    },
    grid: { left: 16, right: 28, bottom: 20, top: 40, containLabel: true },
    xAxis: {
      type: 'category',
      data: days,
      axisLine: { lineStyle: { color: '#4b5563' } },
      axisLabel: { color: '#d1d5db', fontSize: 11, fontWeight: 'bold' },
    },
    yAxis: [
      {
        type: 'value',
        name: '收益率 (%)',
        axisLabel: { color: '#9ca3af', fontSize: 10, formatter: '{value}%' },
        splitLine: { lineStyle: { color: 'rgba(75, 85, 99, 0.25)', type: 'dashed' } },
      },
      {
        type: 'value',
        name: '胜率 (%)',
        position: 'right',
        min: 0,
        max: 100,
        axisLabel: { color: '#eab308', fontSize: 10, formatter: '{value}%' },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '平均收益率 (%)',
        type: 'bar',
        barMaxWidth: 36,
        data: meanRets.map((v) => ({
          value: v,
          itemStyle: {
            color:
              v >= 0
                ? new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: '#f87171' },
                    { offset: 1, color: '#dc2626' },
                  ])
                : new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: '#34d399' },
                    { offset: 1, color: '#059669' },
                  ]),
            borderRadius: [4, 4, 0, 0],
          },
        })),
        label: {
          show: true,
          position: 'top',
          formatter: (p: any) => `${p.value > 0 ? '+' : ''}${p.value}%`,
          fontSize: 10,
          fontWeight: 'bold',
          color: '#e5e7eb',
        },
      },
      {
        name: '胜率 (%)',
        type: 'line',
        yAxisIndex: 1,
        data: winRates,
        symbolSize: 7,
        itemStyle: { color: '#eab308' },
        lineStyle: { width: 2.5, color: '#eab308' },
        label: {
          show: true,
          position: 'bottom',
          formatter: '{c}%',
          color: '#facc15',
          fontSize: 10,
        },
      },
    ],
  })
}

function handleResize() {
  curveChart?.resize()
  holdingBarChart?.resize()
}

onMounted(() => {
  void fetchReport(timeframe.value)
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  curveChart?.dispose()
  holdingBarChart?.dispose()
})
</script>

<template>
  <div class="space-y-5">
    <!-- 1. 顶部控制栏：周期选择与【点击回测】核心按钮 -->
    <div class="card p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4 border border-ui-hairline bg-ui-surface-2/40">
      <div>
        <div class="flex items-center gap-2">
          <span class="rounded bg-emerald-500/20 px-2.5 py-0.5 text-xs font-bold text-emerald-300 border border-emerald-500/40">策略37量化引擎</span>
          <h2 class="text-base sm:text-lg font-bold text-ui-text">跌停标的次日买入 · D1 ~ D5 走势曲线与多周期回测</h2>
        </div>
        <p class="mt-1 text-xs text-ui-text-2">
          模拟统计全市场跌停股票次日开盘买入后，分别持仓 1 天至 5 天的净值走势演变曲线，解答“持仓1-5日现在的趋势是不是更好”。
        </p>
      </div>

      <!-- 操作按钮与参数选择区 -->
      <div class="flex flex-wrap items-center gap-3">
        <!-- 周期快捷选择 -->
        <div class="flex items-center rounded-lg border border-ui-hairline bg-ui-page p-1">
          <button
            v-for="item in [
              { key: 'one_week', label: '近1周' },
              { key: 'one_month', label: '近1个月' },
              { key: 'half_year', label: '近半年' },
              { key: 'since_2023', label: '2023年至今' },
            ]"
            :key="item.key"
            type="button"
            class="rounded px-2.5 py-1 text-xs font-medium transition"
            :class="timeframe === item.key ? 'bg-emerald-500/20 text-emerald-300 font-bold border border-emerald-500/40 shadow-xs' : 'text-ui-text-3 hover:text-ui-text'"
            :disabled="loading"
            @click="handleTimeframeChange(item.key)"
          >
            {{ item.label }}
          </button>
        </div>

        <!-- 曲线形态模式切换 -->
        <div class="flex items-center rounded-lg border border-ui-hairline bg-ui-page p-1 text-xs">
          <button
            type="button"
            class="rounded px-2 py-1 font-medium transition"
            :class="curveMode === 'compound' ? 'bg-emerald-500/20 text-emerald-300 font-bold border border-emerald-500/40' : 'text-ui-text-3 hover:text-ui-text'"
            @click="toggleCurveMode('compound')"
          >
            复合净值
          </button>
          <button
            type="button"
            class="rounded px-2 py-1 font-medium transition"
            :class="curveMode === 'additive' ? 'bg-emerald-500/20 text-emerald-300 font-bold border border-emerald-500/40' : 'text-ui-text-3 hover:text-ui-text'"
            @click="toggleCurveMode('additive')"
          >
            单利累加
          </button>
        </div>

        <!-- 醒目的【点击回测】主按钮（用户重点要求） -->
        <button
          type="button"
          class="btn inline-flex items-center gap-1.5 px-4 py-2 font-black text-white bg-emerald-600 hover:bg-emerald-500 shadow-md shadow-emerald-500/30 transition active:scale-95 rounded-lg"
          :disabled="loading"
          @click="fetchReport(timeframe)"
        >
          <svg
            v-if="loading"
            class="h-4 w-4 animate-spin text-white"
            fill="none"
            viewBox="0 0 24 24"
          >
            <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
            <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path>
          </svg>
          <span v-else>🚀</span>
          <span>{{ loading ? '正在回测中…' : '点击开始回测' }}</span>
        </button>
      </div>
    </div>

    <!-- 错误横幅展示（带重试按钮，绝不出现未解析的 JSON 乱码） -->
    <div
      v-if="error"
      class="rounded-xl border border-rose-500/40 bg-rose-950/20 p-4 text-xs text-rose-300 flex items-center justify-between"
    >
      <div class="flex items-center gap-2">
        <span class="text-base">⚠️</span>
        <span>{{ error }}</span>
      </div>
      <button
        type="button"
        class="rounded bg-rose-500/20 px-3 py-1 font-bold text-rose-200 hover:bg-rose-500/30 transition"
        @click="fetchReport(timeframe)"
      >
        重新尝试
      </button>
    </div>

    <!-- 加载中占位 -->
    <div v-if="loading && !report" class="card p-10 text-center text-ui-text-3">
      <div class="inline-block h-7 w-7 animate-spin rounded-full border-2 border-accent border-t-transparent mb-3" />
      <p class="text-xs">正在执行全量跌停次日买入模拟计算，构建 D1~D5 时序曲线…</p>
    </div>

    <div v-else-if="report" class="space-y-5">
      <!-- 2. 主回测图表：D1~D5 走势曲线图 (核心用户需求) -->
      <div class="card p-4 sm:p-5 space-y-4 border border-ui-hairline">
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-ui-hairline pb-3">
          <div>
            <div class="flex items-center gap-2">
              <span class="rounded bg-emerald-500/20 px-2 py-0.5 text-xs font-bold text-emerald-300 border border-emerald-500/40">时间序列</span>
              <h3 class="text-sm sm:text-base font-bold text-ui-text">
                每天跌停标的次日买入 · D1 ~ D5 累计收益走势曲线
              </h3>
            </div>
            <p class="mt-0.5 text-xs text-ui-text-3 font-mono">
              回测周期: {{ report.timeframe_label }} ({{ report.start_date }} ~ {{ report.end_date }}) · 跌停买入总信号数: <b class="text-emerald-400">{{ report.total_signals }}</b> 只 · 产生交易日: <b class="text-ui-text">{{ report.daily_curves?.dates?.length ?? 0 }}</b> 天
            </p>
          </div>

          <div class="flex items-center gap-2 text-xs font-mono">
            <span class="inline-flex items-center gap-1 text-[#38bdf8] font-bold">● D1(持1天)</span>
            <span class="inline-flex items-center gap-1 text-[#34d399] font-bold">● D2(持2天)</span>
            <span class="inline-flex items-center gap-1 text-[#fbbf24] font-bold">● D3(持3天)</span>
            <span class="inline-flex items-center gap-1 text-[#fb923c] font-bold">● D4(持4天)</span>
            <span class="inline-flex items-center gap-1 text-[#f43f5e] font-bold">● D5(持5天)</span>
          </div>
        </div>

        <!-- 曲线图容器 -->
        <div class="h-80 sm:h-96 w-full">
          <div ref="curveChartEl" class="h-full w-full" />
        </div>

        <div class="flex flex-wrap items-center justify-between gap-2 border-t border-ui-hairline/60 pt-3 text-[11px] text-ui-text-3">
          <p>
            ※ 红色虚线为 0% 保本基准线。鼠标悬浮可查看具体交易日买入的跌停股票数、抽样名称及各持仓天数的累计收益率和单笔收益。
          </p>
          <button
            type="button"
            class="text-accent hover:underline inline-flex items-center gap-1 font-mono"
            @click="showDailyDetails = !showDailyDetails"
          >
            <span>{{ showDailyDetails ? '收起每日买入流水 ▲' : '展开每日买入流水明细 ▼' }}</span>
          </button>
        </div>

        <!-- 折叠抽屉：每日买入明细流水表 -->
        <div v-show="showDailyDetails" class="border border-ui-hairline rounded-xl overflow-hidden mt-2">
          <div class="bg-ui-surface-2/60 px-3 py-2 text-xs font-bold text-ui-text flex items-center justify-between">
            <span>该周期内每日跌停买入流水 (共 {{ report.daily_curves?.daily_details?.length ?? 0 }} 个交易日)</span>
            <span class="text-[11px] text-ui-text-3 font-normal">次日开盘价买入口径</span>
          </div>
          <div class="max-h-64 overflow-y-auto">
            <table class="w-full text-left text-xs font-mono">
              <thead class="bg-ui-surface-2 text-ui-text-3 border-b border-ui-hairline sticky top-0">
                <tr>
                  <th class="p-2">买入日期</th>
                  <th class="p-2 text-right">买入数量</th>
                  <th class="p-2">抽样股票</th>
                  <th class="p-2 text-right text-[#38bdf8]">D1日均</th>
                  <th class="p-2 text-right text-[#34d399]">D2日均</th>
                  <th class="p-2 text-right text-[#fbbf24]">D3日均</th>
                  <th class="p-2 text-right text-[#fb923c]">D4日均</th>
                  <th class="p-2 text-right text-[#f43f5e]">D5日均</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-ui-hairline/60">
                <tr
                  v-for="d in (report.daily_curves?.daily_details || [])"
                  :key="d.date"
                  class="hover:bg-ui-fill-hover"
                >
                  <td class="p-2 text-ui-text-2">{{ d.date }}</td>
                  <td class="p-2 text-right font-bold text-ui-text">{{ d.stock_count ?? d.buy_count ?? 0 }}只</td>
                  <td class="p-2 text-ui-text-3 truncate max-w-[180px]">{{ (d.sample_stocks || d.sample_names || []).join('、') }}</td>
                  <td class="p-2 text-right" :class="((d.mean_d1 ?? d.d1_ret) ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                    {{ (d.mean_d1 ?? d.d1_ret) != null ? `${(d.mean_d1 ?? d.d1_ret)! > 0 ? '+' : ''}${(d.mean_d1 ?? d.d1_ret)!.toFixed(2)}%` : '—' }}
                  </td>
                  <td class="p-2 text-right" :class="((d.mean_d2 ?? d.d2_ret) ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                    {{ (d.mean_d2 ?? d.d2_ret) != null ? `${(d.mean_d2 ?? d.d2_ret)! > 0 ? '+' : ''}${(d.mean_d2 ?? d.d2_ret)!.toFixed(2)}%` : '—' }}
                  </td>
                  <td class="p-2 text-right" :class="((d.mean_d3 ?? d.d3_ret) ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                    {{ (d.mean_d3 ?? d.d3_ret) != null ? `${(d.mean_d3 ?? d.d3_ret)! > 0 ? '+' : ''}${(d.mean_d3 ?? d.d3_ret)!.toFixed(2)}%` : '—' }}
                  </td>
                  <td class="p-2 text-right" :class="((d.mean_d4 ?? d.d4_ret) ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                    {{ (d.mean_d4 ?? d.d4_ret) != null ? `${(d.mean_d4 ?? d.d4_ret)! > 0 ? '+' : ''}${(d.mean_d4 ?? d.d4_ret)!.toFixed(2)}%` : '—' }}
                  </td>
                  <td class="p-2 text-right" :class="((d.mean_d5 ?? d.d5_ret) ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                    {{ (d.mean_d5 ?? d.d5_ret) != null ? `${(d.mean_d5 ?? d.d5_ret)! > 0 ? '+' : ''}${(d.mean_d5 ?? d.d5_ret)!.toFixed(2)}%` : '—' }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 3. D1 ~ D5 核心指标五栏对比看板 -->
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        <div
          v-for="item in [
            { key: 'd1', label: 'D1 (持有1天)', color: '#38bdf8', bg: 'bg-sky-500/10 border-sky-500/30' },
            { key: 'd2', label: 'D2 (持有2天)', color: '#34d399', bg: 'bg-emerald-500/10 border-emerald-500/30' },
            { key: 'd3', label: 'D3 (持有3天)', color: '#fbbf24', bg: 'bg-amber-500/10 border-amber-500/30' },
            { key: 'd4', label: 'D4 (持有4天)', color: '#fb923c', bg: 'bg-orange-500/10 border-orange-500/30' },
            { key: 'd5', label: 'D5 (持有5天)', color: '#f43f5e', bg: 'bg-rose-500/10 border-rose-500/30' },
          ]"
          :key="item.key"
          class="rounded-xl border p-3 space-y-2"
          :class="item.bg"
        >
          <div class="flex items-center justify-between text-xs">
            <span class="font-bold" :style="{ color: item.color }">{{ item.label }}</span>
            <span class="text-[10px] text-ui-text-3 font-mono">{{ report.holding_metrics[item.key]?.count ?? 0 }}次</span>
          </div>

          <div>
            <div class="text-[10px] text-ui-text-3">最终累计曲线收益</div>
            <div
              class="text-lg font-black font-mono tracking-tight"
              :class="
                (curveMode === 'compound'
                  ? (report.daily_curves?.summary?.[item.key]?.total_return_pct ?? report.daily_curves?.summary?.[item.key]?.compound_cum_ret_pct ?? 0)
                  : (report.daily_curves?.summary?.[item.key]?.additive_return_pct ?? report.daily_curves?.summary?.[item.key]?.cum_ret_pct ?? 0)) >= 0
                  ? 'text-red-400'
                  : 'text-emerald-400'
              "
            >
              {{
                curveMode === 'compound'
                  ? ((report.daily_curves?.summary?.[item.key]?.total_return_pct ?? report.daily_curves?.summary?.[item.key]?.compound_cum_ret_pct) != null
                      ? `${(report.daily_curves!.summary[item.key].total_return_pct ?? report.daily_curves!.summary[item.key].compound_cum_ret_pct!) > 0 ? '+' : ''}${(report.daily_curves!.summary[item.key].total_return_pct ?? report.daily_curves!.summary[item.key].compound_cum_ret_pct!)}%`
                      : '—')
                  : ((report.daily_curves?.summary?.[item.key]?.additive_return_pct ?? report.daily_curves?.summary?.[item.key]?.cum_ret_pct) != null
                      ? `${(report.daily_curves!.summary[item.key].additive_return_pct ?? report.daily_curves!.summary[item.key].cum_ret_pct!) > 0 ? '+' : ''}${(report.daily_curves!.summary[item.key].additive_return_pct ?? report.daily_curves!.summary[item.key].cum_ret_pct!)}%`
                      : '—')
              }}
            </div>
          </div>

          <div class="grid grid-cols-2 gap-1 text-[11px] font-mono border-t border-ui-hairline/60 pt-2 text-ui-text-3">
            <div>胜率: <b class="text-yellow-400">{{ report.holding_metrics[item.key]?.win_rate_pct ?? '—' }}%</b></div>
            <div>均收益: <b :class="(report.holding_metrics[item.key]?.mean_ret_pct ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">{{ (report.holding_metrics[item.key]?.mean_ret_pct ?? 0) > 0 ? '+' : '' }}{{ report.holding_metrics[item.key]?.mean_ret_pct ?? '—' }}%</b></div>
            <div>盈亏比: <b class="text-ui-text">{{ report.holding_metrics[item.key]?.profit_factor ?? '—' }}</b></div>
            <div>最大亏损: <b class="text-emerald-400">{{ report.holding_metrics[item.key]?.max_loss_pct ?? '—' }}%</b></div>
          </div>
        </div>
      </div>

      <!-- 4. 量化趋势诊断结论卡（重点解答用户：持仓1-5日，现在的趋势是不是更好？） -->
      <div
        class="card rounded-2xl p-5 border shadow-sm relative overflow-hidden"
        :class="
          report.trend_verdict.verdict_key === 'deteriorating'
            ? 'border-red-500/50 bg-gradient-to-br from-red-950/30 via-ui-surface-2 to-ui-surface text-ui-text'
            : (report.trend_verdict.verdict_key === 'improving'
                ? 'border-emerald-500/50 bg-gradient-to-br from-emerald-950/30 via-ui-surface-2 to-ui-surface text-ui-text'
                : 'border-amber-500/50 bg-gradient-to-br from-amber-950/30 via-ui-surface-2 to-ui-surface text-ui-text')
        "
      >
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-ui-hairline/60 pb-3">
          <div class="flex items-center gap-2.5">
            <span
              class="px-2.5 py-1 rounded-md text-xs font-black tracking-wide uppercase"
              :class="
                report.trend_verdict.verdict_key === 'deteriorating'
                  ? 'bg-red-500 text-white animate-pulse'
                  : 'bg-emerald-500 text-white'
              "
            >
              {{ report.trend_verdict.verdict_badge }}
            </span>
            <span class="text-xs text-ui-text-3 font-mono">
              量化判定: 当前持仓 1~5 日 <b class="text-rose-400">越来越差</b> · 严禁死扛格局
            </span>
          </div>

          <div class="flex items-center gap-2 text-xs">
            <span class="text-ui-text-3">操盘最优建议：</span>
            <span class="rounded bg-ui-page px-2.5 py-1 font-bold text-accent border border-ui-hairline">
              {{ report.trend_verdict.optimal_holding_recommendation }}
            </span>
          </div>
        </div>

        <div class="mt-3.5 space-y-3">
          <h3 class="text-base sm:text-lg font-black text-ui-text flex items-center gap-2">
            <span>{{ report.trend_verdict.headline }}</span>
          </h3>

          <!-- 诊断关键四条事实依据 -->
          <div class="grid gap-2 text-xs leading-relaxed sm:grid-cols-2">
            <div
              v-for="(bullet, idx) in report.trend_verdict.analysis_bullets"
              :key="idx"
              class="rounded-xl border border-ui-hairline/80 bg-ui-surface/60 p-3 text-ui-text-2"
            >
              <p>{{ bullet }}</p>
            </div>
          </div>
        </div>
      </div>

      <!-- 5. 辅助双图：持仓阶梯柱状图 & 策略37触发清单 -->
      <div class="grid gap-5 lg:grid-cols-2">
        <!-- 持有期收益率阶梯柱状图 -->
        <div class="card p-4 sm:p-5 space-y-3 border border-ui-hairline">
          <div class="flex items-center justify-between border-b border-ui-hairline pb-3">
            <div>
              <div class="flex items-center gap-2">
                <span class="rounded bg-accent/20 px-2 py-0.5 text-xs font-bold text-accent">阶梯对比</span>
                <h3 class="text-sm font-bold text-ui-text">D1~D5 平均收益率与胜率阶梯</h3>
              </div>
              <p class="mt-0.5 text-[11px] text-ui-text-3">直观对比持仓天数增加对收益率与胜率的侵蚀</p>
            </div>
            <span class="text-[11px] font-mono text-ui-text-3">红涨/绿跌</span>
          </div>

          <div class="h-64 w-full">
            <div ref="holdingBarChartEl" class="h-full w-full" />
          </div>
        </div>

        <!-- 阶段对比矩阵 -->
        <div class="card p-4 sm:p-5 space-y-3 border border-ui-hairline overflow-hidden">
          <div class="flex items-center justify-between border-b border-ui-hairline pb-3">
            <div>
              <div class="flex items-center gap-2">
                <span class="rounded bg-purple-500/20 px-2 py-0.5 text-xs font-bold text-purple-300">多周期矩阵</span>
                <h3 class="text-sm font-bold text-ui-text">各历史阶段跌停标的次日表现对照</h3>
              </div>
              <p class="mt-0.5 text-[11px] text-ui-text-3">横向对比近1周、近1月、近半年与全周期</p>
            </div>
          </div>

          <div class="overflow-x-auto">
            <table class="w-full text-left text-xs font-mono">
              <thead class="bg-ui-surface-2 text-ui-text-3 border-b border-ui-hairline">
                <tr>
                  <th class="p-2">周期阶段</th>
                  <th class="p-2 text-right">笔数</th>
                  <th class="p-2 text-right">D1胜率</th>
                  <th class="p-2 text-right">D1均益</th>
                  <th class="p-2 text-right text-accent font-bold">D5均益</th>
                  <th class="p-2 text-center">趋势判定</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-ui-hairline/60">
                <tr
                  v-for="p in report.phase_comparisons"
                  :key="p.phase"
                  class="hover:bg-ui-fill-hover"
                  :class="p.phase.includes('1个月') || p.phase.includes('半年') ? 'bg-ui-surface-2/30 font-semibold' : ''"
                >
                  <td class="p-2 font-sans font-medium text-ui-text">{{ p.phase }}</td>
                  <td class="p-2 text-right text-ui-text-2">{{ p.count }}</td>
                  <td class="p-2 text-right" :class="p.d1_win_rate >= 50 ? 'text-yellow-400 font-bold' : 'text-ui-text-2'">
                    {{ p.d1_win_rate }}%
                  </td>
                  <td class="p-2 text-right" :class="p.d1_mean_ret >= 0 ? 'text-red-400' : 'text-emerald-400'">
                    {{ p.d1_mean_ret > 0 ? '+' : '' }}{{ p.d1_mean_ret }}%
                  </td>
                  <td class="p-2 text-right font-bold" :class="p.d5_mean_ret >= 0 ? 'text-red-400' : 'text-emerald-400'">
                    {{ p.d5_mean_ret > 0 ? '+' : '' }}{{ p.d5_mean_ret }}%
                  </td>
                  <td class="p-2 text-center">
                    <span
                      class="rounded px-1.5 py-0.5 text-[10px] font-bold"
                      :class="
                        p.d5_mean_ret > p.d1_mean_ret && p.d5_mean_ret > 0
                          ? 'bg-red-500/20 text-red-400'
                          : 'bg-emerald-500/20 text-emerald-400'
                      "
                    >
                      {{ p.d5_mean_ret > p.d1_mean_ret && p.d5_mean_ret > 0 ? '越持越赚' : '越持越亏' }}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>

    <!-- 6. 单股历史跌停与策略37回测弹窗 (Modal) -->
    <div
      v-if="showStockModal"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
      @click.self="showStockModal = false"
    >
      <div class="card max-w-2xl w-full max-h-[85vh] flex flex-col p-5 shadow-2xl border border-ui-hairline">
        <div class="flex items-center justify-between border-b border-ui-hairline pb-3">
          <div class="flex items-center gap-2">
            <span class="rounded bg-accent/20 px-2 py-0.5 text-xs font-bold text-accent">单股深度回测</span>
            <h3 class="text-base font-bold text-ui-text">
              {{ singleStockReport?.name || '标的' }} ({{ singleStockReport?.code }}) 历史跌停走势复盘
            </h3>
          </div>
          <button
            type="button"
            class="rounded-lg p-1 text-ui-text-3 hover:text-ui-text hover:bg-ui-surface-2"
            @click="showStockModal = false"
          >
            ✕
          </button>
        </div>

        <div v-if="singleStockLoading" class="p-8 text-center text-ui-text-3 text-xs">
          <div class="inline-block h-6 w-6 animate-spin rounded-full border-2 border-accent border-t-transparent mb-2" />
          <p>正在拉取并解析该标的历史跌停与次日买入走势…</p>
        </div>

        <div v-else-if="singleStockError" class="p-6 text-center text-red-400 text-xs">
          {{ singleStockError }}
        </div>

        <div v-else-if="singleStockReport" class="flex-1 overflow-y-auto space-y-4 pt-3">
          <!-- 缠论策略37命中判定 -->
          <div
            class="rounded-xl border p-3 text-xs"
            :class="
              singleStockReport.strategy37_check?.matched
                ? 'border-red-500/40 bg-red-950/20 text-red-200'
                : 'border-ui-hairline bg-ui-surface-2/40 text-ui-text-2'
            "
          >
            <div class="flex items-center justify-between">
              <span class="font-bold flex items-center gap-1.5">
                <span v-if="singleStockReport.strategy37_check?.matched">🔥</span>
                <span>当前策略37缠论检验状态：</span>
              </span>
              <span
                class="rounded px-2 py-0.5 font-bold font-mono"
                :class="
                  singleStockReport.strategy37_check?.matched
                    ? 'bg-red-500 text-white'
                    : 'bg-ui-surface text-ui-text-3 border border-ui-hairline'
                "
              >
                {{ singleStockReport.strategy37_check?.matched ? '命中：日线中枢脱离背驰' : '未触发背驰条件' }}
              </span>
            </div>
            <p v-if="singleStockReport.strategy37_check?.matched" class="mt-1 text-[11px] opacity-90">
              中枢ZD: {{ singleStockReport.strategy37_check.zs_zd }} · 中枢ZG: {{ singleStockReport.strategy37_check.zs_zg }} · 脱离中枢: {{ singleStockReport.strategy37_check.delta_days }}天
            </p>
          </div>

          <!-- 历史跌停次数与各期统计 -->
          <div class="grid grid-cols-5 gap-2 text-center font-mono text-xs">
            <div v-for="d in ['d1', 'd2', 'd3', 'd4', 'd5']" :key="d" class="rounded-lg bg-ui-page p-2 border border-ui-hairline">
              <div class="text-[10px] text-ui-text-3 uppercase font-bold">{{ d }} 次日后</div>
              <div :class="(singleStockReport.metrics[d]?.mean_ret_pct ?? 0) >= 0 ? 'text-red-400 font-bold' : 'text-emerald-400 font-bold'">
                {{ (singleStockReport.metrics[d]?.mean_ret_pct ?? 0) > 0 ? '+' : '' }}{{ singleStockReport.metrics[d]?.mean_ret_pct ?? 0 }}%
              </div>
              <div class="text-[10px] text-yellow-400">胜率 {{ singleStockReport.metrics[d]?.win_rate_pct ?? 0 }}%</div>
            </div>
          </div>

          <!-- 历史每次跌停记录列表 -->
          <div>
            <div class="flex items-center justify-between text-xs text-ui-text-3 mb-2">
              <span>历史共发生跌停/触及跌停：<b>{{ singleStockReport.total_limit_downs }}</b> 次</span>
              <span>次日开盘买入口径</span>
            </div>
            <div class="max-h-56 overflow-y-auto border border-ui-hairline rounded-lg">
              <table class="w-full text-left text-xs font-mono">
                <thead class="bg-ui-surface-2 text-ui-text-3 border-b border-ui-hairline sticky top-0">
                  <tr>
                    <th class="p-2">跌停日期</th>
                    <th class="p-2">收盘状态</th>
                    <th class="p-2 text-right">买入价</th>
                    <th class="p-2 text-right">D1</th>
                    <th class="p-2 text-right">D3</th>
                    <th class="p-2 text-right">D5</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-ui-hairline/60">
                  <tr v-for="ev in singleStockReport.events" :key="ev.date" class="hover:bg-ui-fill-hover">
                    <td class="p-2 text-ui-text-2">{{ ev.date }}</td>
                    <td class="p-2">
                      <span
                        class="rounded px-1.5 py-0.5 text-[10px]"
                        :class="ev.is_open_board ? 'bg-amber-500/20 text-amber-300' : 'bg-emerald-500/20 text-emerald-300'"
                      >
                        {{ ev.is_open_board ? '撬板开板' : '封死跌停' }}
                      </span>
                    </td>
                    <td class="p-2 text-right">{{ fmtNum(ev.buy_price, 2) }}</td>
                    <td class="p-2 text-right" :class="(ev.ret_d1 ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                      {{ ev.ret_d1 != null ? `${ev.ret_d1 > 0 ? '+' : ''}${ev.ret_d1}%` : '—' }}
                    </td>
                    <td class="p-2 text-right" :class="(ev.ret_d3 ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                      {{ ev.ret_d3 != null ? `${ev.ret_d3 > 0 ? '+' : ''}${ev.ret_d3}%` : '—' }}
                    </td>
                    <td class="p-2 text-right font-bold" :class="(ev.ret_d5 ?? 0) >= 0 ? 'text-red-400' : 'text-emerald-400'">
                      {{ ev.ret_d5 != null ? `${ev.ret_d5 > 0 ? '+' : ''}${ev.ret_d5}%` : '—' }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div class="mt-4 pt-3 border-t border-ui-hairline flex justify-end">
          <button type="button" class="btn" @click="showStockModal = false">
            关闭
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
