import React, { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Alert, Button, Card, Col, Descriptions, Divider, Form, Input, InputNumber, Modal, Popconfirm,
  Row, Select, Space, Statistic, Steps, Table, Tabs, Tag, Tooltip, Upload, message,
} from 'antd'
import {
  ArrowRightOutlined, CheckCircleOutlined, CloudUploadOutlined, DatabaseOutlined,
  DownloadOutlined, ExperimentOutlined, FileExcelOutlined, HistoryOutlined, PlusOutlined,
  ReloadOutlined, SafetyCertificateOutlined, TeamOutlined, WarningOutlined,
} from '@ant-design/icons'
import { ApiError, apiDownloadUrl, apiForm, apiGet, apiPost, apiUpload, getActiveDataset, setActiveDataset, usd } from '../api'

type Dataset = {
  dataset_id: string; name: string; dataset_type: string; display_class: string
  status: string; read_only: boolean; business_cutoff: string | null
  active_version: number; created_at: string; versions: { version: number; created_at: string; note: string; digest: string }[]
}

type Preview = {
  import_id: string; import_type: string; filename: string; n_rows: number; n_errors: number
  base_dataset_version: number; issues: { level: string; rule: string; detail: string; row_no?: number }[]
  diagnostics: any; import_status: string
}

const IMPORT_LABEL: Record<string, string> = {
  customers: '导入客户名单', experiment_assignment: '导入营销实验', experiment_results: '更新实验结果',
}

export function DataManagement() {
  const navigate = useNavigate()
  const [messageApi, ctxHolder] = message.useMessage()
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [activeId, setActiveId] = useState<string>(getActiveDataset() || 'demo')
  const [selectedId, setSelectedId] = useState<string>(activeId)
  const [tab, setTab] = useState('assets')
  const [metrics, setMetrics] = useState<any>(null)
  const [quality, setQuality] = useState<any>(null)
  const [imports, setImports] = useState<any[]>([])
  const [experiments, setExperiments] = useState<any[]>([])
  const [applicability, setApplicability] = useState<any>(null)
  const [lastScoring, setLastScoring] = useState<any>(null)
  const [scoringResult, setScoringResult] = useState<any>(null)
  const [budgetShare, setBudgetShare] = useState<number>(0.20)
  const [maxContacts, setMaxContacts] = useState<number | null>(null)
  const [grossMargin, setGrossMargin] = useState<number>(0.40)
  const [sendCost, setSendCost] = useState<number>(0.05)
  const [busy, setBusy] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [createName, setCreateName] = useState('')
  const [createType, setCreateType] = useState<'customers' | 'experiment' | 'demo_copy'>('customers')
  const [importOpen, setImportOpen] = useState(false)
  const [importType, setImportType] = useState<'customers' | 'experiment_assignment' | 'experiment_results'>('customers')
  const [file, setFile] = useState<File | null>(null)
  const [meta, setMeta] = useState({
    experiment_id: '', experiment_name: '', assignment_method: 'randomized',
    assignment_evidence: '', observation_window_days: 14, business_cutoff: '',
    cost_assumption_usd: 0.05,
  })
  const [preview, setPreview] = useState<Preview | null>(null)
  const [step, setStep] = useState(0)

  const current = datasets.find(d => d.dataset_id === selectedId) || datasets[0]
  const isDemo = current?.display_class === 'historical_demo'
  const isCustomers = current?.display_class === 'customers'
  const isExperiment = current?.display_class === 'experiment'

  const reload = useCallback(async () => {
    const r = await apiGet<any>('/data/datasets')
    setDatasets(r.datasets || [])
    setActiveId(r.active_dataset_id || 'demo')
    if (!selectedId || !(r.datasets || []).some((d: Dataset) => d.dataset_id === selectedId)) {
      setSelectedId(r.active_dataset_id || 'demo')
    }
  }, [selectedId])

  useEffect(() => { reload().catch((e: any) => messageApi.error(e.message)) }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!current) return
    const id = current.dataset_id
    apiGet(`/data/datasets/${id}/metrics`).then(setMetrics).catch(() => setMetrics(null))
    apiGet(`/data/datasets/${id}/quality`).then(setQuality).catch(() => setQuality(null))
    apiGet(`/data/datasets/${id}/imports`).then(r => setImports(r.imports || [])).catch(() => setImports([]))
    apiGet(`/data/datasets/${id}/experiments`).then(r => setExperiments(r.experiments || [])).catch(() => setExperiments([]))
    apiGet(`/data/datasets/${id}/applicability`).then(setApplicability).catch(() => setApplicability(null))
    apiGet(`/data/datasets/${id}/scoring`).then(r => setLastScoring(r.run)).catch(() => setLastScoring(null))
    setScoringResult(null)
  }, [current?.dataset_id, current?.active_version]) // eslint-disable-line react-hooks/exhaustive-deps

  const switchDataset = async (id: string) => {
    try {
      await apiPost(`/data/datasets/${id}/activate`, {})
      setActiveDataset(id)
      setSelectedId(id)
      setActiveId(id)
      messageApi.success('已切换当前活动数据集，业务模块将读取新数据集')
      window.location.reload()
    } catch (e: any) { messageApi.error(e.message) }
  }

  const doCreate = async () => {
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('dataset_name', createName.trim() || (createType === 'customers' ? '自有客户名单' : '自有营销实验'))
      fd.append('dataset_type', createType)
      const body = await apiForm<any>('/data/datasets', fd)
      setActiveDataset(body.dataset.dataset_id)
      setCreateOpen(false)
      setCreateName('')
      messageApi.success('已创建并切换到新数据集')
      window.location.reload()
    } catch (e: any) { messageApi.error(e.message) }
    finally { setBusy(false) }
  }

  const openImport = (type: typeof importType) => {
    setImportType(type)
    setFile(null)
    setPreview(null)
    setStep(0)
    setImportOpen(true)
  }

  const doPreview = async () => {
    if (!file || !current) return
    setBusy(true)
    try {
      const form = new FormData()
      form.append('dataset_id', current.dataset_id)
      form.append('import_type', importType)
      form.append('filename', file.name)
      form.append('experiment_meta', JSON.stringify({
        ...meta,
        observation_window_days: Number(meta.observation_window_days) || 14,
        cost_assumption_usd: Number(meta.cost_assumption_usd) || 0.05,
      }))
      form.append('file', file)
      const p = await apiUpload<Preview>(form)
      setPreview(p)
      setStep(1)
    } catch (e: any) { messageApi.error(e.message) }
    finally { setBusy(false) }
  }

  const doConfirm = async () => {
    if (!preview || !current) return
    setBusy(true)
    try {
      await apiPost('/data/imports/confirm', { dataset_id: current.dataset_id, import_id: preview.import_id })
      messageApi.success(`已确认导入并生成 v${current.active_version + 1}`)
      setImportOpen(false)
      await reload()
      window.dispatchEvent(new Event('decisionflow-dataset-change'))
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 409) {
        messageApi.error(`版本冲突：${e.message}；已关闭旧预览，请重新上传`)
        setImportOpen(false)
        setPreview(null)
      } else messageApi.error(e.message)
    } finally { setBusy(false) }
  }

  const doScore = async () => {
    if (!current) return
    setBusy(true)
    try {
      const r = await apiPost<any>(`/data/datasets/${current.dataset_id}/scoring`, {
        budget_share: budgetShare, budget_max_contacts: maxContacts,
        gross_margin: grossMargin, send_cost_usd: sendCost,
      })
      setScoringResult(r)
      messageApi.success('冻结模型评分与触达建议已生成')
    } catch (e: any) { messageApi.error(e.message) }
    finally { setBusy(false) }
  }

  const doRollback = async (version: number) => {
    if (!current) return
    try {
      await apiPost(`/data/datasets/${current.dataset_id}/rollback`, { version })
      messageApi.success(`已回滚至 v${version}`)
      window.location.reload()
    } catch (e: any) { messageApi.error(e.message) }
  }

  if (!current) return <div>正在加载数据集…</div>

  const summary = scoringResult?.summary
  const run = scoringResult?.run || lastScoring

  return (
    <div>
      {ctxHolder}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 16 }}>
        <div>
          <h2 className="hs-page-title">营销数据管理</h2>
          <div className="hs-page-desc">管理营销客户、实验分组、结果更新及模型适用性 · 与 Olist 工作空间数据与模型完全隔离</div>
        </div>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>新建数据集</Button>
      </div>

      <div className="hs-filter">
        <div><div className="hs-kpi-title">当前数据集</div>
          <Select style={{ minWidth: 340 }} value={selectedId} onChange={setSelectedId}
            options={datasets.map(d => ({ value: d.dataset_id, label: `${d.name} · v${d.active_version}${d.read_only ? '（只读演示）' : ''}` }))} />
        </div>
        {selectedId !== activeId && <Button onClick={() => switchDataset(selectedId)}>设为活动数据集</Button>}
        <Button icon={<ReloadOutlined />} onClick={() => reload()}>刷新</Button>
        <Tag color={current.read_only ? 'default' : 'purple'}>{current.read_only ? '只读演示' : current.display_class === 'customers' ? '自有客户名单' : current.display_class === 'experiment' ? '自有营销实验' : '营销实验演示副本'}</Tag>
      </div>

      <Row gutter={12} style={{ marginBottom: 16 }}>
        <Col span={6}><div className="hs-kpi"><div className="hs-kpi-title">客户 / 实验记录</div>
          <div className="hs-kpi-value">{metrics?.n_customers ?? '—'}</div>
          <div className="hs-kpi-hint">当前数据集 · v{current.active_version}</div></div></Col>
        <Col span={6}><div className="hs-kpi"><div className="hs-kpi-title">实验数量</div>
          <div className="hs-kpi-value">{metrics?.n_experiments ?? '—'}</div>
          <div className="hs-kpi-hint">货币单位：USD（美元）</div></div></Col>
        <Col span={6}><div className="hs-kpi"><div className="hs-kpi-title">观察窗口</div>
          <div className="hs-kpi-value">{metrics?.observation_window_days ?? '—'}<span className="hs-kpi-unit">天</span></div>
          <div className="hs-kpi-hint">未成熟窗口不按未购买处理</div></div></Col>
        <Col span={6}><div className="hs-kpi"><div className="hs-kpi-title">模型状态</div>
          <div className="hs-kpi-value" style={{ fontSize: 16 }}>{metrics?.model_status || '冻结'}</div>
          <div className="hs-kpi-hint">hillstrom_frozen_v1 · SHA256 锁定</div></div></Col>
      </Row>

      <Row gutter={12} style={{ marginBottom: 16 }}>
        <Col span={8}><Card className="hs-card" size="small" title={<Space><TeamOutlined />导入客户名单</Space>}
          extra={<a href={apiDownloadUrl('/data/templates/customers')} download><FileExcelOutlined /> 模板</a>}>
          <div style={{ fontSize: 12, color: '#64748B', minHeight: 66, lineHeight: 1.7 }}>
            批量增量预测 · 生成建议触达名单 · 按预算导出营销执行清单。仅允许 7 项实验前建模字段与外部 customer_id。
          </div>
          <Button type="primary" block disabled={!isCustomers || current.read_only}
            onClick={() => openImport('customers')}>开始导入</Button>
          {!isCustomers && <div className="hs-footnote">请先创建「自有客户评分数据集」</div>}
        </Card></Col>
        <Col span={8}><Card className="hs-card" size="small" title={<Space><ExperimentOutlined />导入营销实验</Space>}
          extra={<a href={apiDownloadUrl('/data/templates/experiment')} download><FileExcelOutlined /> 模板</a>}>
          <div style={{ fontSize: 12, color: '#64748B', minHeight: 66, lineHeight: 1.7 }}>
            评估营销效果 · 比较实验方案 · 检查 SRM、协变量平衡与随机分配证据来源。
          </div>
          <Button type="primary" block disabled={!isExperiment || current.read_only}
            onClick={() => openImport('experiment_assignment')}>开始导入</Button>
          {!isExperiment && <div className="hs-footnote">请先创建「自有营销实验数据集」</div>}
        </Card></Col>
        <Col span={8}><Card className="hs-card" size="small" title={<Space><CloudUploadOutlined />更新实验结果</Space>}>
          <div style={{ fontSize: 12, color: '#64748B', minHeight: 66, lineHeight: 1.7 }}>
            追踪实验表现 · 补充转化记录 · 区分观察中、结果缺失与已观测购买/未购买。
          </div>
          <Button type="primary" block disabled={!(isExperiment || current.dataset_type === 'demo_copy') || current.read_only}
            onClick={() => openImport('experiment_results')}>选择实验</Button>
        </Card></Col>
      </Row>

      {isCustomers && (
        <Card className="hs-card" size="small" title={<Space><SafetyCertificateOutlined />新客户评分与预算触达建议</Space>}
          style={{ marginBottom: 16 }}>
          <Row gutter={12} style={{ marginBottom: 12 }}>
            <Col span={4}><div className="hs-kpi-title">预算占比</div>
              <Select style={{ width: '100%' }} value={budgetShare} onChange={v => { setBudgetShare(v); setMaxContacts(null) }}
                options={[0.10, 0.20, 0.30, 0.50, 1.00].map(v => ({ value: v, label: `${(v * 100).toFixed(0)}%` }))} /></Col>
            <Col span={4}><div className="hs-kpi-title">或直接指定触达人数</div>
              <InputNumber style={{ width: '100%' }} min={1} placeholder="留空按占比" value={maxContacts ?? undefined}
                onChange={v => setMaxContacts(v ? Number(v) : null)} /></Col>
            <Col span={3}><div className="hs-kpi-title">毛利率 g（假设）</div>
              <InputNumber style={{ width: '100%' }} min={0} max={1} step={0.05} value={grossMargin}
                onChange={v => setGrossMargin(Number(v ?? 0.4))} /></Col>
            <Col span={3}><div className="hs-kpi-title">单封成本 USD（假设）</div>
              <InputNumber style={{ width: '100%' }} min={0} step={0.01} value={sendCost}
                onChange={v => setSendCost(Number(v ?? 0.05))} /></Col>
            <Col span={4} style={{ display: 'flex', alignItems: 'flex-end' }}>
              <Button type="primary" block loading={busy} onClick={doScore}>生成推荐触达名单</Button></Col>
            <Col span={6} style={{ display: 'flex', alignItems: 'flex-end', gap: 8 }}>
              {run && <a href={apiDownloadUrl(`/data/datasets/${current.dataset_id}/scoring/export.csv`, { run_id: run.run_id })} download>
                <Button icon={<DownloadOutlined />}>导出执行清单</Button></a>}
              <Button icon={<ArrowRightOutlined />} onClick={() => navigate('/hillstrom/lab')}>策略实验室</Button>
            </Col>
          </Row>
          {summary && <Row gutter={12}>
            <Col span={4}><Statistic title="客户总数" value={summary.n_customers} /></Col>
            <Col span={4}><Statistic title="预算触达上限" value={summary.budget_max_contacts} /></Col>
            <Col span={4}><Statistic title="推荐发送男士商品邮件" value={summary.recommended_mens_email} /></Col>
            <Col span={4}><Statistic title="推荐发送女士商品邮件" value={summary.recommended_womens_email} /></Col>
            <Col span={4}><Statistic title="推荐暂不触达" value={summary.recommended_no_contact} /></Col>
            <Col span={4}><Statistic title="模型估计净收益（USD）" value={summary.model_estimated_net_benefit_usd} precision={2} /></Col>
          </Row>}
          {applicability && <Alert style={{ marginTop: 12 }} type={applicability.applicable ? 'info' : 'warning'}
            showIcon message={`模型适用性：${applicability.status}`}
            description={`${applicability.note}${applicability.flags?.length ? `（提示：${applicability.flags.join(', ')}）` : ''}`} />}
          {summary && <div className="hs-warn" style={{ marginTop: 12, marginBottom: 0 }}>
            {summary.metric_definition}。单封成本与毛利率为情景假设，不属于企业真实成本；冻结模型迁移到新人群属于外推估计。
          </div>}
        </Card>
      )}

      <Tabs activeKey={tab} onChange={setTab} items={[
        { key: 'assets', label: '数据资产', children: <Card className="hs-card" size="small">
          <Descriptions size="small" column={2} items={[
            { key: 'id', label: '数据集标识', children: <span className="hs-mono">{current.dataset_id}</span> },
            { key: 'type', label: '业务类型', children: current.display_class },
            { key: 'version', label: '当前版本', children: `v${current.active_version}` },
            { key: 'cutoff', label: '业务截止时间', children: current.business_cutoff || '历史演示冻结' },
            { key: 'status', label: '处理状态', children: current.status },
            { key: 'digest', label: '内容摘要', children: <span className="hs-mono">{current.versions?.slice(-1)[0]?.digest?.slice(0, 16) || '—'}…</span> },
          ]} />
          <Divider style={{ margin: '12px 0' }} />
          <Space>
            <a href={apiDownloadUrl('/data/templates/customers')} download><Button size="small" icon={<DownloadOutlined />}>客户名单模板</Button></a>
            <a href={apiDownloadUrl('/data/templates/experiment')} download><Button size="small" icon={<DownloadOutlined />}>营销实验模板</Button></a>
            <Button size="small" icon={<ArrowRightOutlined />} onClick={() => navigate('/hillstrom/lab')}>跳转营销策略实验室</Button>
          </Space>
        </Card> },
        { key: 'imports', label: '导入记录', children: <Card className="hs-card" size="small">
          <Table size="small" rowKey="import_id" pagination={false} dataSource={imports} columns={[
            { title: '批次', dataIndex: 'import_id', render: (v: string) => <span className="hs-mono">{v}</span> },
            { title: '类型', dataIndex: 'import_type', render: (v: string) => IMPORT_LABEL[v] || v },
            { title: '文件', dataIndex: 'filename' },
            { title: '行数', dataIndex: 'n_rows' },
            { title: '基础版本', dataIndex: 'base_dataset_version' },
            { title: '错误数', dataIndex: 'n_errors' },
            { title: '状态', dataIndex: 'import_status', render: (v: string) => <Tag color={v === 'confirmed' ? 'green' : v === 'preview' ? 'orange' : 'default'}>{v}</Tag> },
            { title: '时间', dataIndex: 'created_at' },
          ]} />
        </Card> },
        { key: 'experiments', label: '实验管理', children: <Card className="hs-card" size="small">
          {experiments.length === 0 ? <div className="hs-page-desc">当前数据集尚无自有实验元数据；请通过「导入营销实验」创建。</div> :
            experiments.map((e: any) => <div key={e.meta?.experiment_id} style={{ marginBottom: 16 }}>
              <Descriptions size="small" bordered column={3} title={`${e.meta?.experiment_name || e.meta?.experiment_id}`} items={[
                { key: 'id', label: '实验 ID', children: e.meta?.experiment_id },
                { key: 'method', label: '分配方式', children: e.meta?.assignment_method },
                { key: 'evidence', label: '随机证据来源', children: e.meta?.assignment_evidence || '未提供' },
                { key: 'window', label: '观察窗口', children: `${e.meta?.observation_window_days} 天` },
                { key: 'cutoff', label: '业务截止时间', children: e.meta?.business_cutoff || '—' },
                { key: 'currency', label: '币种 / 成本假设', children: `${e.meta?.currency || 'USD'} / ${usd(e.meta?.cost_assumption_usd, 2)}` },
              ]} />
              {e.statistics?.group_metrics && <Table size="small" style={{ marginTop: 10 }} rowKey="segment" pagination={false}
                dataSource={e.statistics.group_metrics} columns={[
                  { title: '分组', dataIndex: 'segment' }, { title: '分配人数', dataIndex: 'n_assigned' },
                  { title: '已观测', dataIndex: 'n_observed' },
                  { title: '结果缺失率', dataIndex: 'outcome_missing_rate', render: (v: any) => v == null ? '—' : `${(v * 100).toFixed(1)}%` },
                  { title: '访问率', dataIndex: 'visit_rate', render: (v: any) => v == null ? '—' : `${(v * 100).toFixed(1)}%` },
                  { title: '转化率', dataIndex: 'conversion_rate', render: (v: any) => v == null ? '—' : `${(v * 100).toFixed(1)}%` },
                  { title: '人均消费 USD', dataIndex: 'rpu_usd' },
                ]} />}
              <div className="hs-footnote">SRM p={e.statistics?.srm?.p ?? '—'} · 最大 |SMD|={e.statistics?.balance?.max_abs_smd ?? '—'} · {e.statistics?.causal_note}</div>
            </div>)}
        </Card> },
        { key: 'quality', label: '数据质量', children: <Card className="hs-card" size="small">
          <Alert type={quality?.total ? 'warning' : 'success'} showIcon style={{ marginBottom: 12 }}
            message={`质量检查记录 ${quality?.total || 0} 条`}
            description={`错误 ${quality?.by_level?.error || 0} · 警告 ${quality?.by_level?.warning || 0} · 提示 ${quality?.by_level?.info || 0}`} />
          <Table size="small" rowKey={(r: any) => `${r.level}-${r.rule}-${r.row_no ?? ''}-${r.detail ?? ''}`} pagination={false}
            dataSource={(quality?.issues || []).slice(-100)} columns={[
              { title: '级别', dataIndex: 'level', width: 80, render: (v: string) => <Tag color={v === 'error' ? 'red' : v === 'warning' ? 'orange' : 'blue'}>{v}</Tag> },
              { title: '规则', dataIndex: 'rule' }, { title: '表', dataIndex: 'table_name' },
              { title: '行号', dataIndex: 'row_no' }, { title: '说明', dataIndex: 'detail' },
            ]} />
        </Card> },
        { key: 'versions', label: '版本管理', children: <Card className="hs-card" size="small">
          <Table size="small" rowKey="version" pagination={false} dataSource={[...(current.versions || [])].reverse()} columns={[
            { title: '版本', dataIndex: 'version', render: (v: number) => `v${v}` },
            { title: '创建时间', dataIndex: 'created_at' },
            { title: '说明', dataIndex: 'note' },
            { title: '内容摘要', dataIndex: 'digest', render: (v: string) => <span className="hs-mono">{(v || '').slice(0, 16)}…</span> },
            { title: '操作', render: (_, r: any) => r.version === current.active_version
              ? <Tag color="green">当前生效</Tag>
              : <Popconfirm title={`确认回滚至 v${r.version}？`} onConfirm={() => doRollback(r.version)}>
                  <Button size="small" icon={<HistoryOutlined />}>回滚</Button></Popconfirm> },
          ]} />
        </Card> },
      ]} />

      <Modal title="新建营销数据集" open={createOpen} onCancel={() => setCreateOpen(false)} onOk={doCreate} confirmLoading={busy}>
        <Form layout="vertical">
          <Form.Item label="业务类型">
            <Select value={createType} onChange={setCreateType} options={[
              { value: 'customers', label: '自有客户评分数据集（新客户名单）' },
              { value: 'experiment', label: '自有营销实验数据集（分组与结果）' },
              { value: 'demo_copy', label: '历史营销实验演示副本（独立可写）' },
            ]} />
          </Form.Item>
          <Form.Item label="数据集名称">
            <Input value={createName} onChange={e => setCreateName(e.target.value)} placeholder="例如：9 月新客邮件触达名单" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title={`${IMPORT_LABEL[importType]} · ${current.name}`} open={importOpen}
        onCancel={() => setImportOpen(false)} width={760} footer={null}>
        <Steps size="small" current={step} style={{ marginBottom: 16 }} items={[
          { title: '选择数据文件' }, { title: '字段检查与影响预览' }, { title: '确认生效' },
        ]} />
        {step === 0 && <div>
          <Upload.Dragger accept=".csv,text/csv" maxCount={1} beforeUpload={f => { setFile(f); return false }}>
            <p className="ant-upload-drag-icon"><CloudUploadOutlined /></p>
            <p className="ant-upload-text">点击或拖拽 CSV 文件到此区域</p>
          </Upload.Dragger>
          {importType !== 'customers' && <Row gutter={8} style={{ marginTop: 12 }}>
            <Col span={12}><div className="hs-kpi-title">实验 ID</div>
              <Input value={meta.experiment_id} onChange={e => setMeta({ ...meta, experiment_id: e.target.value })} placeholder="EXP-2026-09" /></Col>
            <Col span={12}><div className="hs-kpi-title">业务截止时间（观察窗口判断）</div>
              <Input value={meta.business_cutoff} onChange={e => setMeta({ ...meta, business_cutoff: e.target.value })} placeholder="2026-09-16 23:59:59" /></Col>
            <Col span={12}><div className="hs-kpi-title">分配方式</div>
              <Select style={{ width: '100%' }} value={meta.assignment_method}
                onChange={v => setMeta({ ...meta, assignment_method: v })}
                options={[{ value: 'randomized', label: '随机分配（须提供证据）' }, { value: 'declared', label: '声明分组（不作因果断言）' }]} /></Col>
            <Col span={12}><div className="hs-kpi-title">随机分配证据来源</div>
              <Input value={meta.assignment_evidence} onChange={e => setMeta({ ...meta, assignment_evidence: e.target.value })} placeholder="随机种子/分配日志编号" /></Col>
            <Col span={12}><div className="hs-kpi-title">观察窗口（天）</div>
              <InputNumber style={{ width: '100%' }} min={1} value={meta.observation_window_days}
                onChange={v => setMeta({ ...meta, observation_window_days: Number(v ?? 14) })} /></Col>
            <Col span={12}><div className="hs-kpi-title">单封成本假设（USD）</div>
              <InputNumber style={{ width: '100%' }} min={0} step={0.01} value={meta.cost_assumption_usd}
                onChange={v => setMeta({ ...meta, cost_assumption_usd: Number(v ?? 0.05) })} /></Col>
          </Row>}
          {importType === 'experiment_results' && <div className="hs-warn" style={{ marginTop: 12, marginBottom: 0 }}>
            尚未完成观察窗口的客户将保持「观察中」，不会被记为未购买；修正已观测结果需显式递增 result_version。
          </div>}
          <div style={{ textAlign: 'right', marginTop: 16 }}>
            <Button type="primary" disabled={!file} loading={busy} onClick={doPreview}>字段检查与影响预览</Button>
          </div>
        </div>}
        {step === 1 && preview && <div>
          <Alert type={preview.n_errors ? 'error' : 'success'} showIcon style={{ marginBottom: 12 }}
            message={`预览结果：${preview.n_rows} 行，阻断错误 ${preview.n_errors} 项`}
            description={`基础版本 v${preview.base_dataset_version}；候选库独立构建，确认前当前数据集零改动。`} />
          <Table size="small" rowKey={(r: any) => `${r.level}-${r.rule}-${r.row_no ?? ''}-${r.detail ?? ''}`} pagination={false}
            dataSource={preview.issues || []} columns={[
              { title: '级别', dataIndex: 'level', width: 80, render: (v: string) => <Tag color={v === 'error' ? 'red' : v === 'warning' ? 'orange' : 'blue'}>{v}</Tag> },
              { title: '规则', dataIndex: 'rule' }, { title: '行号', dataIndex: 'row_no' },
              { title: '说明', dataIndex: 'detail' },
            ]} />
          <div style={{ textAlign: 'right', marginTop: 16 }}>
            <Space>
              <Button onClick={() => setStep(0)}>返回修改</Button>
              <Button type="primary" disabled={preview.n_errors > 0} loading={busy} onClick={doConfirm}>确认生效</Button>
            </Space>
          </div>
        </div>}
      </Modal>
    </div>
  )
}
