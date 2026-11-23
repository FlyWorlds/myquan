<script setup lang="ts">
import type { TradeLedgerEntry, TradeLedgerResponse } from '~/types/trades'
import { fmtNum, fmtPrice } from '~/utils/format'
import { baiduStockUrl } from '~/utils/stockLink'

import exitLabels from '../../../exit_reason_labels.json'

const reasons: Record<string, string> = exitLabels

function displayReason(value?: string): string {
  return String(value || '')
    .replace(/报价驱动因子26\((\w+)\)/g, (original, code) => reasons[code] || original)
    .replaceAll('跌破保护线（因子26·隔夜峰值回落）', reasons.t1_peak_trail)
}

const route = useRoute()
const router = useRouter()
const { resetting, resetPaper } = usePaperReset()

const codeFilter = computed(() => {
  const c = String(route.query.code || '').replace(/\D/g, '')
  return c ? c.padStart(6, '0').slice(-6) : ''
})

const monthFilter = computed(() => {
  const m = String(route.query.month || '').trim()
  return /^\d{4}-\d{2}$/.test(m) ? m : ''
})

const loading = ref(true)
const error = ref('')
const payload = ref<TradeLedgerResponse | null>(null)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const qs = new URLSearchParams()
    if (codeFilter.value) qs.set('code', codeFilter.value)
    if (monthFilter.value) qs.set('month', monthFilter.value)
    qs.set('limit', '500')
    const res = await fetch(`/api/trades?${qs.toString()}`)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    payload.value = (await res.json()) as TradeLedgerResponse
  } catch (e: any) {
    error.value = String(e?.message || e)
    payload.value = null
  } finally {
    loading.value = false
  }
}

watch([codeFilter, monthFilter], () => load(), { immediate: true })

const entries = computed(() => payload.value?.entries || [])
const summary = computed(() => payload.value?.summary)
const months = computed(() => payload.value?.months || [])

function setMonth(month: string) {
  const q = { ...route.query } as Record<string, string | string[] | undefined>
  if (month) q.month = month
  else delete q.month
  void router.replace({ query: q })
}

async function onReset() {
  const info = await resetPaper()
  if (info?.ok) await load()
}

function sideLabel(e: TradeLedgerEntry) {
  if (e.side === 'buy') return '买入'
  if (e.action_kind === 'half') return '卖出·半仓'
  return '卖出'
}

function fmtMoney(v?: number | null) {
  if (v == null) return '—'
  return v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function monthLabel(m: string) {
  const [y, mo] = m.split('-')
  return `${y}年${Number(mo)}月`
}
</script>

<template>
  <div class="page-shell py-6">
    <details class="mb-4 rounded-lg border border-ui-hairline p-3 text-sm">
      <summary class="cursor-pointer font-semibold">策略一 · 全局止损止盈条件与卖出理由</summary>
      <ul class="mt-2 list-disc space-y-1 pl-5">
        <li v-for="(label, code) in reasons" :key="code">{{ label }}</li>
      </ul>
      <p class="mt-2">盘中以当日开盘价和当前报价的较高者判断是否超过成本 3%。超过时，中段两条保护线取较高者，峰值回落 2% 规则也须过此门槛；未超过时才检查已标记的隔夜回落。</p>
      <p>10% 只减仓一次，直接触及 15% 优先全清。买入当天只监测成本硬止损并记录持仓峰值，次一交易日起才启用峰值回落止盈。当天受 T+1 限制，锁仓、封死跌停时也不执行卖出。盘中跳价可能低于保护价成交；竞价条件单在 9:25 后准备，9:30 开盘窗口确认。</p>
    </details>
    <div class="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 class="text-xl font-bold">交割单 · 买卖明细</h1>
        <p class="mt-1 text-sm text-ui-text-2">
          {{ payload?.backtest_projection?.label || '自动及手工成交历史' }}
          <template v-if="codeFilter"> · 筛选 {{ codeFilter }}</template>
          <template v-if="monthFilter"> · {{ monthLabel(monthFilter) }}</template>
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <label class="flex items-center gap-1.5 text-sm text-ui-text-2">
          月份
          <select
            class="rounded-lg border border-ui-hairline bg-ui-surface px-2 py-1.5 text-sm text-ui-text"
            :value="monthFilter"
            @change="setMonth(($event.target as HTMLSelectElement).value)"
          >
            <option value="">全部</option>
            <option v-for="m in months" :key="m" :value="m">{{ monthLabel(m) }}</option>
          </select>
        </label>
        <NuxtLink v-if="codeFilter" to="/trades" class="btn btn-ghost">全部明细</NuxtLink>
        <button type="button" class="btn btn-ghost" :disabled="loading" @click="load">刷新</button>
        <button
          type="button"
          class="btn btn-ghost text-down"
          :disabled="resetting"
          title="清空纸面持仓并重置账户资金"
          @click="onReset"
        >{{ resetting ? '重置中…' : '持仓清空重置' }}</button>
        <NuxtLink to="/" class="btn btn-ghost">返回盯盘</NuxtLink>
      </div>
    </div>

    <section v-if="summary" class="card mb-4 grid gap-2 p-4 text-sm sm:grid-cols-3 lg:grid-cols-6">
      <div>
        <div class="text-ui-text-2">总盈亏</div>
        <div class="sensitive font-semibold">
          <ChgText :chg="summary.total_pnl">{{ fmtMoney(summary.total_pnl) }}</ChgText>
        </div>
      </div>
      <div>
        <div class="text-ui-text-2">已实现</div>
        <div class="sensitive font-semibold">
          <ChgText :chg="summary.realized_pnl ?? summary.sell_pnl">{{ fmtMoney(summary.realized_pnl ?? summary.sell_pnl) }}</ChgText>
        </div>
      </div>
      <div>
        <div class="text-ui-text-2">浮动</div>
        <div class="sensitive font-semibold">
          <ChgText :chg="summary.unrealized_pnl">{{ fmtMoney(summary.unrealized_pnl) }}</ChgText>
        </div>
      </div>
      <div>
        <div class="text-ui-text-2">笔数</div>
        <div class="sensitive font-semibold">{{ summary.count ?? 0 }}</div>
      </div>
      <div>
        <div class="text-ui-text-2">买入金额</div>
        <div class="sensitive font-semibold">{{ fmtMoney(summary.buy_amount) }}</div>
      </div>
      <div>
        <div class="text-ui-text-2">卖出金额</div>
        <div class="sensitive font-semibold">{{ fmtMoney(summary.sell_amount) }}</div>
      </div>
    </section>

    <div v-if="loading" class="card p-6 text-sm text-ui-text-2">加载中…</div>
    <div v-else-if="error" class="card p-6 text-sm text-down">加载失败：{{ error }}</div>
    <div v-else-if="!entries.length" class="card p-6 text-sm text-ui-text-2">暂无成交明细</div>
    <div v-else class="card overflow-x-auto">
      <table class="min-w-full text-left text-sm">
        <thead class="border-b border-ui-hairline text-xs text-ui-text-2">
          <tr>
            <th class="px-3 py-2">时间</th>
            <th class="px-3 py-2">方向</th>
            <th class="px-3 py-2">代码/名称</th>
            <th class="px-3 py-2">价格</th>
            <th class="px-3 py-2">仓位</th>
            <th class="px-3 py-2">金额</th>
            <th class="px-3 py-2">成本</th>
            <th class="px-3 py-2">单笔盈亏</th>
            <th class="px-3 py-2">账户余额</th>
            <th class="px-3 py-2">理由</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="e in entries"
            :key="e.id || `${e.time}-${e.code}-${e.side}-${e.qty}`"
            class="border-b border-ui-hairline/60 align-top"
          >
            <td class="sensitive whitespace-nowrap px-3 py-2 tabular-nums">{{ e.time || '—' }}</td>
            <td class="px-3 py-2">
              <span
                class="rounded-full border px-2 py-0.5 text-xs"
                :class="e.side === 'buy' ? 'border-up/40 text-up' : 'border-down/40 text-down'"
              >{{ sideLabel(e) }}</span>
            </td>
            <td class="px-3 py-2">
              <div class="font-medium">
                <StockNameHover :code="e.code" :name="e.name">
                  <NuxtLink
                    :to="`/trades?code=${e.code}`"
                    class="hover:text-accent hover:underline"
                  >{{ e.name || e.code }}</NuxtLink>
                </StockNameHover>
              </div>
              <div class="flex flex-wrap items-center gap-2 text-xs text-ui-text-2">
                <span class="sensitive">{{ e.code }}</span>
                <a
                  :href="baiduStockUrl(e.code, e.name)"
                  target="_blank"
                  rel="noopener"
                  class="text-accent hover:underline"
                >价格单</a>
              </div>
            </td>
            <td class="sensitive px-3 py-2 tabular-nums">{{ fmtPrice(e.price, e.code, e.name) }}</td>
            <td class="sensitive px-3 py-2 tabular-nums">
              {{ e.qty }}
              <span class="text-xs text-ui-text-3">→{{ e.after_qty }}</span>
            </td>
            <td class="sensitive px-3 py-2 tabular-nums">
              {{ fmtMoney(e.amount) }}
              <div v-if="e.fee_model" class="mt-1 text-xs text-ui-text-3"
                :title="`佣金 ${fmtMoney(e.commission)}；杂费 ${fmtMoney(e.misc_fee)}；印花税 ${fmtMoney(e.stamp_tax)}；滑点 ${fmtMoney(e.slippage_cost)}。与回测统一费率，最终结算额按分取整。`">
                费用 {{ fmtMoney(e.total_fees) }} · {{ e.side === 'buy' ? '实付' : '实收' }} {{ fmtMoney(e.net_amount) }}
              </div>
              <div v-else class="mt-1 text-xs text-ui-text-3">历史未计费</div>
            </td>
            <td class="sensitive px-3 py-2 tabular-nums">{{ e.cost == null ? '—' : fmtNum(e.cost, 4) }}</td>
            <td class="sensitive px-3 py-2 tabular-nums">
              <template v-if="e.pnl != null">
                <ChgText :chg="e.pnl">{{ (e.pnl >= 0 ? '+' : '') + fmtMoney(e.pnl) }}</ChgText>
                <span v-if="e.pnl_pct != null" class="ml-1 text-xs">
                  <ChgText :chg="e.pnl_pct">{{ (e.pnl_pct >= 0 ? '+' : '') + e.pnl_pct.toFixed(2) + '%' }}</ChgText>
                </span>
                <div
                  v-if="e.pnl_kind === 'unrealized' || e.side === 'sell'"
                  class="mt-0.5 text-[10px] text-ui-text-3"
                >{{ e.pnl_kind === 'unrealized' ? '浮动' : '已实现' }}</div>
              </template>
              <template v-else>—</template>
            </td>
            <td class="sensitive px-3 py-2 tabular-nums">{{ fmtMoney(e.account_cash_after) }}</td>
            <td class="max-w-[16rem] px-3 py-2 text-xs text-ui-text-2">
              <div>{{ displayReason(e.reason) || '—' }}</div>
              <div v-if="e.reason_detail && displayReason(e.reason_detail) !== displayReason(e.reason)" class="mt-0.5 text-ui-text-3">
                {{ displayReason(e.reason_detail) }}
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="mt-3 text-xs text-ui-text-3">
      总盈亏 = 已实现卖出盈亏 + 仍持仓买入浮动；新成交按统一回测费率净结算，历史未计费记录保留。按月筛选只统计该月成交。更新于 {{ payload?.updated_at || '—' }}
      <span v-if="payload?.fee_rules" class="mt-1 block">{{ payload.fee_rules }}；无最低5元佣金。滑点单列扣款，触发价保留。</span>
    </p>
  </div>
</template>
