export interface RadarStock {
  code: string; name: string; price?: number; pct?: number; industry?: string
  amount_yi?: number; float_cap_yi?: number; turnover?: number; limit_days?: number
  first_seal?: string; last_seal?: string; seal_fund_yi?: number; break_times?: number
  zt_stat?: string; reason?: string; reason_detail?: string; themes?: string[]; score?: number; grade?: string
  quote_at?: string; seal_strength?: number; score_reasons?: string[]
}

export interface RadarTheme {
  name: string; count: number; max_height: number; seal_fund_yi: number | null; stocks: RadarStock[]
}

export interface SentimentLadderItem {
  height: number
  label: string
  count: number
  stocks: RadarStock[]
}

export interface SentimentThemeResonance {
  name: string
  count: number
  max_height: number
  resonance_level: string
  resonance_tag: string
  resonance_desc: string
  stocks: RadarStock[]
  ladder_summary: string
}

export interface EmotionCycle {
  temperature: number
  key: 'freeze' | 'chaos' | 'rise' | 'climax'
  name: string
  icon: string
  color: string
  action_guide: string
  detail_guide: string
  suggested_position: string
  is_down_gt_up: boolean
}

export interface PromotionLadderItem {
  stage: string
  count: number
  rate_pct: number
  stocks: string[]
  desc: string
}

export interface BadAppleStock extends RadarStock {
  limit_ceil?: number
  drawdown?: number
  is_severe?: boolean
}

export interface BadDrawdownStats {
  big_drawdown_count: number
  severe_drawdown_count: number
  big_drawdown_rate: number
  top_bad_apples: BadAppleStock[]
}

export interface MarketSentiment {
  sealed: number
  down: number
  broken: number
  break_rate: number
  ratio: number
  ratio_label: string
  is_down_gt_up: boolean
  risk_verdict: string
  risk_level: 'danger' | 'warning' | 'success' | 'info'
  max_height: number
  ladder: SentimentLadderItem[]
  promotion_ladder?: PromotionLadderItem[]
  emotion_cycle?: EmotionCycle
  bad_drawdown_stats?: BadDrawdownStats
  theme_resonance: SentimentThemeResonance[]
  strong_dragons: RadarStock[]
}

export interface SentimentHistoryItem {
  date: string
  sealed: number
  down: number
  broken: number
  ratio: number
  max_height: number
}

export interface SessionContext {
  target_date: string
  is_today: boolean
  is_live: boolean
  phase: 'holiday_closed' | 'pre_market_replay' | 'auction_transition' | 'intraday_live' | 'post_market_closed'
  phase_label: string
  tip: string
  now_str: string
}

export interface DownStock {
  code: string
  name: string
  symbol: string
  price: number | null
  pct: number | null
  open: number | null
  high: number | null
  low: number | null
  limit_down: number | null
  status_label: string
  status_type: 'sealed' | 'touched' | 'open_down' | 'other'
  is_sealed: boolean
  is_touched: boolean
  is_open_down: boolean
  seal_fund_yi: number | null
  rebound_pct: number | null
  industry: string
  themes?: string[]
  reason: string
  reason_detail?: string
  quote_at: string
  first_seal?: string | null
}

export interface DownAnalysis {
  total_down: number
  sealed_count: number
  touched_count: number
  open_down_count: number
  total_seal_fund_yi: number
  industry_distribution: Array<{ name: string; count: number }>
  stocks: DownStock[]
}

export interface HoldingMetric {
  count: number
  win_rate_pct: number
  mean_ret_pct: number
  median_ret_pct: number
  profit_factor: number
  max_win_pct: number
  max_loss_pct: number
}

export interface MonthlyTrend {
  month: string
  count: number
  d1_win_rate: number
  d1_mean: number
  d2_win_rate?: number
  d2_mean?: number
  d3_win_rate: number
  d3_mean: number
  d4_win_rate?: number
  d4_mean?: number
  d5_win_rate: number
  d5_mean: number
}

export interface PhaseComparison {
  phase: string
  start_date: string
  end_date: string
  count: number
  d1_win_rate: number
  d1_mean_ret: number
  d2_mean_ret: number
  d3_mean_ret: number
  d4_mean_ret: number
  d5_win_rate: number
  d5_mean_ret: number
  d5_pf: number
  metrics: Record<string, HoldingMetric>
}

export interface TrendVerdict {
  is_improving: boolean
  verdict_key: 'improving' | 'deteriorating' | 'neutral'
  verdict_badge: string
  badge_color: 'green' | 'red' | 'amber'
  headline: string
  hist_d5_mean: number
  recent_d5_mean: number
  recent_d5_win_rate: number
  analysis_bullets: string[]
  optimal_holding_recommendation: string
}

export interface DailyCurveDetail {
  date: string
  stock_count: number
  buy_count?: number
  sample_stocks: string[]
  sample_names?: string[]
  mean_d1?: number | null
  mean_d2?: number | null
  mean_d3?: number | null
  mean_d4?: number | null
  mean_d5?: number | null
  d1_ret?: number | null
  d2_ret?: number | null
  d3_ret?: number | null
  d4_ret?: number | null
  d5_ret?: number | null
  cum_d1: number
  cum_d2: number
  cum_d3: number
  cum_d4: number
  cum_d5: number
}

export interface DailyCurvesData {
  dates: string[]
  compound_series: {
    d1: number[]
    d2: number[]
    d3: number[]
    d4: number[]
    d5: number[]
  }
  additive_series: {
    d1: number[]
    d2: number[]
    d3: number[]
    d4: number[]
    d5: number[]
  }
  daily_details: DailyCurveDetail[]
  summary: Record<string, {
    period?: string
    total_return_pct?: number
    additive_return_pct?: number
    win_rate_pct?: number
    max_drawdown_pct?: number
    avg_daily_ret_pct?: number
    trade_days?: number
    compound_cum_ret_pct?: number
    cum_ret_pct?: number
  }>
}

export interface LimitDownBacktestReport {
  timeframe: string
  timeframe_label: string
  total_signals: number
  start_date: string
  end_date: string
  holding_metrics: Record<string, HoldingMetric>
  monthly_trends: MonthlyTrend[]
  phase_comparisons: PhaseComparison[]
  trend_verdict: TrendVerdict
  recent_signals: Array<any>
  daily_curves?: DailyCurvesData
}

export interface SingleStockBacktestEvent {
  date: string
  close: number
  limit_down: number
  is_open_board: boolean
  buy_date: string
  buy_price: number
  ret_d1: number | null
  ret_d2: number | null
  ret_d3: number | null
  ret_d4: number | null
  ret_d5: number | null
}

export interface SingleStockHistoryReport {
  symbol: string
  code: string
  name: string
  total_limit_downs: number
  metrics: Record<string, { count: number; win_rate_pct: number; mean_ret_pct: number }>
  events: SingleStockBacktestEvent[]
  strategy37_check?: {
    matched: boolean
    zs_zd?: number
    zs_zg?: number
    delta_days?: number
    bi_count?: number
  }
}

export interface MarketRadar {
  status: string; source?: string; trade_date?: string; fetched_at?: string; source_at?: string
  refreshing?: boolean; historical?: boolean; stale?: boolean; error?: string; errors?: string[]
  stocks?: RadarStock[]; broken?: RadarStock[]; themes?: RadarTheme[]; industries?: RadarTheme[]
  down_stocks?: DownStock[]; down_analysis?: DownAnalysis
  reason_coverage?: number
  summary?: { sealed: number; broken?: number; down?: number; break_rate?: number; max_height: number; grade_a: number | null }
  sentiment?: MarketSentiment
  history?: SentimentHistoryItem[]
  session_context?: SessionContext
}
