<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import * as echarts from 'echarts'
import { isEtf, priceDigits, fmtPrice, fmtNum } from '~/utils/format'

interface StockItem {
  symbol: string
  code: string
  name: string
  last_price?: number
  change_pct?: number
}

interface DrawingItem {
  id: string
  type: 'hline' | 'segment' | 'target' | 'arrow_up' | 'arrow_down' | 'label'
  price: number
  date?: string
  // 线段起终点坐标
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

const route = useRoute()
const stockPool = ref<StockItem[]>([])
const currentSymbol = ref<string>('sh510300')
const currentPeriod = ref<'daily' | '30m' | 'intraday'>('daily')

// 调色盘与画图工具状态
const DRAW_COLORS = [
  { label: '亮金', value: '#f59e0b' },
  { label: '多头绿', value: '#10b981' },
  { label: '空头红', value: '#ef4444' },
  { label: '科技蓝', value: '#38bdf8' },
  { label: '缠论紫', value: '#a855f7' },
  { label: '纯净白', value: '#e5e7eb' },
]
const selectedColor = ref<string>('#f59e0b')

type ToolMode = 'pan' | 'hline' | 'segment' | 'target' | 'arrow_up' | 'arrow_down' | 'label'
const activeTool = ref<ToolMode>('pan')
const userDrawings = ref<DrawingItem[]>([])
// 线段绘制暂存状态（记录选定的起点坐标）
const segmentStartPoint = ref<{ date: string; price: number } | null>(null)

// 搜索/添加股票输入
const showAddInput = ref(false)
const addQuery = ref('')
const addLoading = ref(false)
const addError = ref('')

// 图表数据状态
const loading = ref(false)
const chartData = ref<any>(null)
const errorMsg = ref('')

const chartEl = ref<HTMLDivElement | null>(null)
let myChart: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null

// 当前选中标的
const currentStock = computed(() => {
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
    saveStockPool()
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
        saveStockPool()
      }
      currentSymbol.value = sym
    }
  }
}

function saveStockPool() {
  if (!import.meta.client) return
  try {
    localStorage.setItem('user_chan_etf_pool', JSON.stringify(stockPool.value))
  } catch (e) {
    console.warn('Failed to save chan ETF pool', e)
  }
}

// 持久化用户画图数据
function loadUserDrawings(symbol: string) {
  if (!import.meta.client) return
  try {
    const key = `chan_drawings_${symbol}`
    const raw = localStorage.getItem(key)
    if (raw) {
      userDrawings.value = JSON.parse(raw)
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

// 刷新实时股票快照
async function refreshPoolQuotes() {
  for (const s of stockPool.value) {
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
  }
}

// 加载缠论图表数据
async function loadChartData() {
  loading.value = true
  errorMsg.value = ''
  try {
    const sym = currentSymbol.value
    const period = currentPeriod.value
    const resp = await fetch(`/api/strategy2/chan-analysis?symbol=${sym}&period=${period}`)
    const data = await resp.json()
    if (data.error) {
      errorMsg.value = data.error
      chartData.value = null
    } else {
      chartData.value = data
      const found = stockPool.value.find((s) => s.symbol === sym)
      if (found) {
        if (data.name) found.name = data.name
        if (data.last_price) found.last_price = data.last_price
        if (data.change_pct != null) found.change_pct = data.change_pct
      }
      nextTick(() => {
        renderChart()
      })
    }
  } catch (e: any) {
    errorMsg.value = `加载图表失败: ${e.message || e}`
  } finally {
    loading.value = false
  }
}

// 核心设置：右侧预留 12 根 K 线的未来空白空隙（在标准视窗中形成 130px~180px 的充足留白，精确满足 100-200PX 需求）
// 并且支持划线在该空隙自由滑动/落点，所有横线价格标签均落在此空隙，彻底杜绝遮挡 K 线
const RIGHT_OFFSET_COUNT = 12

const extendedDates = computed(() => {
  const klines = chartData.value?.kline || []
  const realDates = klines.map((k: any) => k.date)
  const list = [...realDates]
  for (let i = 0; i < RIGHT_OFFSET_COUNT; i++) {
    list.push(`future_${i}`)
  }
  return list
})

// 画图交互工具处理
function selectTool(tool: ToolMode) {
  activeTool.value = tool
  segmentStartPoint.value = null
  renderChart()
}

function handleUndoDrawing() {
  if (userDrawings.value.length > 0) {
    userDrawings.value.pop()
    saveUserDrawings()
    renderChart()
  }
}

function handleClearDrawings() {
  if (userDrawings.value.length === 0) return
  if (confirm('确定清空当前标的的所有自选标记吗？')) {
    userDrawings.value = []
    segmentStartPoint.value = null
    saveUserDrawings()
    renderChart()
  }
}

// 核心缩放与平移控制工具库
function applyZoom(start: number, end: number) {
  if (!myChart) return
  for (let i = 0; i <= 2; i++) {
    myChart.dispatchAction({
      type: 'dataZoom',
      dataZoomIndex: i,
      start,
      end,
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
  const span = Math.max(2, end - start)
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

// 3. 放大K线（视野缩小 25%）
function zoomIn() {
  if (!myChart) return
  const opt: any = myChart.getOption()
  const dz = opt?.dataZoom?.[0]
  const start = dz?.start ?? 60
  const end = dz?.end ?? 100
  const span = end - start
  if (span <= 3) return
  const newSpan = Math.max(3, span * 0.75)
  const center = (start + end) / 2
  let newStart = center - newSpan / 2
  let newEnd = center + newSpan / 2
  if (newStart < 0) {
    newEnd = Math.min(100, newEnd - newStart)
    newStart = 0
  }
  if (newEnd > 100) {
    newStart = Math.max(0, newStart - (newEnd - 100))
    newEnd = 100
  }
  applyZoom(newStart, newEnd)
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

// 渲染 ECharts
function renderChart() {
  if (!chartEl.value || !chartData.value || !chartData.value.kline) return

  if (!myChart) {
    myChart = echarts.init(chartEl.value)
    // 监听图表点击，实现同花顺交互式画图（支持线段两点连接及在右侧留白中划线）
    myChart.getZr().on('click', (params: any) => {
      if (activeTool.value === 'pan' || !myChart || !chartData.value) return

      const pointInPixel = [params.offsetX, params.offsetY]
      if (myChart.containPixel({ gridIndex: 0 }, pointInPixel)) {
        const pointInGrid = myChart.convertFromPixel({ gridIndex: 0 }, pointInPixel)
        const rawIndex = Math.round(pointInGrid[0])
        const allDates = extendedDates.value
        const dateIndex = Math.max(0, Math.min(rawIndex, allDates.length - 1))
        const price = Number(pointInGrid[1].toFixed(pricePrecision.value))

        // 确保点击在扩展的全部有效范围中（包含真实 K 线及右侧向左平移留出的空白空隙）
        if (allDates.length > 0) {
          const targetDate = allDates[dateIndex]
          const tool = activeTool.value

          // 1. 线段工具：两点确定一条线段
          if (tool === 'segment') {
            if (!segmentStartPoint.value) {
              // 选定线段第 1 个点（起点）
              segmentStartPoint.value = { date: targetDate, price }
              renderChart()
              return
            } else {
              // 选定线段第 2 个点（终点），完成线段绘制
              const start = segmentStartPoint.value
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
              segmentStartPoint.value = null
              saveUserDrawings()
              renderChart()
              return
            }
          }

          // 2. 单点画图工具：水平线、目标位、箭头、标签（均支持落在右侧空隙中）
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
          saveUserDrawings()
          renderChart()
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
          backgroundColor: isLatest ? 'rgba(17, 24, 39, 0.85)' : 'transparent',
          padding: isLatest ? [3, 6] : 0,
          borderRadius: 4,
          formatter: isLatest
            ? `★ 最新核心中枢\nZG: ${zgStr}\nZD: ${zdStr}`
            : `中枢\nZG: ${zgStr}\nZD: ${zdStr}`,
        },
      },
      { coord: [zs.end_date, zs.zd] },
    ])
  })

  // 3. 自动类买卖点标记
  const markers = chartData.value.markers || []
  const chanMarkPoints: any[] = []
  markers.forEach((m: any) => {
    const isBuy = m.type.startsWith('buy')
    chanMarkPoints.push({
      name: m.label,
      coord: [m.date, m.price],
      value: m.label,
      symbol: 'pin',
      symbolSize: 34,
      symbolRotate: isBuy ? 0 : 180,
      itemStyle: {
        color: m.color || (isBuy ? '#10b981' : '#ef4444'),
        shadowBlur: 6,
        shadowColor: m.color || (isBuy ? '#10b981' : '#ef4444'),
      },
      label: {
        show: true,
        formatter: m.label,
        color: '#ffffff',
        fontSize: 10,
        fontWeight: 'bold',
        offset: isBuy ? [0, -3] : [0, 3],
      },
      tooltip: {
        formatter: `<div class="font-bold text-sm">${m.label} (${m.date})</div><div class="text-xs mt-1 text-ui-text-2">${m.desc}</div><div class="text-xs text-accent">触发价格: ¥${m.price.toFixed(pricePrecision.value)}</div>`,
      },
    })
  })

  // 4. 自动推导目标位与止损位 (价格不要背景，悬浮在最右侧留白上方)
  const levelMarkLines: any[] = []
  if (chartData.value.target1) {
    levelMarkLines.push({
      yAxis: chartData.value.target1,
      lineStyle: { color: '#10b981', type: 'dashed', width: 1.8 },
      label: {
        show: true,
        formatter: `🎯 目标1 ¥${chartData.value.target1.toFixed(pricePrecision.value)}`,
        position: 'insideEndTop',
        distance: 4,
        color: '#10b981',
        fontSize: 11,
        fontWeight: 'bold',
      },
    })
  }
  if (chartData.value.target2) {
    levelMarkLines.push({
      yAxis: chartData.value.target2,
      lineStyle: { color: '#059669', type: 'dotted', width: 1.5 },
      label: {
        show: true,
        formatter: `🚀 目标2 ¥${chartData.value.target2.toFixed(pricePrecision.value)}`,
        position: 'insideEndTop',
        distance: 6,
        color: '#059669',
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
      lineStyle: { color: '#ef4444', type: 'dashed', width: 1.8 },
      label: {
        show: true,
        formatter: `🛡️ 止损 ¥${chartData.value.stop_loss.toFixed(pricePrecision.value)}`,
        position: 'insideEndBottom',
        distance: 6,
        color: '#ef4444',
        fontSize: 11,
        fontWeight: 'bold',
        backgroundColor: 'rgba(17, 24, 39, 0.75)',
        padding: [2, 4],
        borderRadius: 3,
      },
    })
  }

  // 5. 用户交互画图图层（支持线段、水平线、目标位、箭头、标签，价格显示在右侧空隙不遮挡K线）
  const userMarkLines: any[] = []
  const userMarkPoints: any[] = []
  userDrawings.value.forEach((d) => {
    const col = d.color || '#f59e0b'
    if (d.type === 'segment' && d.startDate && d.startPrice != null && d.endDate && d.endPrice != null) {
      // 核心功能：两点线段绘制（支持连入右侧空隙）
      userMarkLines.push([
        {
          coord: [d.startDate, d.startPrice],
          symbol: 'circle',
          symbolSize: 6,
          lineStyle: {
            color: col,
            type: 'solid',
            width: 2.5,
          },
          label: {
            show: true,
            formatter: `¥${d.startPrice.toFixed(pricePrecision.value)}`,
            position: 'start',
            color: col,
            fontSize: 10,
            fontWeight: 'bold',
            backgroundColor: 'rgba(17, 24, 39, 0.75)',
            padding: [2, 4],
            borderRadius: 3,
          },
        },
        {
          coord: [d.endDate, d.endPrice],
          symbol: 'circle',
          symbolSize: 6,
          label: {
            show: true,
            formatter: `¥${d.endPrice.toFixed(pricePrecision.value)}`,
            position: 'end',
            color: col,
            fontSize: 10,
            fontWeight: 'bold',
            backgroundColor: 'rgba(17, 24, 39, 0.75)',
            padding: [2, 4],
            borderRadius: 3,
          },
        },
      ])
    } else if (d.type === 'hline') {
      userMarkLines.push({
        yAxis: d.price,
        lineStyle: {
          color: col,
          type: 'dashed',
          width: 2,
        },
        label: {
          show: true,
          position: 'insideEndTop',
          distance: 6,
          formatter: `¥${d.price.toFixed(pricePrecision.value)}`,
          color: col,
          fontSize: 11,
          fontWeight: 'bold',
          backgroundColor: 'rgba(17, 24, 39, 0.75)',
          padding: [2, 4],
          borderRadius: 3,
        },
      })
    } else if (d.type === 'target') {
      userMarkLines.push({
        yAxis: d.price,
        lineStyle: { color: col, type: 'dotted', width: 2 },
        label: {
          show: true,
          position: 'insideEndTop',
          distance: 6,
          formatter: `🎯 目标 ¥${d.price.toFixed(pricePrecision.value)}`,
          color: col,
          fontSize: 11,
          fontWeight: 'bold',
          backgroundColor: 'rgba(17, 24, 39, 0.75)',
          padding: [2, 4],
          borderRadius: 3,
        },
      })
    } else if (d.type === 'arrow_up') {
      userMarkPoints.push({
        coord: [d.date, d.price],
        symbol: 'arrow',
        symbolSize: 22,
        symbolRotate: 0,
        itemStyle: { color: col },
        label: {
          show: true,
          formatter: '多',
          position: 'bottom',
          color: col,
          fontSize: 10,
          fontWeight: 'bold',
        },
      })
    } else if (d.type === 'arrow_down') {
      userMarkPoints.push({
        coord: [d.date, d.price],
        symbol: 'arrow',
        symbolSize: 22,
        symbolRotate: 180,
        itemStyle: { color: col },
        label: {
          show: true,
          formatter: '空',
          position: 'top',
          color: col,
          fontSize: 10,
          fontWeight: 'bold',
        },
      })
    } else if (d.type === 'label') {
      userMarkPoints.push({
        coord: [d.date, d.price],
        symbol: 'roundRect',
        symbolSize: [78, 24],
        itemStyle: { color: col, opacity: 0.9 },
        label: {
          show: true,
          formatter: `¥${d.price.toFixed(pricePrecision.value)}`,
          color: '#fff',
          fontSize: 11,
          fontWeight: 'bold',
        },
      })
    }
  })

  // 如果线段起点已选定，在图表上渲染醒目起点圆点与提示
  if (segmentStartPoint.value) {
    userMarkPoints.push({
      coord: [segmentStartPoint.value.date, segmentStartPoint.value.price],
      symbol: 'circle',
      symbolSize: 10,
      itemStyle: { color: selectedColor.value, borderWidth: 2, borderColor: '#ffffff' },
      label: {
        show: true,
        formatter: `起点 ¥${segmentStartPoint.value.price.toFixed(pricePrecision.value)}\n(点击终点完成线段)`,
        position: 'top',
        color: selectedColor.value,
        fontSize: 11,
        fontWeight: 'bold',
        backgroundColor: 'rgba(17, 24, 39, 0.85)',
        padding: [2, 5],
        borderRadius: 4,
      },
    })
  }

  // 合并全部图层
  const allMarkLines = [...biMarkLines, ...levelMarkLines, ...userMarkLines]
  const allMarkPoints = [...chanMarkPoints, ...userMarkPoints]

  const totalPoints = allDates.length
  // 视窗宽度默认展示最近 70 根真实 K 线 + 12 根未来空白（K线离右边 100-200PX，右侧留出充足空白空隙）
  const visibleCount = Math.min(totalPoints, 70 + RIGHT_OFFSET_COUNT)
  const defaultZoomStart = Math.max(0, 100 - (visibleCount / Math.max(totalPoints, 1)) * 100)

  const option: echarts.EChartsOption = {
    backgroundColor: 'transparent',
    animation: false,
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross', lineStyle: { color: '#6b7280', type: 'dashed' } },
      borderWidth: 1,
      borderColor: '#374151',
      backgroundColor: 'rgba(17, 24, 39, 0.95)',
      textStyle: { color: '#f3f4f6', fontSize: 12 },
      formatter: (params: any) => {
        if (!params || !params.length) return ''
        const first = params[0]
        if (String(first.name || '').startsWith('future_')) return ''
        const dateStr = first.name
        const dataIndex = first.dataIndex
        const klines = chartData.value?.kline || []
        const currentK = klines[dataIndex]
        const pDigits = pricePrecision.value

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

        // 计算真实昨收：优先取后端计算好的 prev_close，无则取前日收盘，第一根则以开盘替代
        const prevClose = Number(
          currentK?.prev_close ?? (dataIndex > 0 ? klines[dataIndex - 1]?.close : open)
        )

        // 1. 当日真实涨跌 (vs 昨收 prev_close)
        const dayDiff = close - prevClose
        const dayPct = prevClose > 0 ? (dayDiff / prevClose) * 100 : 0
        const dayColor = dayDiff > 0 ? '#ef4444' : dayDiff < 0 ? '#10b981' : '#9ca3af'
        const daySign = dayDiff > 0 ? '+' : ''

        // 2. 实体涨跌 (vs 今开 open)
        const bodyDiff = close - open
        const bodyPct = open > 0 ? (bodyDiff / open) * 100 : 0
        const bodyColor = bodyDiff > 0 ? '#ef4444' : bodyDiff < 0 ? '#10b981' : '#9ca3af'
        const bodySign = bodyDiff > 0 ? '+' : ''

        let res = `<div class="font-bold border-b border-gray-700 pb-1 mb-1.5 flex items-center justify-between text-xs"><span class="text-accent">${dateStr}</span><span style="color:${dayColor}" class="font-mono font-bold">${daySign}${dayPct.toFixed(2)}%</span></div>`

        // 首要展示：当日涨跌（与当日真实涨跌保持一致）
        res += `<div class="text-xs mb-1">当日涨跌: <strong style="color:${dayColor}" class="font-mono">${daySign}${dayDiff.toFixed(pDigits)} (${daySign}${dayPct.toFixed(2)}%)</strong></div>`

        // 实体涨跌放到当日涨跌正下方
        res += `<div class="text-xs mb-1.5 text-gray-300">实体涨跌: <span style="color:${bodyColor}" class="font-mono">${bodySign}${bodyDiff.toFixed(pDigits)} (${bodySign}${bodyPct.toFixed(2)}%)</span></div>`

        // 详细开高低收与振幅
        const ampPct = prevClose > 0 ? ((high - low) / prevClose) * 100 : 0
        res += `<div class="grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs text-gray-300 pt-1 border-t border-gray-800">
          <div>今开: <span class="font-mono text-white">${open.toFixed(pDigits)}</span></div>
          <div>最高: <span class="font-mono text-rose-400">${high.toFixed(pDigits)}</span></div>
          <div>最新: <span class="font-mono font-bold" style="color:${dayColor}">${close.toFixed(pDigits)}</span></div>
          <div>最低: <span class="font-mono text-emerald-400">${low.toFixed(pDigits)}</span></div>
          <div>昨收: <span class="font-mono text-gray-400">${prevClose.toFixed(pDigits)}</span></div>
          <div>振幅: <span class="font-mono text-amber-300">${ampPct.toFixed(2)}%</span></div>
        </div>`

        // 副图成交量与MACD柱
        params.forEach((p: any) => {
          if (p.seriesName === '成交量' && p.value != null) {
            const volVal = Array.isArray(p.value) ? p.value[1] : p.value
            res += `<div class="text-xs text-gray-400 mt-1 pt-1 border-t border-gray-800 flex justify-between"><span>成交量:</span><span class="font-mono text-white">${Number(volVal || 0).toLocaleString()}</span></div>`
          } else if (p.seriesName === 'MACD柱' && p.value != null) {
            const mVal = Number(p.value).toFixed(pDigits)
            const mCol = Number(p.value) >= 0 ? '#ef4444' : '#10b981'
            res += `<div class="text-xs text-gray-400 flex justify-between"><span>MACD柱:</span><span class="font-mono font-semibold" style="color:${mCol}">${mVal}</span></div>`
          }
        })
        return res
      },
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
        start: defaultZoomStart,
        end: 100,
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
        start: defaultZoomStart,
        end: 100,
      },
    ],
    series: [
      // 主图 K 线
      {
        name: 'K线',
        type: 'candlestick',
        data: ohlc,
        itemStyle: {
          color: '#ef4444',
          color0: '#10b981',
          borderColor: '#ef4444',
          borderColor0: '#10b981',
        },
        markLine: {
          symbol: ['none', 'none'],
          data: allMarkLines,
        },
        markArea: {
          data: zsMarkAreas,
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
}

// 切换股票
function selectStock(sym: string) {
  if (currentSymbol.value === sym) return
  currentSymbol.value = sym
  loadUserDrawings(sym)
  void loadChartData()
}

// 切换周期
function selectPeriod(p: 'daily' | '30m' | 'intraday') {
  if (currentPeriod.value === p) return
  currentPeriod.value = p
  void loadChartData()
}

// 外部行情跳转
function openExternalQuote(sym: string) {
  const code = sym.replace(/^[a-z]+/, '')
  const url = `https://gushitong.baidu.com/stock/ab-${code}`
  window.open(url, '_blank')
}

// 生命周期
onMounted(() => {
  initStockPool()
  loadUserDrawings(currentSymbol.value)
  void loadChartData()
  void refreshPoolQuotes()

  if (chartEl.value) {
    resizeObserver = new ResizeObserver(() => {
      myChart?.resize()
    })
    resizeObserver.observe(chartEl.value)
  }
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  myChart?.dispose()
  myChart = null
})
</script>

<template>
  <div class="space-y-4">
    <!-- 标的管理与选择栏 -->
    <div class="card p-3 sm:p-4 rounded-xl border border-ui-hairline bg-ui-surface">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-2">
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
            <span>{{ stk.name }}</span>
            <span class="text-[11px] opacity-75 font-mono">{{ stk.code }}</span>
            <span
              v-if="stk.last_price"
              class="font-mono text-[11px]"
              :class="(stk.change_pct ?? 0) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
            >
              ¥{{ stk.last_price }}
            </span>
            <span
              v-if="stk.change_pct != null"
              class="font-mono text-[10px]"
              :class="(stk.change_pct ?? 0) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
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

        <div class="flex items-center gap-2 text-xs text-ui-text-3">
          <span>当前分析:</span>
          <span class="font-bold text-ui-text text-sm">{{ currentStock.name }} ({{ currentStock.code }})</span>
        </div>
      </div>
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
            :class="(chartData.change_pct ?? 0) >= 0 ? 'text-ui-danger' : 'text-ui-success'"
          >
            {{ (chartData.change_pct ?? 0) >= 0 ? '+' : '' }}{{ chartData.change_pct }}%
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">🎯 第一目标位 (Target 1)</p>
        <div class="mt-1 flex items-baseline gap-1.5">
          <span class="text-xl font-bold font-mono text-emerald-400">¥{{ fmtPrice(chartData.target1, currentStock.code, currentStock.name) }}</span>
          <span class="text-[10px] text-ui-text-3 font-mono">
            (+{{ (((chartData.target1 - chartData.last_price) / chartData.last_price) * 100).toFixed(1) }}%)
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">🚀 第二目标位 (Target 2)</p>
        <div class="mt-1 flex items-baseline gap-1.5">
          <span class="text-xl font-bold font-mono text-emerald-500">¥{{ fmtPrice(chartData.target2, currentStock.code, currentStock.name) }}</span>
          <span class="text-[10px] text-ui-text-3 font-mono">
            (+{{ (((chartData.target2 - chartData.last_price) / chartData.last_price) * 100).toFixed(1) }}%)
          </span>
        </div>
      </div>

      <div class="card p-3 rounded-xl border border-ui-hairline bg-ui-surface">
        <p class="text-[11px] text-ui-text-3">🛡️ 缠论防守止损位</p>
        <div class="mt-1 flex items-baseline gap-1.5">
          <span class="text-xl font-bold font-mono text-rose-400">¥{{ fmtPrice(chartData.stop_loss, currentStock.code, currentStock.name) }}</span>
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

        <!-- 中间/右侧：同花顺专业交互画图工具箱与调色板 -->
        <div class="flex flex-wrap items-center gap-2">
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
              :title="c.label"
              @click="selectedColor = c.value"
            />
          </div>

          <!-- 工具按钮组 -->
          <div class="flex items-center gap-1 rounded-lg bg-ui-surface-2 p-0.5 border border-ui-hairline">
            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'pan'
                  ? 'bg-accent text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="普通漫游与缩放"
              @click="selectTool('pan')"
            >
              <span>👆 浏览</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'hline'
                  ? 'bg-amber-500 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击图表任意价位画水平支撑/阻力线（线体上方自动在右侧空隙显示价格）"
              @click="selectTool('hline')"
            >
              <span>📏 水平线</span>
            </button>

            <!-- 划线支持线段 (两点连接自由线段，支持在右侧留白中划线) -->
            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'segment'
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="连续点击两点画线段/趋势线（支持在右侧留白空隙中延伸绘制）"
              @click="selectTool('segment')"
            >
              <span>📐 线段</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'target'
                  ? 'bg-purple-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击图表位置打上目标位标记"
              @click="selectTool('target')"
            >
              <span>🎯 目标位</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'arrow_up'
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击添加买入多头箭头"
              @click="selectTool('arrow_up')"
            >
              <span>⬆️ 箭头</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'arrow_down'
                  ? 'bg-rose-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击添加卖出空头箭头"
              @click="selectTool('arrow_down')"
            >
              <span>⬇️ 箭头</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all"
              :class="
                activeTool === 'label'
                  ? 'bg-blue-600 text-white shadow-sm'
                  : 'text-ui-text-2 hover:text-ui-text'
              "
              title="点击添加精准价格气泡"
              @click="selectTool('label')"
            >
              <span>🏷️ 标价</span>
            </button>
          </div>

          <!-- 撤销与清空 -->
          <div class="flex items-center gap-1.5">
            <button
              type="button"
              class="rounded-md border border-ui-hairline bg-ui-surface-2 px-2 py-1 text-xs text-ui-text-2 hover:text-ui-text disabled:opacity-40"
              :disabled="userDrawings.length === 0"
              title="撤销最近一次画线"
              @click="handleUndoDrawing"
            >
              ↩️ 撤销
            </button>
            <button
              type="button"
              class="rounded-md border border-ui-hairline bg-ui-surface-2 px-2 py-1 text-xs text-ui-text-2 hover:text-ui-danger disabled:opacity-40"
              :disabled="userDrawings.length === 0"
              title="清空当前标的全部标记"
              @click="handleClearDrawings"
            >
              🗑️ 清空
            </button>
          </div>
        </div>
      </div>

      <!-- 提示条：当处于画图模式时提示用户点击图表并实时预览颜色 -->
      <div
        v-if="activeTool !== 'pan'"
        class="bg-accent/10 border border-accent/30 rounded-lg px-3 py-1.5 text-xs text-accent flex items-center justify-between"
      >
        <div class="flex items-center gap-2">
          <span
            class="inline-block h-3 w-3 rounded-full border border-white"
            :style="{ backgroundColor: selectedColor }"
          />
          <span v-if="activeTool === 'segment'">
            已激活【线段】模式：{{
              segmentStartPoint
                ? `已锁定起点 (¥${segmentStartPoint.price.toFixed(pricePrecision.value)})，请点击第二点完成线段（支持在右侧留白空隙中落点）`
                : '请点击图表上任意位置选定线段【起点】'
            }}
          </span>
          <span v-else>
            已激活【{{
              activeTool === 'hline'
                ? '水平线 (上方带价格标签)'
                : activeTool === 'target'
                ? '目标位标记'
                : activeTool === 'arrow_up'
                ? '买入箭头'
                : activeTool === 'arrow_down'
                ? '卖出箭头'
                : '价格气泡'
            }}】模式，请在下方 K 线图上点击任意位置即可添加（支持右侧留白空隙）。
          </span>
        </div>
        <div class="flex items-center gap-2">
          <button
            v-if="activeTool === 'segment' && segmentStartPoint"
            type="button"
            class="text-xs text-amber-400 hover:underline"
            @click="segmentStartPoint = null; renderChart()"
          >
            重选起点
          </button>
          <button
            type="button"
            class="font-semibold underline ml-1 hover:opacity-80"
            @click="selectTool('pan')"
          >
            完成并退出
          </button>
        </div>
      </div>

      <!-- ECharts 容器 -->
      <div class="relative min-h-[640px] w-full">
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
            <span class="inline-block h-2.5 w-2.5 rounded-full bg-emerald-500" />
            <span>1买/2买/3买</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2.5 w-2.5 rounded-full bg-rose-500" />
            <span>1卖/2卖/3卖</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2 w-4 border-b-2 border-dashed border-[#10b981]" />
            <span>目标位</span>
          </div>
          <div class="flex items-center gap-1.5">
            <span class="inline-block h-2 w-4 border-b-2 border-dashed border-[#ef4444]" />
            <span>防守止损位</span>
          </div>
        </div>
        <div class="text-[11px]">
          提示: 点击「线段」可两点划线（支持连入右侧空隙）；K线图整体向左平移100px+，右侧宽阔空隙专供划线与展示价格，绝不遮挡最新走势；点击「到最右边」可一键对齐。
        </div>
      </div>
    </div>
  </div>
</template>
