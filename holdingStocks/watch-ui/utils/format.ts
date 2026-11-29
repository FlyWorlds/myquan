export function fmtSignalClock(v?: string | null): string {
  if (v == null) return ''
  const s = String(v).trim()
  if (!s) return ''
  const clock = s.includes(' ') ? s.split(' ').pop() || s : s
  return clock.slice(0, 8)
}

/**
 * 全局判定代码或标的是否为 ETF / LOF 基金（价格保留 3 位小数）
 * 命中规则：
 * 1. 代码/缩写/标的包含 "etf" 或 "lof"
 * 2. 名称包含 "etf"、"lof" 或 "基金"
 * 3. 6 位纯数字以 51, 56, 58, 50, 15, 16 开头 (ETF/LOF常见编码段)
 */
export function isEtf(identifier?: string | null, name?: string | null): boolean {
  if (!identifier && !name) return false
  const s = String(identifier || '').trim().toLowerCase()
  const n = String(name || '').trim().toLowerCase()
  if (s.includes('etf') || n.includes('etf') || s.includes('lof') || n.includes('lof') || n.includes('基金')) {
    return true
  }
  const match = s.match(/\d{6}/)
  if (match) {
    const code = match[0]
    if (
      code.startsWith('51') ||
      code.startsWith('56') ||
      code.startsWith('58') ||
      code.startsWith('50') ||
      code.startsWith('15') ||
      code.startsWith('16')
    ) {
      return true
    }
  }
  return false
}

/**
 * 判定标的是否为支持日内 T+0 回转交易的 ETF (跨境海外、大宗黄金商品、国债货币)
 */
export function isEtfT0(identifier?: string | null, name?: string | null): boolean {
  if (!isEtf(identifier, name)) return false
  const s = String(identifier || '').trim().toLowerCase()
  const match = s.match(/\d{6}/)
  if (match) {
    const code = match[0]
    if (
      code.startsWith('513') ||
      code.startsWith('518') ||
      code.startsWith('15998') ||
      code.startsWith('15993') ||
      code.startsWith('511')
    ) {
      return true
    }
  }
  return false
}

/**
 * 根据标的代码或名称获取价格显示的小数位数：ETF/LOF 为 3 位，其他为 fallback（默认 2 位）
 */
export function priceDigits(identifier?: string | null, name?: string | null, fallback = 2): number {
  return isEtf(identifier, name) ? 3 : fallback
}

/**
 * 格式化价格，支持自动识别 ETF 为 3 位小数，普通股票为 2 位小数
 */
export function fmtPrice(v?: number | null, identifier?: string | null, name?: string | null, fallback = 2): string {
  if (v == null || !Number.isFinite(v)) return '-'
  const digits = priceDigits(identifier, name, fallback)
  return v.toFixed(digits)
}

export function fmtNum(v?: number | null, digitsOrCode?: number | string | null): string {
  if (v == null || !Number.isFinite(v)) return '-'
  let digits = 2
  if (typeof digitsOrCode === 'number') {
    digits = digitsOrCode
  } else if (typeof digitsOrCode === 'string') {
    digits = isEtf(digitsOrCode) ? 3 : 2
  }
  return v.toFixed(digits)
}

export function fmtSignedPct(v?: number | null, digits = 2): string {
  if (v == null) return '-'
  const sign = v >= 0 ? '+' : ''
  return `${sign}${v.toFixed(digits)}%`
}

export function fmtBuyDistance(last?: number | null, buy?: number | null): string {
  if (!Number.isFinite(last) || !Number.isFinite(buy) || !(last && last > 0 && buy && buy > 0)) return '-'
  const pct = (last - buy) / buy * 100
  return pct === 0 ? '0.00%' : fmtSignedPct(pct)
}

export function fmtSignedMoney(v?: number | null, digits = 2): string {
  if (v == null) return '-'
  const sign = v >= 0 ? '+' : ''
  return `${sign}${v.toFixed(digits)}`
}

export function fmtMoney(v?: number | null): string {
  if (v == null) return '-'
  return v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export function parseSnapshotClockMs(raw?: string | null): number | null {
  if (!raw) return null
  const t = Date.parse(String(raw).replace(/-/g, '/'))
  return Number.isNaN(t) ? null : t
}

/** 顶栏状态：外网行情中断 / 进程停滞优先于「实时」。 */
export function wsStatusFromSnapshot(
  data: {
    boot?: boolean
    quoteStale?: boolean
    quotePartial?: boolean
    staleSymbols?: string[]
    feedOk?: boolean
    quoteAt?: string | null
    clock?: string
    updatedAt?: string
  } | null,
): string | null {
  if (!data) return null
  if (data.boot) return '行情加载中…'
  const stoppedAt = data.quoteAt || data.clock || data.updatedAt || ''
  if (data.quoteStale || (data.feedOk === false && data.quoteAt)) {
    return '行情中断，数据停在 ' + stoppedAt
  }
  if (data.quotePartial) {
    return `部分行情缺失或过期（${data.staleSymbols?.length || 0}只），正在自动补拉`
  }
  return null
}

/** 名称（代码）；无名称时仅显示代码。也接受 { code, name } 对象。 */
export function stockLabel(
  codeOrRow?: string | null | { code?: string | null; name?: string | null },
  name?: string | null,
): string {
  if (codeOrRow != null && typeof codeOrRow === 'object') {
    return stockLabel(codeOrRow.code, codeOrRow.name)
  }
  const c = String(codeOrRow || '').trim()
  const n = String(name || '').trim()
  if (!c) return n || '—'
  const badName =
    !n ||
    n === c ||
    n.toLowerCase() === c.toLowerCase() ||
    n.startsWith('SYN') ||
    n.startsWith('sh') ||
    n.startsWith('sz') ||
    (/^\d+$/.test(n) && n.padStart(6, '0') === c.padStart(6, '0'))
  if (badName) return c
  return `${n}（${c}）`
}
