<script setup lang="ts">
import * as echarts from 'echarts'

interface HolderItem {
  rank: number
  name: string
  shares: number
  shares_yi: number
  ratio_pct: number
  is_national_team: boolean
}

interface DailyPoint {
  date: string
  shares: number | null
  shares_yi: number | null
  nav: number | null
  nav_change_pct: number | null
  scale: number | null
  scale_yi: number | null
  share_change_yi: number | null
  net_inflow_yi: number | null
}

interface CyrjgItem {
  date: string
  inst_ratio_pct: number | null
  personal_ratio_pct: number | null
  internal_ratio_pct: number | null
  total_shares_yi: number | null
}

interface GmbdItem {
  date: string
  purchase_yi: number | null
  redemption_yi: number | null
  end_shares_yi: number | null
  end_asset_yi: number | null
  asset_change_pct: number | null
}

interface NationalTeamEtfRow {
  code: string
  name: string
  index_name: string
  exchange: string
  price: number | null
  change_pct: number | null
  nav: number | null
  premium_pct: number | null
  amount_yi: number | null
  turnover_pct: number | null
  latest_date: string
  shares_yi: number | null
  scale_yi: number | null
  est_inst_scale_yi: number
  daily_share_change_yi: number | null
  daily_inflow_yi: number | null
  share_change_5d_yi: number | null
  inflow_5d_yi: number | null
  share_change_20d_yi: number | null
  inflow_20d_yi: number | null
  inst_ratio_pct: number | null
  personal_ratio_pct: number | null
  internal_ratio_pct: number | null
  cyrjg_date: string | null
  cyrjg_history: CyrjgItem[]
  gmbd_history: GmbdItem[]
  huijin_shares_yi: number
  huijin_ratio_pct: number
  huijin_delta_yi: number | null
  prev_huijin_shares_yi: number | null
  prev_huijin_ratio_pct: number | null
  annual_report_title: string | null
  annual_report_date: string | null
  annual_report_year: string | null
  prev_annual_report_year: string | null
  top10_holders: HolderItem[]
  prev_top10_holders: HolderItem[]
  daily_series: DailyPoint[]
}

interface IndexSummaryItem {
  index_name: string
  etf_count: number
  scale_yi: number
  est_inst_scale_yi: number
  daily_inflow_yi: number
  inflow_5d_yi: number
  inflow_20d_yi: number
}

interface NationalTeamPayload {
  updated_at: string
  latest_trade_date: string
  summary: {
    etf_count: number
    total_scale_yi: number
    total_inst_scale_yi: number
    total_daily_inflow_yi: number
    total_daily_share_change_yi: number
    total_5d_inflow_yi: number
    total_20d_inflow_yi: number
    annual_huijin_shares_yi: number
    huijin_avg_ratio_pct: number
    huijin_etf_count: number
  }
  by_index: IndexSummaryItem[]
  etfs: NationalTeamEtfRow[]
  sources: Array<{ name: string; channel: string }>
}

const router = useRouter()

const payload = ref<NationalTeamPayload | null>(null)
const loading = ref(false)
const errorMsg = ref('')
const indexFilter = ref<string>('全部')
const selectedCode = ref<string>('510300')
const chartMetric = ref<'scale' | 'shares' | 'inflow'>('scale')
const chartWindow = ref<'all' | '1y' | '6m' | '80d'>('all')
const overlayShares = ref<boolean>(true)
const sortDesc = ref<boolean>(true)
const tablePage = ref<number>(1)
const tablePageSize = ref<number>(20)
const holderReportMode = ref<'latest' | 'prev'>('latest')

const chartEl = ref<HTMLElement | null>(null)
let chartInst: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null

const indexOptions = computed(() => {
  const base = ['全部']
  const list = payload.value?.by_index?.map((item) => item.index_name) || []
  return [...base, ...list]
})

const filteredEtfs = computed(() => {
  const list = payload.value?.etfs || []
  if (indexFilter.value === '全部') return list
  return list.filter((e) => e.index_name === indexFilter.value)
})

const selectedEtf = computed<NationalTeamEtfRow | null>(() => {
  const list = payload.value?.etfs || []
  if (!list.length) return null
  return list.find((e) => e.code === selectedCode.value) || filteredEtfs.value[0] || list[0]
})

const visibleDailySeries = computed(() => {
  const list = selectedEtf.value?.daily_series || []
  if (chartWindow.value === '80d') return list.slice(-80)
  if (chartWindow.value === '6m') return list.slice(-126)
  if (chartWindow.value === '1y') return list.slice(-250)
  return list
})

const sortedDailySeries = computed(() => {
  const list = visibleDailySeries.value
  return sortDesc.value ? [...list].reverse() : list
})

const totalTablePages = computed(() =>
  Math.max(1, Math.ceil(sortedDailySeries.value.length / tablePageSize.value)),
)

const pagedDailySeries = computed(() => {
  const page = Math.min(Math.max(1, tablePage.value), totalTablePages.value)
  const start = (page - 1) * tablePageSize.value
  return sortedDailySeries.value.slice(start, start + tablePageSize.value)
})

function exportDailyCsv() {
  if (!selectedEtf.value) return
  const etf = selectedEtf.value
  const headers = ['日期', '流通规模(元)', '流通规模(亿元)', '基金总份额(亿份)', '单日份额变化(亿份)', '估算净流入(亿元)', '单位净值', '净值涨跌幅(%)']
  const rows = sortedDailySeries.value.map((r) => [
    r.date,
    r.scale != null ? r.scale.toFixed(2) : '',
    r.scale_yi != null ? r.scale_yi.toFixed(2) : '',
    r.shares_yi != null ? r.shares_yi.toFixed(2) : '',
    r.share_change_yi != null ? r.share_change_yi.toFixed(2) : '',
    r.net_inflow_yi != null ? r.net_inflow_yi.toFixed(2) : '',
    r.nav != null ? r.nav.toFixed(4) : '',
    r.nav_change_pct != null ? r.nav_change_pct.toFixed(2) : '',
  ])
  const csv = '\uFEFF' + [headers, ...rows].map((r) => r.join(',')).join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${etf.code}_${etf.name}_流通规模明细.csv`
  a.click()
  URL.revokeObjectURL(url)
}

const activeHolders = computed(() => {
  const etf = selectedEtf.value
  if (!etf) return []
  if (holderReportMode.value === 'prev' && etf.prev_top10_holders?.length) {
    return etf.prev_top10_holders
  }
  return etf.top10_holders || []
})

function fmtSigned(val: number | null | undefined, digits = 2, suffix = ''): string {
  if (val == null || !Number.isFinite(val)) return '—'
  const sign = val > 0 ? '+' : ''
  return `${sign}${val.toFixed(digits)}${suffix}`
}

function fmtNum(val: number | null | undefined, digits = 2, suffix = ''): string {
  if (val == null || !Number.isFinite(val)) return '—'
  return `${val.toFixed(digits)}${suffix}`
}

function fmtYuan(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val)) return '—'
  return val.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function colorCls(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val) || val === 0) return 'text-ui-text-2'
  return val > 0 ? 'text-ui-danger' : 'text-emerald-400'
}

function jumpToChan(etf: NationalTeamEtfRow) {
  const prefix = etf.exchange === 'SZ' ? 'sz' : 'sh'
  void router.push({ path: '/', query: { tab: 'strategy2', symbol: `${prefix}${etf.code}` } })
}

function renderScaleChart() {
  if (!chartEl.value || !selectedEtf.value) return
  if (!chartInst) {
    chartInst = echarts.init(chartEl.value)
  }
  const series = visibleDailySeries.value
  const dates = series.map((d) => d.date)
  const metric = chartMetric.value

  // In 'scale' mode, display in Millions (M, e.g. 221,341M) on right axis starting at 0, matching terminal chart
  const values = series.map((d) => {
    if (metric === 'shares') return d.shares_yi
    if (metric === 'inflow') return d.net_inflow_yi
    return d.scale != null ? Math.round(d.scale / 1e6) : null
  })
  const shareOverlayValues = series.map((d) => d.shares_yi)
  const showOverlay = metric === 'scale' && overlayShares.value

  const seriesName =
    metric === 'shares'
      ? '基金总份额(亿份)'
      : metric === 'inflow'
        ? '单日净流入(亿元)'
        : '流通规模计算值'

  const yAxes: echarts.YAXisComponentOption[] = [
    {
      type: 'value',
      position: 'right',
      min: metric === 'inflow' ? undefined : 0,
      name: metric === 'scale' ? '流通规模计算值(元)' : metric === 'shares' ? '基金份额(亿份)' : '净流入(亿元)',
      nameLocation: 'middle',
      nameGap: metric === 'scale' ? 68 : 48,
      nameTextStyle: { color: '#9ca3af', fontSize: 11 },
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: '#9ca3af',
        fontSize: 11,
        formatter: (v: number) => {
          if (metric === 'scale') return v === 0 ? '0' : `${Math.round(v).toLocaleString('en-US')}M`
          if (metric === 'shares') return `${v.toFixed(0)}亿份`
          return `${v.toFixed(0)}亿`
        },
      },
      splitLine: { lineStyle: { color: '#1f2937' } },
    },
  ]

  if (showOverlay) {
    yAxes.push({
      type: 'value',
      position: 'left',
      min: 0,
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: {
        color: '#94a3b8',
        fontSize: 10,
        formatter: (v: number) => `${v.toFixed(0)}亿份`,
      },
    })
  }

  const seriesList: echarts.SeriesOption[] =
    metric === 'inflow'
      ? [
          {
            name: seriesName,
            type: 'bar',
            yAxisIndex: 0,
            barMaxWidth: 12,
            data: values.map((v) => ({
              value: v,
              itemStyle: { color: (v ?? 0) >= 0 ? '#ef4444' : '#10b981' },
            })),
          },
        ]
      : [
          {
            name: seriesName,
            type: 'line',
            yAxisIndex: 0,
            data: values,
            smooth: false,
            showSymbol: false,
            lineStyle: {
              width: 1.8,
              color: metric === 'shares' ? '#38bdf8' : '#fb923c',
            },
            areaStyle: {
              color:
                metric === 'shares'
                  ? new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                      { offset: 0, color: 'rgba(56, 189, 248, 0.50)' },
                      { offset: 1, color: 'rgba(56, 189, 248, 0.08)' },
                    ])
                  : new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                      { offset: 0, color: 'rgba(249, 115, 22, 0.85)' },
                      { offset: 1, color: 'rgba(249, 115, 22, 0.45)' },
                    ]),
            },
          },
        ]

  if (showOverlay) {
    seriesList.push({
      name: '基金总份额(亿份)',
      type: 'line',
      yAxisIndex: 1,
      data: shareOverlayValues,
      smooth: false,
      showSymbol: false,
      lineStyle: { width: 1.3, color: '#e2e8f0' },
    })
  }

  const option: echarts.EChartsOption = {
    backgroundColor: 'transparent',
    animation: false,
    legend: {
      bottom: 38,
      left: 16,
      textStyle: { color: '#cbd5e1', fontSize: 11 },
      itemWidth: 16,
      itemHeight: 8,
    },
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: {
        type: 'cross',
        lineStyle: { color: '#9ca3af', width: 1, type: 'dashed' },
        crossStyle: { color: '#6b7280', width: 1, type: 'dashed' },
        label: {
          show: true,
          backgroundColor: '#1f2937',
          borderColor: '#4b5563',
          borderWidth: 1,
          color: '#f9fafb',
          fontSize: 11,
        },
      },
      backgroundColor: 'rgba(17, 24, 39, 0.96)',
      borderColor: '#374151',
      textStyle: { color: '#f3f4f6', fontSize: 12 },
      formatter: (params: any) => {
        const p = Array.isArray(params) ? params[0] : params
        const idx = p?.dataIndex ?? -1
        const row = series[idx]
        if (!row) return ''
        const inflowCol = (row.net_inflow_yi ?? 0) >= 0 ? '#ef4444' : '#10b981'
        return `
          <div class="font-bold border-b border-gray-700 pb-1 mb-1 text-accent">${row.date} · ${selectedEtf.value?.name}</div>
          <div class="space-y-0.5 text-xs">
            <div class="flex justify-between gap-4"><span>流通规模(元):</span><span class="font-mono font-bold text-amber-300">${fmtYuan(row.scale)}</span></div>
            <div class="flex justify-between gap-4"><span>流通规模(M/亿):</span><span class="font-mono text-white">${row.scale != null ? Math.round(row.scale / 1e6).toLocaleString('en-US') + 'M' : '—'} (${fmtNum(row.scale_yi, 2, ' 亿')})</span></div>
            <div class="flex justify-between gap-4"><span>基金总份额:</span><span class="font-mono text-white">${fmtNum(row.shares_yi, 2, ' 亿份')}</span></div>
            <div class="flex justify-between gap-4"><span>单位净值:</span><span class="font-mono text-gray-200">${fmtNum(row.nav, 4)} (${fmtSigned(row.nav_change_pct, 2, '%')})</span></div>
            <div class="flex justify-between gap-4"><span>单日净增减:</span><span class="font-mono font-semibold" style="color:${inflowCol}">${fmtSigned(row.share_change_yi, 2, ' 亿份')} / ${fmtSigned(row.net_inflow_yi, 2, ' 亿')}</span></div>
          </div>
        `
      },
    },
    grid: { left: showOverlay ? 58 : 22, right: metric === 'scale' ? 86 : 64, top: 20, bottom: 88 },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: metric === 'inflow',
      axisLine: { lineStyle: { color: '#4b5563' } },
      axisLabel: { color: '#9ca3af', fontSize: 10 },
      splitLine: { show: false },
    },
    yAxis: yAxes,
    dataZoom: [
      {
        type: 'inside',
        start: 0,
        end: 100,
        zoomOnMouseWheel: true,
        moveOnMouseMove: false,
        moveOnMouseWheel: false,
      },
      {
        type: 'slider',
        show: true,
        bottom: 8,
        height: 18,
        showDetail: true,
        textStyle: { color: '#9ca3af', fontSize: 10 },
        borderColor: '#374151',
        fillerColor: 'rgba(249, 115, 22, 0.22)',
        handleStyle: { color: '#f97316', borderColor: '#fed7aa' },
      },
    ],
    series: seriesList,
  }

  chartInst.setOption(option, true)
  if (chartEl.value.clientWidth > 0) {
    chartInst.resize()
  }
}

async function fetchPayload(forceRefresh = false) {
  loading.value = true
  errorMsg.value = ''
  try {
    const url = forceRefresh
      ? '/api/national-team/etf-holdings?refresh=1'
      : '/api/national-team/etf-holdings'
    const data = await $fetch<NationalTeamPayload>(url)
    payload.value = data
    if (data?.etfs?.length && !data.etfs.some((e) => e.code === selectedCode.value)) {
      selectedCode.value = data.etfs[0].code
    }
    await nextTick()
    renderScaleChart()
  } catch (err: any) {
    errorMsg.value = err?.data?.detail || err?.message || '国家队ETF持仓数据加载失败'
  } finally {
    loading.value = false
  }
}

function handleWindowResize() {
  if (chartEl.value && chartEl.value.clientWidth > 0) {
    chartInst?.resize()
  }
}

watch(chartEl, (el) => {
  resizeObserver?.disconnect()
  resizeObserver = null
  if (el) {
    resizeObserver = new ResizeObserver(() => {
      if (el.clientWidth > 0) {
        chartInst?.resize()
      }
    })
    resizeObserver.observe(el)
    if (el.clientWidth > 0) {
      nextTick(() => chartInst?.resize())
    }
  }
})

watch([selectedCode, chartMetric, chartWindow, overlayShares, () => payload.value], async () => {
  tablePage.value = 1
  await nextTick()
  renderScaleChart()
})

onMounted(() => {
  void fetchPayload(false)
  window.addEventListener('resize', handleWindowResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleWindowResize)
  resizeObserver?.disconnect()
  chartInst?.dispose()
  chartInst = null
})
</script>

<template>
  <div class="space-y-4">
    <!-- 顶部总览与数据渠道栏 -->
    <div class="card p-4">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-ui-hairline pb-3">
        <div>
          <div class="flex flex-wrap items-center gap-2">
            <h2 class="text-base font-bold text-ui-text">国家队宽基 ETF 持仓与日频资金追踪</h2>
            <span class="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-amber-300">
              官方定期报告 + 交易所日频份额
            </span>
          </div>
          <p class="mt-1 text-xs text-ui-text-3">
            追踪中央汇金重仓的 12 只核心宽基 ETF · 最新交易日 {{ payload?.latest_trade_date || '—' }} · 更新时间 {{ payload?.updated_at || '—' }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            class="btn btn-ghost text-xs"
            :disabled="loading"
            @click="fetchPayload(true)"
          >
            {{ loading ? '同步中…' : '刷新最新数据' }}
          </button>
        </div>
      </div>

      <div v-if="errorMsg" class="mt-3 rounded-lg border border-ui-danger/40 bg-ui-danger/10 p-3 text-xs text-ui-danger">
        {{ errorMsg }}
      </div>

      <!-- 5 项核心汇总 KPI -->
      <div v-if="payload" class="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <div class="rounded-xl border border-ui-hairline bg-ui-surface-2 p-3">
          <div class="text-[11px] text-ui-text-3">宽基池最新流通规模</div>
          <div class="mt-1 font-mono text-lg font-bold text-amber-300">
            ¥{{ fmtNum(payload.summary.total_scale_yi, 2, ' 亿') }}
          </div>
          <div class="mt-0.5 text-[11px] text-ui-text-3">
            共 {{ payload.summary.etf_count }} 只核心宽基 ETF
          </div>
        </div>

        <div class="rounded-xl border border-ui-hairline bg-ui-surface-2 p-3">
          <div class="text-[11px] text-ui-text-3">最新交易日净申赎流入</div>
          <div class="mt-1 font-mono text-lg font-bold" :class="colorCls(payload.summary.total_daily_inflow_yi)">
            {{ fmtSigned(payload.summary.total_daily_inflow_yi, 2, ' 亿') }}
          </div>
          <div class="mt-0.5 text-[11px] text-ui-text-3">
            份额变化 {{ fmtSigned(payload.summary.total_daily_share_change_yi, 2, ' 亿份') }}
          </div>
        </div>

        <div class="rounded-xl border border-ui-hairline bg-ui-surface-2 p-3">
          <div class="text-[11px] text-ui-text-3">近5日 / 近20日累计净流入</div>
          <div class="mt-1 font-mono text-sm font-bold">
            <span :class="colorCls(payload.summary.total_5d_inflow_yi)">{{ fmtSigned(payload.summary.total_5d_inflow_yi, 1, '亿') }}</span>
            <span class="mx-1 text-ui-text-3">/</span>
            <span :class="colorCls(payload.summary.total_20d_inflow_yi)">{{ fmtSigned(payload.summary.total_20d_inflow_yi, 1, '亿') }}</span>
          </div>
          <div class="mt-0.5 text-[11px] text-ui-text-3">交易所日频份额 × 当日净值测算</div>
        </div>

        <div class="rounded-xl border border-ui-hairline bg-ui-surface-2 p-3">
          <div class="text-[11px] text-ui-text-3">机构比例估算当前持仓市值</div>
          <div class="mt-1 font-mono text-lg font-bold text-sky-300">
            ¥{{ fmtNum(payload.summary.total_inst_scale_yi, 2, ' 亿') }}
          </div>
          <div class="mt-0.5 text-[11px] text-ui-text-3">按最新半年报机构占比 × 最新规模</div>
        </div>

        <div class="rounded-xl border border-ui-hairline bg-ui-surface-2 p-3">
          <div class="text-[11px] text-ui-text-3">年报汇金官方平均持仓占比</div>
          <div class="mt-1 font-mono text-lg font-bold text-ui-danger">
            {{ fmtNum(payload.summary.huijin_avg_ratio_pct, 2, '%') }}
          </div>
          <div class="mt-0.5 text-[11px] text-ui-text-3">
            {{ payload.summary.huijin_etf_count }}/{{ payload.summary.etf_count }} 只重仓 · {{ fmtNum(payload.summary.annual_huijin_shares_yi, 1, ' 亿份') }}
          </div>
        </div>
      </div>

      <!-- 宽基指数分组对比 & 筛选条 -->
      <div v-if="payload?.by_index?.length" class="mt-3 flex flex-wrap items-center gap-2">
        <button
          v-for="idx in indexOptions"
          :key="idx"
          type="button"
          class="rounded-lg border px-2.5 py-1 text-xs font-medium transition-all"
          :class="
            indexFilter === idx
              ? 'border-accent bg-accent/15 text-accent'
              : 'border-ui-hairline bg-ui-surface-2 text-ui-text-2 hover:text-ui-text'
          "
          @click="indexFilter = idx"
        >
          {{ idx }}
        </button>

        <div class="ml-auto flex flex-wrap gap-2 text-[11px] text-ui-text-3">
          <span
            v-for="b in payload.by_index"
            :key="b.index_name"
            class="rounded border border-ui-hairline bg-ui-surface-2 px-2 py-0.5 text-ui-text-2"
          >
            <span>{{ b.index_name }}: </span><strong class="font-mono text-ui-text">{{ fmtNum(b.scale_yi, 0, '亿') }}</strong>
            <span :class="colorCls(b.inflow_5d_yi)"> (5日 {{ fmtSigned(b.inflow_5d_yi, 1, '亿') }})</span>
          </span>
        </div>
      </div>
    </div>

    <!-- 重点宽基 ETF 全景明细表 -->
    <div v-if="payload" class="card overflow-hidden">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-ui-hairline px-4 py-2.5">
        <h3 class="text-sm font-semibold text-ui-text">
          国家队宽基 ETF 持仓总表
          <span class="ml-1.5 text-xs font-normal text-ui-text-3">点击任意行切换下方流通规模曲线与前十大持有人明细</span>
        </h3>
        <div class="flex flex-wrap gap-1.5 text-[11px] text-ui-text-2">
          <span v-for="src in payload.sources" :key="src.name" class="rounded bg-ui-surface-2 px-2 py-0.5 border border-ui-hairline text-ui-text-2">
            {{ src.name }}
          </span>
        </div>
      </div>

      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="bg-ui-surface-2 text-[11px] text-ui-text-3 border-b border-ui-hairline">
            <tr>
              <th class="px-3 py-2 font-medium">标的 / 指数</th>
              <th class="px-3 py-2 font-medium text-right">现价 / 涨跌</th>
              <th class="px-3 py-2 font-medium text-right">流通规模 / 总份额</th>
              <th class="px-3 py-2 font-medium text-right">单日份额变化 / 净流入</th>
              <th class="px-3 py-2 font-medium text-right">5日 / 20日净流入</th>
              <th class="px-3 py-2 font-medium">最新机构占比 ({{ payload.etfs[0]?.cyrjg_date || '半年报' }})</th>
              <th class="px-3 py-2 font-medium text-right">年报汇金占比 / 份额</th>
              <th class="px-3 py-2 font-medium text-right">换手 / 折溢价</th>
              <th class="px-3 py-2 font-medium text-center">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-ui-hairline">
            <tr
              v-for="etf in filteredEtfs"
              :key="etf.code"
              class="cursor-pointer transition-all"
              :class="
                selectedEtf?.code === etf.code
                  ? 'bg-amber-500/15 shadow-[inset_4px_0_0_0_#f59e0b]'
                  : 'hover:bg-ui-surface-2/80'
              "
              @click="selectedCode = etf.code"
            >
              <td class="px-3 py-2.5">
                <div class="flex items-center gap-1.5">
                  <span
                    class="inline-block h-2 w-2 rounded-full shrink-0 transition-colors"
                    :class="selectedEtf?.code === etf.code ? 'bg-amber-400 shadow-[0_0_6px_rgba(251,191,36,0.9)]' : 'bg-transparent'"
                  />
                  <span
                    class="font-mono font-bold"
                    :class="selectedEtf?.code === etf.code ? 'text-amber-300' : 'text-ui-text'"
                  >{{ etf.code }}</span>
                  <span
                    class="font-medium"
                    :class="selectedEtf?.code === etf.code ? 'text-amber-200 font-semibold' : 'text-ui-text'"
                  >{{ etf.name }}</span>
                  <span
                    v-if="selectedEtf?.code === etf.code"
                    class="rounded border border-amber-400/50 bg-amber-500/20 px-1.5 py-0 text-[10px] font-semibold text-amber-300"
                  >
                    已选中
                  </span>
                </div>
                <div class="mt-0.5 flex items-center gap-1.5 text-[11px] text-ui-text-3">
                  <span class="rounded bg-ui-surface-2 px-1.5 py-0.2 border border-ui-hairline text-ui-text-2">{{ etf.index_name }}</span>
                  <span>{{ etf.exchange }}</span>
                </div>
              </td>
              <td class="px-3 py-2.5 text-right font-mono">
                <div class="font-semibold text-ui-text">{{ fmtNum(etf.price, 3) }}</div>
                <div class="text-[11px]" :class="colorCls(etf.change_pct)">{{ fmtSigned(etf.change_pct, 2, '%') }}</div>
              </td>
              <td class="px-3 py-2.5 text-right font-mono">
                <div class="font-bold text-amber-300">{{ fmtNum(etf.scale_yi, 2, '亿') }}</div>
                <div class="text-[11px] text-ui-text-3">{{ fmtNum(etf.shares_yi, 2, '亿份') }}</div>
              </td>
              <td class="px-3 py-2.5 text-right font-mono">
                <div class="font-semibold" :class="colorCls(etf.daily_inflow_yi)">{{ fmtSigned(etf.daily_inflow_yi, 2, '亿') }}</div>
                <div class="text-[11px]" :class="colorCls(etf.daily_share_change_yi)">{{ fmtSigned(etf.daily_share_change_yi, 2, '亿份') }}</div>
              </td>
              <td class="px-3 py-2.5 text-right font-mono">
                <div :class="colorCls(etf.inflow_5d_yi)">{{ fmtSigned(etf.inflow_5d_yi, 1, '亿') }}</div>
                <div class="text-[11px]" :class="colorCls(etf.inflow_20d_yi)">{{ fmtSigned(etf.inflow_20d_yi, 1, '亿') }}</div>
              </td>
              <td class="px-3 py-2.5 min-w-[155px]">
                <div class="flex items-center justify-between text-[11px] font-mono">
                  <span class="font-semibold text-sky-300">机构 {{ fmtNum(etf.inst_ratio_pct, 2, '%') }}</span>
                  <span class="text-ui-text-3">个人 {{ fmtNum(etf.personal_ratio_pct, 1, '%') }}</span>
                </div>
                <div class="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-ui-surface-2 flex">
                  <div
                    class="h-full bg-sky-400"
                    :style="{ width: `${Math.min(100, Math.max(0, etf.inst_ratio_pct || 0))}%` }"
                  />
                  <div
                    class="h-full bg-amber-400/70"
                    :style="{ width: `${Math.min(100, Math.max(0, etf.internal_ratio_pct || 0))}%` }"
                  />
                </div>
              </td>
              <td class="px-3 py-2.5 text-right font-mono">
                <template v-if="etf.huijin_ratio_pct > 0">
                  <div class="font-bold text-ui-danger">{{ fmtNum(etf.huijin_ratio_pct, 2, '%') }}</div>
                  <div class="text-[11px] text-ui-text-3">
                    {{ fmtNum(etf.huijin_shares_yi, 1, '亿份') }}
                    <span v-if="etf.prev_huijin_ratio_pct != null"> (上期 {{ etf.prev_huijin_ratio_pct.toFixed(1) }}%)</span>
                  </div>
                </template>
                <span v-else class="text-[11px] text-ui-text-3">未入年报前十</span>
              </td>
              <td class="px-3 py-2.5 text-right font-mono">
                <div class="text-ui-text-2">{{ fmtNum(etf.turnover_pct, 2, '%') }}</div>
                <div class="text-[11px]" :class="colorCls(etf.premium_pct)">折溢 {{ fmtSigned(etf.premium_pct, 2, '%') }}</div>
              </td>
              <td class="px-3 py-2.5 text-center" @click.stop>
                <button
                  type="button"
                  class="rounded border border-accent/40 bg-accent/10 px-2 py-0.5 text-[11px] font-medium text-accent hover:bg-accent hover:text-white transition-colors"
                  @click="jumpToChan(etf)"
                >
                  缠论分析
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 单标的「流通规模计算值」长周期面积图 + 精确日频表格（复刻行情终端视图） -->
    <div v-if="selectedEtf" class="grid gap-4 lg:grid-cols-12">
      <!-- 全宽主卡：流通规模计算值面积图 + 下方明细表格 -->
      <div class="card overflow-hidden lg:col-span-12">
        <div class="flex flex-wrap items-center justify-between gap-2 border-b border-ui-hairline px-4 py-3">
          <div>
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-mono text-base font-bold text-amber-300">{{ selectedEtf.code }} [{{ selectedEtf.name }}]</span>
              <span class="rounded bg-ui-surface-2 px-2 py-0.5 text-[11px] text-ui-text-2 border border-ui-hairline">
                {{ selectedEtf.index_name }} · {{ visibleDailySeries.length }} 个交易日
              </span>
            </div>
            <p class="mt-0.5 text-[11px] text-ui-text-3">
              流通规模计算值(元) = 交易所每日基金总份额 × 当日基金单位净值 · 最新 ¥{{ fmtYuan(selectedEtf.daily_series[selectedEtf.daily_series.length - 1]?.scale) }} 元
            </p>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <!-- 时间跨度选择 -->
            <div class="flex items-center gap-1 rounded-lg border border-ui-hairline bg-ui-surface-2 p-0.5 text-xs">
              <button
                v-for="w in [
                  { id: 'all', label: '近1年半' },
                  { id: '1y', label: '近1年' },
                  { id: '6m', label: '近6月' },
                  { id: '80d', label: '近80日' },
                ]"
                :key="w.id"
                type="button"
                class="rounded px-2 py-1 font-medium transition-colors"
                :class="chartWindow === w.id ? 'bg-accent text-white' : 'text-ui-text-2 hover:text-ui-text'"
                @click="chartWindow = w.id as any"
              >
                {{ w.label }}
              </button>
            </div>

            <!-- 指标切换 -->
            <div class="flex items-center gap-1 rounded-lg border border-ui-hairline bg-ui-surface-2 p-0.5 text-xs">
              <button
                type="button"
                class="rounded-md px-2.5 py-1 font-medium transition-all"
                :class="chartMetric === 'scale' ? 'bg-orange-500 text-white' : 'text-ui-text-2 hover:text-ui-text'"
                @click="chartMetric = 'scale'"
              >
                流通规模计算值
              </button>
              <button
                type="button"
                class="rounded-md px-2.5 py-1 font-medium transition-all"
                :class="chartMetric === 'shares' ? 'bg-accent text-white' : 'text-ui-text-2 hover:text-ui-text'"
                @click="chartMetric = 'shares'"
              >
                基金总份额
              </button>
              <button
                type="button"
                class="rounded-md px-2.5 py-1 font-medium transition-all"
                :class="chartMetric === 'inflow' ? 'bg-accent text-white' : 'text-ui-text-2 hover:text-ui-text'"
                @click="chartMetric = 'inflow'"
              >
                单日净流入
              </button>
            </div>

            <button
              v-if="chartMetric === 'scale'"
              type="button"
              class="rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors"
              :class="overlayShares ? 'border-slate-400/60 bg-slate-500/20 text-slate-200' : 'border-ui-hairline bg-ui-surface-2 text-ui-text-3'"
              @click="overlayShares = !overlayShares"
            >
              叠加份额线
            </button>

            <button
              type="button"
              class="btn btn-ghost px-2.5 py-1 text-xs"
              @click="sortDesc = !sortDesc"
            >
              ↕ 时间排序 ({{ sortDesc ? '倒序' : '正序' }})
            </button>

            <button
              type="button"
              class="btn btn-ghost px-2.5 py-1 text-xs"
              @click="exportDailyCsv"
            >
              导出 Excel
            </button>
          </div>
        </div>

        <div class="p-3">
          <div ref="chartEl" class="h-[400px] w-full" />
        </div>

        <!-- 图表下方明细表格（精确到元，含分页） -->
        <div class="border-t border-ui-hairline">
          <div class="overflow-x-auto">
            <table class="w-full text-left text-xs">
              <thead class="bg-ui-surface-2 text-[11px] text-ui-text-3 border-b border-ui-hairline">
                <tr>
                  <th class="px-4 py-2 font-medium">日期</th>
                  <th class="px-4 py-2 font-medium text-right">流通规模(元)</th>
                  <th class="px-4 py-2 font-medium text-right">流通规模(亿)</th>
                  <th class="px-4 py-2 font-medium text-right">基金总份额(亿份)</th>
                  <th class="px-4 py-2 font-medium text-right">单日份额变化(亿份)</th>
                  <th class="px-4 py-2 font-medium text-right">单日估算净流入(亿元)</th>
                  <th class="px-4 py-2 font-medium text-right">单位净值 / 涨跌</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-ui-hairline font-mono text-xs">
                <tr v-for="row in pagedDailySeries" :key="row.date" class="hover:bg-ui-surface-2/60">
                  <td class="px-4 py-1.5 text-ui-text-2">{{ row.date }}</td>
                  <td class="px-4 py-1.5 text-right font-semibold text-amber-300">{{ fmtYuan(row.scale) }}</td>
                  <td class="px-4 py-1.5 text-right text-ui-text">{{ fmtNum(row.scale_yi, 2, '亿') }}</td>
                  <td class="px-4 py-1.5 text-right text-ui-text">{{ fmtNum(row.shares_yi, 2) }}</td>
                  <td class="px-4 py-1.5 text-right" :class="colorCls(row.share_change_yi)">{{ fmtSigned(row.share_change_yi, 2) }}</td>
                  <td class="px-4 py-1.5 text-right" :class="colorCls(row.net_inflow_yi)">{{ fmtSigned(row.net_inflow_yi, 2, '亿') }}</td>
                  <td class="px-4 py-1.5 text-right">
                    <span class="text-ui-text">{{ fmtNum(row.nav, 4) }}</span>
                    <span class="ml-1.5 text-[11px]" :class="colorCls(row.nav_change_pct)">{{ fmtSigned(row.nav_change_pct, 2, '%') }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <!-- 分页控制 -->
          <div class="flex flex-wrap items-center justify-between gap-2 border-t border-ui-hairline bg-ui-surface-2/40 px-4 py-2 text-xs text-ui-text-3">
            <span>共 {{ sortedDailySeries.length }} 条日频记录 · 第 {{ tablePage }} / {{ totalTablePages }} 页</span>
            <div class="flex items-center gap-2">
              <select
                v-model.number="tablePageSize"
                class="rounded border border-ui-hairline bg-ui-surface px-2 py-0.5 text-xs text-ui-text"
                @change="tablePage = 1"
              >
                <option :value="20">20 条/页</option>
                <option :value="50">50 条/页</option>
                <option :value="100">100 条/页</option>
              </select>
              <button
                type="button"
                class="rounded border border-ui-hairline px-2 py-0.5 hover:text-ui-text disabled:opacity-40"
                :disabled="tablePage <= 1"
                @click="tablePage -= 1"
              >
                上一页
              </button>
              <button
                type="button"
                class="rounded border border-ui-hairline px-2 py-0.5 hover:text-ui-text disabled:opacity-40"
                :disabled="tablePage >= totalTablePages"
                @click="tablePage += 1"
              >
                下一页
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- 左下：官方年报前十名持有人明细（重点标出国家队） -->
      <div class="card p-4 lg:col-span-6">
        <div class="flex flex-wrap items-center justify-between gap-2 border-b border-ui-hairline pb-2.5">
          <div>
            <h3 class="text-sm font-semibold text-ui-text">官方前十名场内持有人明细</h3>
            <p class="text-[11px] text-ui-text-3">
              来源：{{ selectedEtf.annual_report_title || '基金年度报告披露' }}
            </p>
          </div>

          <div class="flex items-center gap-1 rounded-lg border border-ui-hairline bg-ui-surface-2 p-0.5 text-xs">
            <button
              type="button"
              class="rounded px-2 py-0.5"
              :class="holderReportMode === 'latest' ? 'bg-accent text-white' : 'text-ui-text-2'"
              @click="holderReportMode = 'latest'"
            >
              {{ selectedEtf.annual_report_year || '2025' }}年报
            </button>
            <button
              v-if="selectedEtf.prev_top10_holders?.length"
              type="button"
              class="rounded px-2 py-0.5"
              :class="holderReportMode === 'prev' ? 'bg-accent text-white' : 'text-ui-text-2'"
              @click="holderReportMode = 'prev'"
            >
              {{ selectedEtf.prev_annual_report_year || '2024' }}年报
            </button>
          </div>
        </div>

        <div class="mt-2 overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="text-[11px] text-ui-text-3 border-b border-ui-hairline">
              <tr>
                <th class="py-1.5 pr-2 font-medium">#</th>
                <th class="py-1.5 pr-2 font-medium">持有人名称</th>
                <th class="py-1.5 pr-2 font-medium text-right">持有份额(亿份)</th>
                <th class="py-1.5 font-medium text-right">占上市总份额比例</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-ui-hairline">
              <tr
                v-for="h in activeHolders"
                :key="`${h.rank}-${h.name}`"
                :class="h.is_national_team ? 'bg-ui-danger/10' : ''"
              >
                <td class="py-1.5 pr-2 font-mono text-ui-text-3">{{ h.rank }}</td>
                <td class="py-1.5 pr-2">
                  <div class="flex flex-wrap items-center gap-1.5">
                    <span :class="h.is_national_team ? 'font-semibold text-ui-text' : 'text-ui-text-2'">{{ h.name }}</span>
                    <span
                      v-if="h.is_national_team"
                      class="rounded bg-ui-danger/20 px-1.5 py-0.2 text-[10px] font-bold text-ui-danger"
                    >
                      国家队
                    </span>
                  </div>
                </td>
                <td class="py-1.5 pr-2 text-right font-mono text-ui-text">{{ fmtNum(h.shares_yi, 2) }}</td>
                <td class="py-1.5 text-right font-mono font-semibold" :class="h.is_national_team ? 'text-ui-danger' : 'text-ui-text-2'">
                  {{ fmtNum(h.ratio_pct, 2, '%') }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 右下：持有人结构变化 (机构 vs 个人) + 季度申赎份额变动 -->
      <div class="card p-4 lg:col-span-6 space-y-4">
        <div>
          <h3 class="text-sm font-semibold text-ui-text border-b border-ui-hairline pb-2">持有人结构历史 (机构 / 个人 / 联接内部)</h3>
          <div class="mt-2 overflow-x-auto">
            <table class="w-full text-left text-xs">
              <thead class="text-[11px] text-ui-text-3 border-b border-ui-hairline">
                <tr>
                  <th class="py-1.5 font-medium">报告期</th>
                  <th class="py-1.5 font-medium text-right">机构持有</th>
                  <th class="py-1.5 font-medium text-right">个人持有</th>
                  <th class="py-1.5 font-medium text-right">内部/联接</th>
                  <th class="py-1.5 font-medium text-right">期末总份额</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-ui-hairline font-mono">
                <tr v-for="c in selectedEtf.cyrjg_history.slice(0, 6)" :key="c.date">
                  <td class="py-1.5 text-ui-text-2">{{ c.date }}</td>
                  <td class="py-1.5 text-right font-semibold text-sky-300">{{ fmtNum(c.inst_ratio_pct, 2, '%') }}</td>
                  <td class="py-1.5 text-right text-ui-text-2">{{ fmtNum(c.personal_ratio_pct, 2, '%') }}</td>
                  <td class="py-1.5 text-right text-amber-300">{{ fmtNum(c.internal_ratio_pct, 2, '%') }}</td>
                  <td class="py-1.5 text-right text-ui-text">{{ fmtNum(c.total_shares_yi, 2, '亿') }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div>
          <h3 class="text-sm font-semibold text-ui-text border-b border-ui-hairline pb-2">季度规模申购与赎回明细</h3>
          <div class="mt-2 overflow-x-auto">
            <table class="w-full text-left text-xs">
              <thead class="text-[11px] text-ui-text-3 border-b border-ui-hairline">
                <tr>
                  <th class="py-1.5 font-medium">报告期</th>
                  <th class="py-1.5 font-medium text-right">期间申购</th>
                  <th class="py-1.5 font-medium text-right">期间赎回</th>
                  <th class="py-1.5 font-medium text-right">期末份额</th>
                  <th class="py-1.5 font-medium text-right">期末净资产</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-ui-hairline font-mono">
                <tr v-for="g in selectedEtf.gmbd_history.slice(0, 6)" :key="g.date">
                  <td class="py-1.5 text-ui-text-2">{{ g.date }}</td>
                  <td class="py-1.5 text-right text-ui-danger">{{ fmtNum(g.purchase_yi, 2, '亿') }}</td>
                  <td class="py-1.5 text-right text-emerald-400">{{ fmtNum(g.redemption_yi, 2, '亿') }}</td>
                  <td class="py-1.5 text-right text-ui-text">{{ fmtNum(g.end_shares_yi, 2, '亿') }}</td>
                  <td class="py-1.5 text-right text-amber-300">{{ fmtNum(g.end_asset_yi, 2, '亿') }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
