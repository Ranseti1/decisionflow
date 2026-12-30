import React from 'react'
import { Alert, Card, Spin } from 'antd'
import ReactECharts from 'echarts-for-react'

export const Kpi: React.FC<{ title: string; value: string; hint?: string; unit?: string }> =
  ({ title, value, hint, unit }) => (
    <div className="hs-kpi">
      <div className="hs-kpi-title">{title}</div>
      <div className="hs-kpi-value">{value}{unit && <span className="hs-kpi-unit">{unit}</span>}</div>
      {hint && <div className="hs-kpi-hint">{hint}</div>}
    </div>
  )

export const Panel: React.FC<{ title: string; subtitle?: string; extra?: React.ReactNode; style?: React.CSSProperties; children: React.ReactNode }> =
  ({ title, subtitle, extra, style, children }) => (
    <Card className="hs-card" title={title} extra={extra} size="small" style={style}>
      {subtitle && <div className="hs-footnote" style={{ marginTop: 0, marginBottom: 8 }}>{subtitle}</div>}
      {children}
    </Card>
  )

export const Loading: React.FC<{ loading: boolean; children: React.ReactNode }> = ({ loading, children }) =>
  loading ? <div style={{ padding: 60, textAlign: 'center' }}><Spin size="large" /></div> : <>{children}</>

export const RiskBanner: React.FC<{ notes?: string[] }> = ({ notes }) => (
  <Alert
    type="warning"
    showIcon
    message="统计解释与模型风险提示"
    description={
      <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
        {(notes || [
          '保留样本 12,800 人、115 次购买，仅用于冻结策略评价，不是另一次独立随机实验。',
          '个体增量排序缺乏可靠正向证据：模型建议仅用于辅助筛选，历史保留样本尚未显示模型优于传统历史消费排序。',
          '单封触达成本与商品毛利率为情景假设，不是企业真实经营成本。',
        ]).map((n, i) => <li key={i}>{n}</li>)}
      </ul>
    }
    style={{ marginBottom: 16 }}
  />
)

const BASE_CHART = {
  color: ['#7C3AED', '#2454D7', '#0D9488', '#F59E0B', '#64748B'],
  tooltip: { trigger: 'axis' },
  grid: { left: 48, right: 24, top: 36, bottom: 44 },
  textStyle: { fontFamily: 'Inter, "Microsoft YaHei", sans-serif' },
}

export const Chart: React.FC<{ option: any; height?: number }> = ({ option, height = 280 }) =>
  <ReactECharts option={{ ...BASE_CHART, ...option }} style={{ height }} notMerge />
