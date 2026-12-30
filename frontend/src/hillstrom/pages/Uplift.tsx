import React, { useEffect, useState } from 'react'
import { Alert, Button, Form, Input, InputNumber, Radio, Select, Table, Upload, message } from 'antd'
import { apiGet, apiPost, usd } from '../api'
import { Kpi, Panel, RiskBanner } from '../components'

const REQUIRED = ['customer_id', 'recency', 'history', 'mens', 'womens', 'zip_code', 'newbie', 'channel']

function parseCsv(text: string): any[] {
  const lines = text.trim().split(/\r?\n/)
  const head = lines[0].split(',').map(s => s.trim())
  return lines.slice(1).filter(Boolean).map(line => {
    const vals = line.split(',').map(s => s.trim())
    const obj: any = {}
    head.forEach((h, i) => { obj[h] = vals[i] })
    return obj
  })
}

export const Uplift: React.FC = () => {
  const [single, setSingle] = useState<any>(null)
  const [batch, setBatch] = useState<any>(null)
  const [err, setErr] = useState('')
  const [val, setVal] = useState<any>(null)
  const [loading, setLoading] = useState(false)

  const submitSingle = async (v: any) => {
    setErr(''); setLoading(true)
    try { setSingle(await apiPost('/uplift/predict', v)) }
    catch (e: any) { setErr(e.message) }
    finally { setLoading(false) }
  }

  const submitBatch = async (file: File) => {
    setErr(''); setLoading(true)
    try {
      const rows = parseCsv(await file.text())
      const validation = await apiPost('/data/validate', { dataset_type: 'customers', rows })
      setVal(validation)
      setBatch(await apiPost('/uplift/batch', { customers: rows, sort_by: 'rank_score' }))
      message.success(`已完成 ${rows.length} 位客户评分`)
    } catch (e: any) { setErr(e.message) }
    finally { setLoading(false) }
    return false
  }

  return <>
    <h1 className="hs-page-title">客户增量预测</h1>
    <div className="hs-page-desc">新客户评分仅使用实验前 7 个字段；结果为模型估计分数与辅助排序，不继承历史实验因果收益。</div>
    <div className="hs-info">
      <strong>产品原则：</strong>模型建议仅用于辅助筛选，历史保留样本尚未显示该模型优于传统历史消费排序。请勿将单客输出解释为已观测的个人因果效果。
    </div>
    <RiskBanner notes={[
      '单客预测不能解释为已观测的个人因果效果；新客户评分不得套用历史实验的因果收益或预算结论。',
      '外部 customer_id 用于去重与追踪，不得填入原始 row_id。',
      '单封触达成本与商品毛利率情景不适用于新客户评分批次。',
    ]} />
    {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 16 }} />}

    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, marginBottom: 16 }}>
      <Panel title="单笔客户评估" subtitle="仅接受实验前字段；segment / visit / conversion / spend 严格禁止">
        <Form layout="vertical" onFinish={submitSingle} initialValues={{ recency: 6, history: 158.11, mens: 1, womens: 0, zip_code: 'Suburban', newbie: 0, channel: 'Web' }}>
          <Form.Item name="customer_id" label="外部客户 ID" rules={[{ required: true }]}><Input placeholder="CUST-00001" /></Form.Item>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <Form.Item name="recency" label="距最近购买（月，1-12）" rules={[{ required: true }]}><InputNumber min={1} max={12} style={{ width: '100%' }} /></Form.Item>
            <Form.Item name="history" label="历史消费金额（USD）" rules={[{ required: true }]}><InputNumber min={0.01} step={10} style={{ width: '100%' }} /></Form.Item>
            <Form.Item name="mens" label="买过男士商品（非性别）"><Radio.Group options={[{ label: '否', value: 0 }, { label: '是', value: 1 }]} /></Form.Item>
            <Form.Item name="womens" label="买过女士商品（非性别）"><Radio.Group options={[{ label: '否', value: 0 }, { label: '是', value: 1 }]} /></Form.Item>
            <Form.Item name="zip_code" label="地区类型"><Select options={['Urban', 'Suburban', 'Rural'].map(x => ({ value: x, label: x }))} /></Form.Item>
            <Form.Item name="channel" label="历史渠道"><Select options={['Web', 'Phone', 'Multichannel'].map(x => ({ value: x, label: x }))} /></Form.Item>
            <Form.Item name="newbie" label="近 12 个月新客"><Radio.Group options={[{ label: '否', value: 0 }, { label: '是', value: 1 }]} /></Form.Item>
          </div>
          <Button type="primary" htmlType="submit" loading={loading}>生成估计结果</Button>
        </Form>
        {single && <div style={{ marginTop: 16 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 10, marginBottom: 10 }}>
            <Kpi title="自然购买概率" value={`${(single.customer.conversion_probability.no_email * 100).toFixed(3)}%`} />
            <Kpi title="男士邮件后概率" value={`${(single.customer.conversion_probability.mens_email * 100).toFixed(3)}%`} />
            <Kpi title="女士邮件后概率" value={`${(single.customer.conversion_probability.womens_email * 100).toFixed(3)}%`} />
          </div>
          <Table size="small" pagination={false} rowKey="key" dataSource={[
            { key: 'm4p_mens', name: 'M4-P 估计男士增量收入', value: usd(single.customer.model_estimated_incremental_revenue_usd.mens_email) },
            { key: 'm4p_womens', name: 'M4-P 估计女士增量收入', value: usd(single.customer.model_estimated_incremental_revenue_usd.womens_email) },
            { key: 'm7a', name: 'Two-Part 估计增量', value: usd(single.customer.model_estimated_incremental_revenue_usd.two_part_mens) },
            { key: 'm6l', name: '分臂 T-Learner 估计增量', value: usd(single.customer.model_estimated_incremental_revenue_usd.t_learner_mens) },
            { key: 'rank', name: '辅助排序分', value: single.customer.rank_score.toFixed(6) },
          ]} columns={[{ title: '指标', dataIndex: 'name' }, { title: '估计值', dataIndex: 'value' }]} />
          <div className="hs-footnote">{single.model_estimated_action_note}</div>
        </div>}
      </Panel>

      <Panel title="批量客户增量排序" subtitle="上传含以下 8 列的 CSV：customer_id, recency, history, mens, womens, zip_code, newbie, channel">
        <Upload.Dragger accept=".csv" showUploadList={false} beforeUpload={submitBatch}>
          <p style={{ fontSize: 15, margin: '14px 0 6px' }}>点击或拖拽 CSV 文件到此处</p>
          <p style={{ fontSize: 12, color: '#64748B' }}>单次上限 50,000 行；含禁止字段或重复 ID 将被拒绝</p>
        </Upload.Dragger>
        <div style={{ marginTop: 12 }}>
          <a href="/api/v1/hillstrom/data/templates/customers" download>下载新客户 CSV 模板</a>
        </div>
        {val && <Alert type="success" showIcon style={{ marginTop: 12 }} message={`校验通过，共 ${val.n_rows} 行`} />}
        {batch && <div style={{ marginTop: 12 }}>
          <div className="hs-footnote">批次 {batch.run_id} · 按 {batch.sort_by} 降序（同分按 customer_id 升序）</div>
          <Table size="small" pagination={{ pageSize: 6 }} rowKey="customer_id" dataSource={batch.customers}
            columns={[
              { title: '排名', render: (_: any, __: any, i: number) => i + 1, width: 60 },
              { title: 'customer_id', dataIndex: 'customer_id' },
              { title: '历史消费', render: (_: any, r: any) => usd(r.history_spend_usd, 2) },
              { title: '辅助排序分', render: (_: any, r: any) => r.rank_score.toFixed(6) },
              { title: '估计男士增量', render: (_: any, r: any) => usd(r.model_estimated_incremental_revenue_usd.mens_email) },
            ]} />
        </div>}
      </Panel>
    </div>

    <Panel title="冻结模型一致性校验" subtitle="独立模型目录重算保留样本 18 列预测，与研究冻结预测逐列比对">
      <ModelConsistency />
    </Panel>
  </>
}

const ModelConsistency: React.FC = () => {
  const [d, setD] = useState<any>(null)
  useEffect(() => { apiGet('/uplift/validation').then(setD).catch(() => setD(null)) }, [])
  if (!d) return <div className="hs-footnote">加载中...</div>
  return <div>
    <div className="hs-footnote">
      模型版本 {d.version.model_version} · 比对 {d.compared_columns} 列 · 最大绝对误差 <strong>{d.max_abs_diff}</strong> · 结论：{d.consistent ? '完全一致 ✅' : '存在差异'}
    </div>
    <div className="hs-footnote">SHA256 {d.version.model_sha256}</div>
  </div>
}
