import React, { useEffect, useState } from 'react'
import { Alert, Button, Card, Col, Descriptions, Divider, Drawer, Empty, Modal, Row, Select, Space, Table, Tag, message } from 'antd'
import { CopyOutlined, DeleteOutlined, DownloadOutlined, EyeOutlined, FilePdfOutlined, ReloadOutlined } from '@ant-design/icons'
import { apiDelete, apiDownloadUrl, apiGet, apiPost, getActiveExperiment } from '../api'

const ICONS: Record<string, string> = {
  marketing_executive_summary: '营销管理层摘要',
  marketing_experiment: '营销实验报告',
  marketing_budget_strategy: '营销预算策略报告',
}

function SnapshotChart({ chart }: { chart: any }) {
  const rows = chart?.rows || []
  const series = chart?.series || []
  if (!rows.length) return <Empty description="当前数据集无足够数据绘制图表" image={Empty.PRESENTED_IMAGE_SIMPLE} />
  const W = 560, H = 150, P = 26
  const vals = rows.flatMap((r: any) => series.map((s: any) => Number(r[s.key])).filter((v: number) => Number.isFinite(v)))
  const max = Math.max(1, ...vals)
  const xAt = (i: number) => P + (i + 0.5) * (W - 2 * P) / rows.length
  const yAt = (v: number) => H - P - (Number(v) / max) * (H - 2 * P)
  return <div style={{ textAlign: 'center' }}>
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', maxWidth: 620, height: 165 }}>
      <line x1={P} y1={H - P} x2={W - P} y2={H - P} stroke="#CBD5E1" />
      {series.map((s: any, si: number) => rows.map((r: any, i: number) => {
        const bw = (W - 2 * P) / rows.length / (series.length + 1)
        const x = xAt(i) - bw * series.length / 2 + si * bw
        const y = yAt(r[s.key] ?? 0)
        return <rect key={`${s.key}-${i}`} x={x} y={y} width={bw * 0.8} height={Math.max(0, H - P - y)}
          fill={['#7C3AED', '#2454D7', '#0D9488'][si % 3]} />
      }))}
      {rows.map((r: any, i: number) => <text key={i} x={xAt(i)} y={H - 8} fontSize={9} fill="#64748B"
        textAnchor="middle">{String(r.label).slice(-14)}</text>)}
      {series.map((s: any, i: number) => <text key={s.key} x={P + i * 130} y={14} fontSize={10}
        fill={['#7C3AED', '#2454D7', '#0D9488'][i % 3]}>{s.label}</text>)}
    </svg>
    <div style={{ fontSize: 11, color: '#64748B' }}>{chart.title}</div>
  </div>
}

export function Reports() {
  const [catalog, setCatalog] = useState<any>(null)
  const [type, setType] = useState('marketing_executive_summary')
  const [budgetShare, setBudgetShare] = useState(0.2)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [preview, setPreview] = useState<any>(null)
  const [open, setOpen] = useState(false)
  const reload = () => apiGet('/data/reports/catalog').then(setCatalog).catch(e => setErr(e.message))
  useEffect(() => { reload() }, [])

  const act = async (fn: () => Promise<any>, msg: string) => {
    setErr('')
    try { await fn(); message.success(msg); reload() } catch (e: any) { setErr(e.message || String(e)) }
  }
  const generate = async () => {
    setBusy(true); setErr('')
    try {
      await apiPost('/data/reports/generate', {
        report_type: type, budget_share: budgetShare,
        experiment_id: getActiveExperiment() || undefined,
      })
      message.success('营销报告已生成并固化快照'); reload()
    } catch (e: any) { setErr(e.message || String(e)) } finally { setBusy(false) }
  }
  const templates = catalog?.templates || {}

  return <div>
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
      <div><h2 style={{ margin: 0 }}>营销报告中心</h2>
        <div style={{ color: '#64748B', fontSize: 13 }}>公共报告框架 · Hillstrom 独立业务模板 · USD · 数据集能力门控</div></div>
      <Button icon={<ReloadOutlined />} onClick={reload}>刷新</Button>
    </div>
    {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 12 }} />}
    <Card size="small" title="快速生成" style={{ marginBottom: 12 }}>
      <Row gutter={[12, 12]}>
        {Object.entries(templates).map(([k, t]: [string, any]) => <Col xs={24} md={8} key={k}>
          <Card hoverable size="small" onClick={() => setType(k)}
            style={{ borderColor: type === k ? '#7C3AED' : undefined, background: type === k ? '#F3EEFF' : undefined }}>
            <b>{t.title}</b><div style={{ fontSize: 12, color: '#64748B' }}>{t.pages} · {t.desc}</div>
          </Card>
        </Col>)}
      </Row>
      <Divider orientation="left" style={{ margin: '12px 0' }}>报告参数</Divider>
      <Space wrap>
        <span>预算占比（情景假设）</span>
        <Select value={budgetShare} onChange={setBudgetShare} style={{ width: 120 }}
          options={[0.1, 0.2, 0.3, 0.5].map(v => ({ label: `${v * 100}%`, value: v }))} />
        <Button type="primary" loading={busy} onClick={generate}>生成报告</Button>
      </Space>
    </Card>
    <Card size="small" title="最近生成的报告" extra={<span style={{ color: '#64748B', fontSize: 12 }}>生成时快照，不随活动数据集重算</span>}>
      <Table size="small" pagination={false} rowKey="report_id" dataSource={catalog?.recent_reports || []}
        columns={[
          { title: '报告名称', dataIndex: 'report_name' },
          { title: '模板', dataIndex: 'report_type', render: (v: string) => ICONS[v] || v },
          { title: '数据集版本', render: (_: any, r: any) => `${r.dataset_id} · v${r.dataset_version}` },
          { title: '因果声明', render: (_: any, r: any) => <Tag color={r.causal_claim_allowed ? 'green' : 'orange'}>
            {r.causal_claim_allowed ? '实验设计支持' : '禁止因果收益'}</Tag> },
          { title: '生成时间', dataIndex: 'created_at' },
          { title: '操作', render: (_: any, r: any) => <Space size={4}>
            <Button size="small" icon={<EyeOutlined />} onClick={async () => {
              const d = await apiGet(`/data/reports/${r.report_id}`); setPreview(d); setOpen(true)
            }}>预览</Button>
            <a href={apiDownloadUrl(`/data/reports/${r.report_id}/download`, { format: 'pdf' })} download>
              <Button size="small" icon={<FilePdfOutlined />}>PDF</Button></a>
            <a href={apiDownloadUrl(`/data/reports/${r.report_id}/download`, { format: 'xlsx' })} download>
              <Button size="small" icon={<DownloadOutlined />}>Excel</Button></a>
            <a href={apiDownloadUrl(`/data/reports/${r.report_id}/download`, { format: 'csv' })} download>
              <Button size="small">CSV</Button></a>
            <Button size="small" icon={<CopyOutlined />}
              onClick={() => act(() => apiPost(`/data/reports/${r.report_id}/copy`, {}), '已复制快照')} />
            <Button size="small" danger icon={<DeleteOutlined />}
              onClick={() => Modal.confirm({ title: '删除报告快照？', onOk: () => act(() => apiDelete(`/data/reports/${r.report_id}`), '已删除') })} />
          </Space> },
        ]} />
    </Card>
    <Drawer title={preview?.report_name || '报告预览'} width={860} open={open} onClose={() => setOpen(false)}>
      {preview && <div>
        <Descriptions size="small" bordered column={2} style={{ marginBottom: 10 }}>
          <Descriptions.Item label="报告编号">{preview.report_id}</Descriptions.Item>
          <Descriptions.Item label="数据集与版本">{preview.dataset_id} · v{preview.dataset_version}</Descriptions.Item>
          <Descriptions.Item label="生成时间">{preview.created_at}</Descriptions.Item>
          <Descriptions.Item label="因果准入">{preview.causal_claim_allowed ? '允许（实验设计支持）' : '禁止'}</Descriptions.Item>
        </Descriptions>
        <Alert type="info" showIcon style={{ marginBottom: 10 }} message={preview.source_of_truth}
          description={preview.conclusions_snapshot?.gating?.allowed_conclusions} />
        {(preview.pages || []).map((page: any, pi: number) => <Card key={pi} size="small" title={page.title} style={{ marginBottom: 10 }}>
          {(page.sections || []).map((sec: any, si: number) => <div key={si} style={{ marginBottom: 8 }}>
            {sec.heading && <Divider orientation="left" style={{ margin: '6px 0' }}>{sec.heading}</Divider>}
            {sec.type === 'kpi' && <Row gutter={[8, 8]}>{(sec.items || []).map((it: any, ii: number) => <Col span={4} key={ii}>
              <div style={{ border: '1px solid #E2E8F0', background: '#F8FAFC', borderRadius: 6, padding: 8 }}>
                <div style={{ fontSize: 11, color: '#64748B' }}>{it.label}</div>
                <div style={{ fontSize: 15, fontWeight: 600 }}>{it.value}</div>
              </div>
            </Col>)}</Row>}
            {sec.type === 'text' && <div style={{ fontSize: 13, lineHeight: 1.7 }}>{sec.body}</div>}
            {sec.type === 'table' && <Table size="small" pagination={false} rowKey={(_, i) => String(i)}
              dataSource={(sec.rows || []).map((r: any[]) => Object.fromEntries((sec.headers || []).map((h: string, j: number) => [h, r[j]])))}
              columns={(sec.headers || []).map((h: string) => ({ title: h, dataIndex: h, render: (v: any) => v ?? '—' }))} />}
            {sec.type === 'chart' && <SnapshotChart chart={(preview.chart_data_snapshot?.charts || [])[sec.index || 0]} />}
            {sec.type === 'boundary' && <Alert type="warning" showIcon message="数据与结论边界"
              description={<ul style={{ margin: 0, paddingInlineStart: 18 }}>{(sec.items || []).map((x: string, j: number) => <li key={j}>{x}</li>)}</ul>} />}
          </div>)}
        </Card>)}
      </div>}
    </Drawer>
  </div>
}
