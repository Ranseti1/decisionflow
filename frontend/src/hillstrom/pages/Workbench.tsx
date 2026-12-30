import React, { useEffect, useState } from 'react'
import { Table, Tag } from 'antd'
import { apiGet, pct, usd } from '../api'
import { Chart, Kpi, Loading, Panel, RiskBanner } from '../components'

export const Workbench: React.FC = () => {
  const [data, setData] = useState<any>(null)
  const [err, setErr] = useState('')
  useEffect(() => { apiGet('/metrics/overview').then(setData).catch(e => setErr(e.message)) }, [])

  if (err) return <div className="hs-warn">无法加载概览数据：{err}（请确认后端 API 已启动）</div>
  return <Loading loading={!data}>{data && <>
    <h1 className="hs-page-title">营销工作台</h1>
    <div className="hs-page-desc">
      登记实验 {data.experiment_id} · 全量 {data.data_version.n_rows.toLocaleString()} 人 · 观察窗 {data.data_version.observation_window} · 金额单位 USD
    </div>
    <RiskBanner notes={data.limitations} />

    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 14, marginBottom: 16 }}>
      <Kpi title="客户规模" value={data.data_version.n_rows.toLocaleString()} hint="全量随机实验样本" />
      <Kpi title="男士邮件收入增量" value={usd(data.average_treatment_effects.find((x: any) => x.treatment === 'Mens E-Mail' && x.control === 'No E-Mail' && x.field === 'spend').ate)} hint="相对不发送，95% CI [0.4851, 1.0545]" unit="/人" />
      <Kpi title="女士邮件收入增量" value={usd(data.average_treatment_effects.find((x: any) => x.treatment === 'Womens E-Mail' && x.control === 'No E-Mail' && x.field === 'spend').ate)} hint="相对不发送，95% CI [0.1690, 0.6799]" unit="/人" />
      <Kpi title="20% 预算最优策略（点估计）" value={usd(Math.max(...Object.values(data.holdout_20pct_dr_rpu_usd) as number[]))} hint="B1 历史消费排序；与模型排序差异未证显著" unit="/人" />
    </div>

    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, marginBottom: 16 }}>
      <Panel title="三组实验人均收入与转化率" subtitle="全量 64,000 人真实结果，非模拟数据">
        <Chart option={{
          tooltip: { trigger: 'axis' },
          legend: { data: ['人均收入 (USD)', '购买转化率 (%)'], top: 0 },
          xAxis: { type: 'category', data: ['不发送', '男士商品邮件', '女士商品邮件'] },
          yAxis: [
            { type: 'value', name: 'USD/人' },
            { type: 'value', name: '%', axisLabel: { formatter: (v: number) => `${v}%` } },
          ],
          series: [
            { name: '人均收入 (USD)', type: 'bar', barWidth: 36, data: ['No E-Mail', 'Mens E-Mail', 'Womens E-Mail'].map((s: string) => data.group_metrics[s].rpu_usd) },
            { name: '购买转化率 (%)', type: 'line', yAxisIndex: 1, data: ['No E-Mail', 'Mens E-Mail', 'Womens E-Mail'].map((s: string) => +(data.group_metrics[s].conversion_rate * 100).toFixed(3)) },
          ],
        }} />
      </Panel>
      <Panel title="保留样本 20% 预算策略价值（DR 人均收入）" subtitle="12,800 人冻结评价；10/20/30/50/100% 为已评价档位">
        <Chart option={{
          tooltip: { trigger: 'axis' },
          grid: { left: 56, right: 20, top: 20, bottom: 56 },
          xAxis: { type: 'category', data: Object.keys(data.holdout_20pct_dr_rpu_usd), axisLabel: { rotate: 25 } },
          yAxis: { type: 'value', name: 'USD/人' },
          series: [{ type: 'bar', barWidth: 26, data: Object.values(data.holdout_20pct_dr_rpu_usd) }],
        }} />
      </Panel>
    </div>

    <Panel title="平均处理效应（相对对照组）" subtitle="比例指标 Wald Z、收入指标 Welch t；9 项比较经多重比较校正">
      <Table size="small" pagination={false} rowKey={(r: any) => `${r.comparison}-${r.metric}`} dataSource={data.average_treatment_effects}
        columns={[
          { title: '比较', dataIndex: 'comparison' },
          { title: '指标', dataIndex: 'metric' },
          { title: '效应', render: (_: any, r: any) => r.unit === 'pp' ? `+${r.ate_display.toFixed(3)} pp` : usd(r.ate) },
          { title: '95% CI', render: (_: any, r: any) => r.unit === 'pp'
            ? `[${(r.ci_low * 100).toFixed(3)}, ${(r.ci_high * 100).toFixed(3)}] pp`
            : `[${usd(r.ci_low)}, ${usd(r.ci_high)}]` },
          { title: '校正 P 值', render: (_: any, r: any) => r.p_holm.toExponential(2) },
          { title: '结论', render: (_: any, r: any) => <Tag color={r.significant_holm ? 'green' : 'default'}>{r.significant_holm ? '显著' : '不显著'}</Tag> },
        ]} />
    </Panel>
    <div className="hs-footnote">
      数据版本 MD5 {data.data_version.raw_csv_md5} · 模型 {data.model_version.version} · SHA256 {data.model_version.artifact_sha256}
    </div>
  </>}</Loading>
}
