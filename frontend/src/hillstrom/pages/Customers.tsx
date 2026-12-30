import React, { useEffect, useState } from 'react'
import { Alert, Button, InputNumber, Select, Table } from 'antd'
import { apiGet, pct, usd } from '../api'
import { Chart, Kpi, Loading, Panel, RiskBanner } from '../components'

export const Customers: React.FC = () => {
  const [f, setF] = useState<any>({ split: 'full', channel: undefined, zip_code: undefined })
  const [profile, setProfile] = useState<any>(null)
  const [seg, setSeg] = useState<any>(null)
  const [err, setErr] = useState('')
  const load = () => {
    setErr('')
    Promise.all([apiGet('/customers/profile', f), apiGet('/customers/segments', f)])
      .then(([p, s]) => { setProfile(p.profile); setSeg(s) })
      .catch(e => setErr(e.message))
  }
  useEffect(load, [])
  const set = (k: string, v: any) => setF((prev: any) => ({ ...prev, [k]: v }))

  return <>
    <h1 className="hs-page-title">客户分析</h1>
    <div className="hs-page-desc">基于实验前特征的客群画像与探索性分组；自定义分组不沿用预注册检验结论。</div>
    <RiskBanner notes={[
      'mens / womens 为历史商品购买记录，不代表客户性别；history_segment 仅用于描述与审计。',
      '自定义探索性分组不直接沿用原有预注册检验结论；稀疏事件分组会显示提示。',
    ]} />

    <div className="hs-filter">
      <div><div className="hs-kpi-title">样本范围</div>
        <Select value={f.split} onChange={v => set('split', v)} style={{ width: 120 }}
          options={[{ value: 'full', label: '全量' }, { value: 'dev', label: '开发集' }, { value: 'test', label: '保留集' }]} />
      </div>
      <div><div className="hs-kpi-title">历史消费下限</div><InputNumber placeholder="USD" min={0} onChange={v => set('history_min', v)} style={{ width: 120 }} /></div>
      <div><div className="hs-kpi-title">历史消费上限</div><InputNumber placeholder="USD" min={0} onChange={v => set('history_max', v)} style={{ width: 120 }} /></div>
      <div><div className="hs-kpi-title">购买间隔上限（月）</div><InputNumber placeholder="1-12" min={1} max={12} onChange={v => set('recency_max', v)} style={{ width: 120 }} /></div>
      <div><div className="hs-kpi-title">历史渠道</div>
        <Select allowClear placeholder="全部" onChange={v => set('channel', v)} style={{ width: 140 }}
          options={['Web', 'Phone', 'Multichannel'].map(x => ({ value: x, label: x }))} />
      </div>
      <div><div className="hs-kpi-title">地区</div>
        <Select allowClear placeholder="全部" onChange={v => set('zip_code', v)} style={{ width: 120 }}
          options={['Urban', 'Suburban', 'Rural'].map(x => ({ value: x, label: x }))} />
      </div>
      <Button type="primary" onClick={load}>应用筛选</Button>
    </div>
    {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 16 }} />}

    <Loading loading={!profile}>{profile && seg && <>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 14, marginBottom: 16 }}>
        <Kpi title="筛选客户规模" value={seg.segment.n.toLocaleString()} hint={`占全量 ${pct(seg.segment.share_of_full)}`} />
        <Kpi title="平均历史消费" value={usd(seg.segment.mean_history_usd, 2)} hint="过去一年消费金额" />
        <Kpi title="平均购买间隔" value={seg.segment.mean_recency_months?.toFixed(2) || 'N/A'} hint="单位：月" />
        <Kpi title="购买转化率" value={pct(seg.segment.conversion_rate)} hint={`购买事件 ${seg.segment.conversions} 次`} />
      </div>
      {seg.segment.sparse_event_warning && <Alert type="warning" showIcon message={seg.segment.sparse_event_note} style={{ marginBottom: 16 }} />}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, marginBottom: 16 }}>
        <Panel title="历史消费分档分布" subtitle="仅用于描述与审计，不进入冻结 9 列特征">
          <Chart option={{
            tooltip: { trigger: 'axis' },
            grid: { left: 48, right: 16, top: 28, bottom: 56 },
            xAxis: { type: 'category', data: profile.distributions.history_segment.map((x: any) => x.value), axisLabel: { rotate: 30, fontSize: 10 } },
            yAxis: { type: 'value', name: '人数' },
            series: [{ type: 'bar', barWidth: 24, data: profile.distributions.history_segment.map((x: any) => x.n) }],
          }} />
        </Panel>
        <Panel title="客群商品偏好与渠道" subtitle="商品偏好由 mens / womens 组合得出，不代表客户性别">
          <Chart option={{
            tooltip: { trigger: 'item' },
            legend: { bottom: 0 },
            series: [
              { type: 'pie', radius: ['35%', '62%'], center: ['30%', '48%'],
                data: profile.distributions.product_preference.map((x: any) => ({ name: x.value, value: x.n })) },
              { type: 'pie', radius: ['35%', '62%'], center: ['72%', '48%'],
                data: profile.distributions.channel.map((x: any) => ({ name: x.value, value: x.n })) },
            ],
          }} />
        </Panel>
      </div>

      <Panel title="筛选客群按实验组表现" subtitle="探索性描述；稀疏分组请谨慎解读">
        <Table size="small" pagination={false} rowKey="segment" dataSource={Object.entries(seg.segment.by_segment).map(([k, v]: any) => ({ segment: k, ...v }))}
          columns={[
            { title: '实验组', dataIndex: 'segment' },
            { title: '人数', dataIndex: 'n' },
            { title: '访问率', render: (_: any, r: any) => pct(r.visit_rate) },
            { title: '购买转化率', render: (_: any, r: any) => pct(r.conversion_rate) },
            { title: '人均收入', render: (_: any, r: any) => usd(r.rpu_usd) },
          ]} />
      </Panel>
    </>}</Loading>
  </>
}
