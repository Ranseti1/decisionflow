import React, { useEffect, useState } from 'react'
import { Table, Tag } from 'antd'
import { apiGet, pct, usd } from '../api'
import { Chart, Kpi, Loading, Panel, RiskBanner } from '../components'

export const Experiments: React.FC = () => {
  const [q, setQ] = useState<any>(null)
  const [bal, setBal] = useState<any>(null)
  const [eff, setEff] = useState<any>(null)
  const [het, setHet] = useState<any>(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    Promise.all([
      apiGet('/experiments/quality'), apiGet('/experiments/balance'),
      apiGet('/experiments/effects'), apiGet('/experiments/heterogeneity'),
    ]).then(([a, b, c, d]) => { setQ(a); setBal(b); setEff(c); setHet(d) })
      .catch(e => setErr(e.message))
  }, [])

  return <>
    <h1 className="hs-page-title">营销实验</h1>
    <div className="hs-page-desc">回答「本次营销活动究竟带来了多少原本不会发生的购买和收入」。</div>
    <RiskBanner />
    {err && <div className="hs-warn">加载失败：{err}</div>}

    <Loading loading={!q}>{q && bal && eff && het && <>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 14, marginBottom: 16 }}>
        <Kpi title="样本比例检验 SRM p" value={q.quality.srm.p.toFixed(6)} hint="1:1:1 随机分配，p>0.001 通过" />
        <Kpi title="最大绝对 SMD" value={bal.max_abs_smd.toFixed(6)} hint="18 维 × 3 组两两比较，阈值 0.1" />
        <Kpi title="缺失单元格 / 完全重复行" value={`${q.quality.missing_cells} / ${q.quality.duplicate_full_rows.toLocaleString()}`} hint="无唯一客户 ID，保留原分母" />
        <Kpi title="偏好匹配访问端 DID" value={`+${(het.preference_matching.find((x: any) => x.metric === 'Visit' && x.quantity.startsWith('DID')).estimate * 100).toFixed(2)} pp`} hint="收入端证据不足（多重比较校正后不显著）" />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, marginBottom: 16 }}>
        <Panel title="处理效应与 95% 置信区间" subtitle="以不发送为对照的 6 项核心比较；横轴为相对变化">
          <Chart option={{
            tooltip: { trigger: 'axis' },
            grid: { left: 130, right: 24, top: 20, bottom: 36 },
            xAxis: { type: 'value', name: 'pp' },
            yAxis: { type: 'category', data: eff.effects.filter((x: any) => x.control === 'No E-Mail' && x.unit === 'pp').map((x: any) => `${x.treatment.replace(' E-Mail', '')}·${x.metric}`) },
            series: [{ type: 'bar', data: eff.effects.filter((x: any) => x.control === 'No E-Mail' && x.unit === 'pp').map((x: any) => ({ value: +(x.ate * 100).toFixed(3) })) }],
          }} />
        </Panel>
        <Panel title="实验前协变量平衡（SMD）" subtitle="全部 18 维特征 × 3 组两两比较均未超过 0.1">
          <Chart option={{
            tooltip: { trigger: 'axis' },
            grid: { left: 48, right: 16, top: 20, bottom: 86 },
            xAxis: { type: 'category', data: bal.balance.filter((x: any) => x.comparison.startsWith('Mens E-Mail vs No E-Mail')).map((x: any) => x.feature), axisLabel: { rotate: 45, fontSize: 9 } },
            yAxis: { type: 'value', name: '|SMD|', max: 0.1 },
            series: [{ type: 'bar', barWidth: 14, data: bal.balance.filter((x: any) => x.comparison.startsWith('Mens E-Mail vs No E-Mail')).map((x: any) => x.abs_smd) }],
          }} />
        </Panel>
      </div>

      <Panel title="平均处理效应明细" subtitle="9 项比较经多重比较校正；pp 为百分点，USD 为人均收入">
        <Table size="small" pagination={false} rowKey={(r: any) => `${r.comparison}-${r.metric}`} dataSource={eff.effects}
          columns={[
            { title: '比较', dataIndex: 'comparison' },
            { title: '指标', dataIndex: 'metric' },
            { title: '效应', render: (_: any, r: any) => r.unit === 'pp' ? `${(r.ate * 100).toFixed(3)} pp` : usd(r.ate) },
            { title: '95% CI', render: (_: any, r: any) => r.unit === 'pp'
              ? `[${(r.ci_low * 100).toFixed(3)}, ${(r.ci_high * 100).toFixed(3)}]`
              : `[${usd(r.ci_low)}, ${usd(r.ci_high)}]` },
            { title: '校正 P 值', render: (_: any, r: any) => r.p_holm.toExponential(2) },
            { title: '', render: (_: any, r: any) => <Tag color={r.significant_holm ? 'green' : 'default'}>{r.significant_holm ? '显著' : '不显著'}</Tag> },
          ]} />
      </Panel>

      <div style={{ marginTop: 16 }}>
        <Panel title="异质性：历史商品偏好匹配（DEV 集）" subtitle="LPM/OLS + HC3；仅男士/女士邮件两臂；访问端 +5.93pp，收入端证据不足">
          <Table size="small" pagination={false} rowKey={(r: any) => `${r.metric}-${r.quantity}`} dataSource={het.preference_matching}
            columns={[
              { title: '指标', dataIndex: 'metric' },
              { title: '线性对比', dataIndex: 'quantity' },
              { title: '估计', render: (_: any, r: any) => r.unit === 'pp' ? `${(r.estimate * 100).toFixed(3)} pp` : usd(r.estimate) },
              { title: '95% CI', render: (_: any, r: any) => r.unit === 'pp'
                ? `[${(r.ci_low * 100).toFixed(3)}, ${(r.ci_high * 100).toFixed(3)}]`
                : `[${usd(r.ci_low)}, ${usd(r.ci_high)}]` },
              { title: '模型', dataIndex: 'model' },
              { title: '校正 P 值', render: (_: any, r: any) => r.p_adj_holm == null ? '—' : <Tag color={r.significant_holm ? 'green' : 'default'}>{r.p_adj_holm.toExponential(2)}</Tag> },
            ]} />
        </Panel>
      </div>
    </>}</Loading>
  </>
}
