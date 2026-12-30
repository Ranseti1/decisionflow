import React, { useEffect, useRef, useState } from 'react'
import { Alert, Button, Card, Col, Descriptions, Input, Modal, Progress, Row, Select, Space, Table, Tag } from 'antd'
import { CopyOutlined, DeleteOutlined, DownloadOutlined, ReloadOutlined, SaveOutlined } from '@ant-design/icons'
import { apiDelete, apiDownloadUrl, apiGet, apiPost, getActiveExperiment, pct, setActiveExperiment, usd } from '../api'

const STATE_COLOR: Record<string, string> = {
  not_started: 'default', observing: 'gold', pending_review: 'orange',
  ready_for_analysis: 'green', archived: 'default',
}

export const CustomDataPage: React.FC<{ page: string }> = ({ page }) => {
  const [data, setData] = useState<any>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [budgetShare, setBudgetShare] = useState<number>(0.20)
  const [experimentId, setExperimentId] = useState<string | null>(getActiveExperiment())
  const [scenarios, setScenarios] = useState<any[]>([])
  const [saveOpen, setSaveOpen] = useState(false)
  const [saveName, setSaveName] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [compare, setCompare] = useState<any>(null)
  const [scenarioErr, setScenarioErr] = useState<string | null>(null)
  const loadSeq = useRef(0)

  const loadScenarios = () => {
    apiGet('/data/scenarios').then(d => setScenarios(d.scenarios || [])).catch(() => setScenarios([]))
  }
  useEffect(() => { loadScenarios() }, [page])

  const saveScenario = async () => {
    if (!data || !saveName.trim()) return
    const c = data.content || {}
    const sim = c.simulation || {}
    const eid = experimentId || c.selected_experiment_id || null
    try {
      await apiPost('/data/scenarios', {
        scenario_name: saveName.trim(), workspace_id: 'hillstrom',
        dataset_id: data.dataset_id, dataset_version: data.dataset_version,
        experiment_id: eid, model_version: c.model_version || 'hillstrom_frozen_v1',
        business_as_of: c.business_cutoff || '', strategy_type: 'marketing_budget',
        parameters: { budget_share: budgetShare, experiment_id: eid,
          dataset_id: data.dataset_id, dataset_version: data.dataset_version },
        evaluation_window: { basis: c.data_source_label || 'Hillstrom 自有数据', experiment_id: eid },
        result_snapshot: { n_customers: sim.n_customers, budget_max_contacts: sim.budget_max_contacts,
          estimated_net_benefit_usd: sim.estimated_net_benefit_usd,
          causal_claim_allowed: false, metric_definition: sim.metric_definition || '模型外推估计，非因果' },
      })
      setSaveOpen(false); setScenarioErr(null); loadScenarios()
    } catch (e: any) { setScenarioErr(e.message) }
  }

  const load = () => {
    const seq = ++loadSeq.current
    setErr(null)
    setData(null)
    apiGet('/data/business/' + page, {
      ...(experimentId ? { experiment_id: experimentId } : {}),
      budget_share: budgetShare,
    }).then(d => {
      if (seq !== loadSeq.current) return
      setData(d)
      const ids = d.content?.experiment_ids || []
      if (d.display_class !== 'experiment') {
        if (experimentId) { setActiveExperiment(null); setExperimentId(null) }
      } else if (ids.length && (!experimentId || !ids.includes(experimentId))) {
        setActiveExperiment(ids[0]); setExperimentId(ids[0])
      }
    }).catch(e => {
      if (seq !== loadSeq.current) return
      if (e?.status === 422 && experimentId) {
        setActiveExperiment(null)
        setExperimentId(null)
        return
      }
      setErr(e.message)
    })
  }
  useEffect(load, [page, experimentId, budgetShare])

  const doScore = async () => {
    setBusy(true)
    try {
      await apiPost('/data/business/uplift/score', {
        budget_share: budgetShare,
        ...(experimentId || data?.content?.selected_experiment_id
          ? { experiment_id: experimentId || data.content.selected_experiment_id } : {}),
      })
      load()
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }

  if (err) return <Alert type="error" showIcon message="当前页面能力不可用" description={err} />
  if (!data) return <div>正在加载自有数据集内容…</div>
  const c = data.content || {}
  const expSelector = (c.experiment_ids || []).length > 1 ? <Select style={{ minWidth: 220 }}
    value={experimentId || c.selected_experiment_id} onChange={v => { setActiveExperiment(v); setExperimentId(v) }}
    options={(c.experiment_ids || []).map((x: string) => ({ value: x, label: x }))} /> : null

  const stateTag = (s: string) => <Tag color={STATE_COLOR[s] || 'blue'}>{s}</Tag>

  const featureTable = (overview: any) => {
    const num = overview?.numeric || {}
    const rows = Object.entries(num).map(([k, v]: any) => ({ field: k, ...v }))
    const cat = overview?.categorical || {}
    const catRows = Object.entries(cat).flatMap(([k, v]: any) =>
      Object.entries(v).map(([name, count]) => ({ field: k, value: name, count })))
    return <Row gutter={12}>
      <Col span={12}><Table size="small" pagination={false} rowKey="field" dataSource={rows}
        columns={[{ title: '数值特征', dataIndex: 'field' }, { title: '最小', dataIndex: 'min' },
          { title: '均值', dataIndex: 'mean' }, { title: '最大', dataIndex: 'max' },
          { title: '标准差', dataIndex: 'std' }]} /></Col>
      <Col span={12}><Table size="small" pagination={false} rowKey={r => `${r.field}-${r.value}`} dataSource={catRows}
        columns={[{ title: '类别特征', dataIndex: 'field' }, { title: '取值', dataIndex: 'value' },
          { title: '人数', dataIndex: 'count' }]} /></Col>
    </Row>
  }

  const experimentStats = (stat: any) => {
    if (!stat || !stat.analysis_state) return null
    const effects = stat.effects || []
    return <div>
      <Space style={{ marginBottom: 10 }}>
        <Tag color="purple">实验状态：{stat.analysis_state_label}</Tag>
        <Tag>已分配 {stat.n_assigned}</Tag>
        <Tag>成熟 {stat.n_mature}</Tag>
        <Tag>观察中 {stat.n_observing}</Tag>
        <Tag>成熟结果缺失 {stat.n_mature_missing}</Tag>
        <Tag color={stat.causal_claim_allowed ? 'green' : 'orange'}>
          causal_claim_allowed = {String(stat.causal_claim_allowed)}
        </Tag>
      </Space>
      <Alert type={stat.causal_claim_allowed ? 'success' : 'warning'} showIcon
        message={`观察窗口成熟率：${pct(stat.maturity_rate)} · 成熟客户结果可观测率：${pct(stat.mature_observability_rate)} · 成熟客户结果缺失率：${pct(stat.mature_missing_rate)}`}
        description={stat.causal_note} style={{ marginBottom: 12 }} />
      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={6}><Card size="small" title="观察窗口进度"><Progress percent={Math.round((stat.maturity_rate || 0) * 100)} /></Card></Col>
        <Col span={6}><Card size="small" title="SRM 检验"><b>p = {stat.srm?.p ?? 'N/A'}</b><div className="hs-footnote">{stat.srm?.pass ? '通过' : '未通过'} · 设计来源 {stat.srm?.design_provenance}</div></Card></Col>
        <Col span={6}><Card size="small" title="协变量平衡"><b>max |SMD| = {stat.balance?.max_abs_smd ?? 'N/A'}</b><div className="hs-footnote">分离项 {stat.balance?.n_separation ?? 0} · {stat.balance?.pass ? '通过' : '未通过'}</div></Card></Col>
        <Col span={6}><Card size="small" title="多重比较校正"><b>{stat.multiple_comparison?.method}</b><div className="hs-footnote">2 处理组 × 2 终点 = 4 项</div></Card></Col>
      </Row>
      <Table size="small" pagination={false} rowKey="segment" style={{ marginBottom: 12 }}
        dataSource={stat.group_metrics || []} columns={[
          { title: '实验组', dataIndex: 'segment' }, { title: '分配', dataIndex: 'n_assigned' },
          { title: '成熟', dataIndex: 'n_mature' }, { title: '观察中', dataIndex: 'n_observing' },
          { title: '成熟缺失', dataIndex: 'n_mature_missing' },
          { title: '成熟可观测率', dataIndex: 'mature_observability_rate', render: pct },
          { title: '转化率', dataIndex: 'conversion_rate', render: pct },
          { title: '客单消费 USD', dataIndex: 'rpu_usd', render: (v: any) => usd(v, 2) },
        ]} />
      <Table size="small" pagination={false} rowKey={r => `${r.arm}-${r.metric}`}
        dataSource={effects} columns={[
          { title: '处理组', dataIndex: 'arm' }, { title: '终点', dataIndex: 'metric' },
          { title: '差异', dataIndex: 'ate', render: (v: any, r: any) => v == null ? 'N/A'
            : (r.metric === 'spend' ? usd(v, 2) : pct(v)) },
          { title: '95% CI', dataIndex: 'ci95', render: (v: any, r: any) => v
            ? `[${r.metric === 'spend' ? usd(v[0], 2) : pct(v[0])}, ${r.metric === 'spend' ? usd(v[1], 2) : pct(v[1])}]`
            : '不可计算' },
          { title: '原始 p', dataIndex: 'p_raw', render: (v: any) => v ?? 'N/A' },
          { title: '校正 p', dataIndex: 'p_adjusted', render: (v: any) => v ?? 'N/A' },
          { title: '推断方法', dataIndex: 'method', render: (v: any) => v || '—' },
          { title: '解释口径', dataIndex: 'interpretation', render: (v: any) => <span className="hs-footnote">{v}</span> },
        ]} />
      {effects.some((e: any) => e.reason) && <Alert style={{ marginTop: 10 }} type="info" showIcon
        message="不可计算项说明" description={effects.filter((e: any) => e.reason).map((e: any) => `${e.arm} · ${e.metric}：${e.reason}`).join('；')} />}
    </div>
  }

  const rankingTable = (sim: any) => sim ? <div>
    <Row gutter={12} style={{ marginBottom: 12 }}>
      <Col span={6}><Card size="small" title="客户总数"><b>{sim.n_customers}</b></Card></Col>
      <Col span={6}><Card size="small" title="建议触达人数"><b>{sim.budget_max_contacts}</b>（{pct(sim.budget_share, 0)}）</Card></Col>
      <Col span={6}><Card size="small" title="模型估计净收益（USD，非因果）"><b>{usd(sim.estimated_net_benefit_usd, 2)}</b></Card></Col>
      <Col span={6}><Card size="small" title="适用性提示"><b>{sim.applicability?.status}</b><div className="hs-footnote">{(sim.applicability?.flags || []).join(' · ') || '无告警'}</div></Card></Col>
    </Row>
    <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={sim.metric_definition}
      description="所有收益为冻结模型外推估计，不展示真实 ATE / AUUC / Qini 或真实营销收益。" />
    <Table size="small" pagination={{ pageSize: 8 }} rowKey="customer_id"
      dataSource={sim.customers || []} columns={[
        { title: '排名', dataIndex: 'rank_no' }, { title: 'customer_id', dataIndex: 'customer_id' },
        { title: 'recency', dataIndex: 'recency' }, { title: 'history USD', dataIndex: 'history', render: (v: any) => usd(v, 2) },
        { title: '排序分', dataIndex: 'rank_score', render: (v: any) => Number(v).toFixed(4) },
        { title: '建议组别', dataIndex: 'recommended_arm' },
        { title: '适用性', dataIndex: 'applicability_flag' },
      ]} />
  </div> : null

  return <div>
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
      <Space><Tag color="orange">自有数据视图</Tag><b>{data.data_source_label}</b>{expSelector}</Space>
      <Space><Button icon={<ReloadOutlined />} onClick={load}>刷新</Button></Space>
    </div>
    <Alert type="info" showIcon style={{ marginBottom: 12 }} message={data.data_source_policy} />

    {page === 'workbench' && <Card size="small" title="当前数据集经营概览">
      {c.display_class === 'customers' ? <div>
        <Row gutter={12} style={{ marginBottom: 12 }}>
          <Col span={6}><Card size="small" title="当前客户数量"><b>{c.n_customers}</b></Card></Col>
          <Col span={6}><Card size="small" title="评分批次数"><b>{c.n_scoring_runs}</b></Card></Col>
          <Col span={6}><Card size="small" title="适用性状态"><b>{c.applicability?.status}</b></Card></Col>
          <Col span={6}><Card size="small" title="因果声明"><b>causal_claim_allowed = false</b></Card></Col>
        </Row>
        {featureTable(c.feature_overview)}
      </div> : <div>
        <Space style={{ marginBottom: 10 }}><Tag color="purple">实验状态：{c.analysis_state_label}</Tag>
          <Tag color={c.causal_claim_allowed ? 'green' : 'orange'}>causal_claim_allowed = {String(c.causal_claim_allowed)}</Tag></Space>
        <Row gutter={12}>
          <Col span={6}><Card size="small" title="实验数量"><b>{c.n_experiments}</b></Card></Col>
          <Col span={6}><Card size="small" title="分配 / 成熟 / 观察中"><b>{c.n_assigned} / {c.n_mature} / {c.n_observing}</b></Card></Col>
          <Col span={6}><Card size="small" title="观察窗口成熟率"><b>{pct(c.maturity_rate)}</b></Card></Col>
          <Col span={6}><Card size="small" title="成熟结果可观测率 / 缺失率"><b>{pct(c.mature_observability_rate)} / {pct(c.mature_missing_rate)}</b></Card></Col>
        </Row>
        <Alert style={{ marginTop: 12 }} type="warning" showIcon message={c.causal_note} />
      </div>}
    </Card>}

    {page === 'customers' && <Card size="small" title={c.display_class === 'customers' ? '自有客户特征分布' : '各实验组人群特征与平衡性'}>
      {c.display_class === 'customers' ? featureTable(c.feature_overview) : <div>
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message={`分配 ${c.n_assigned} 人 · 最大 |SMD| = ${c.balance?.max_abs_smd ?? 'N/A'} · 完全分离项 ${c.balance?.n_separation ?? 0}`}
          description={c.balance?.reason || '实验前协变量在组间分布诊断，SRM 与平衡性通过不单独证明随机化有效。'} />
        {Object.entries(c.by_segment || {}).map(([seg, ov]: any) => <div key={seg} style={{ marginBottom: 16 }}>
          <b>{seg}</b>{featureTable(ov)}
        </div>)}
      </div>}
    </Card>}

    {page === 'experiments' && <Card size="small" title="营销实验统计与准入">
      {c.available === false ? <Alert type="warning" showIcon message="当前数据集缺少实验结果" description={c.reason} />
        : experimentStats(c.statistics)}
    </Card>}

    {page === 'uplift' && <Card size="small" title="冻结模型增量评分与预算触达建议"
      extra={<Space><Select value={budgetShare} onChange={setBudgetShare} style={{ width: 100 }}
        options={[0.1, 0.2, 0.3, 0.5, 1].map(v => ({ value: v, label: `${(v * 100).toFixed(0)}%` }))} />
        <Button type="primary" loading={busy} onClick={doScore}>生成推荐触达名单</Button>
        <Button icon={<SaveOutlined />} onClick={() => {
          setSaveName(`Hillstrom 预算 ${(budgetShare * 100).toFixed(0)}% · ${experimentId || c.selected_experiment_id || '自有客户'}`)
          setSaveOpen(true)
        }}>保存方案</Button>
        <a href={apiDownloadUrl('/data/business/uplift/export.csv', {
          budget_share: budgetShare,
          ...(experimentId || c.selected_experiment_id
            ? { experiment_id: experimentId || c.selected_experiment_id } : {}),
        })} download>
          <DownloadOutlined /> 导出</a></Space>}>
      {rankingTable(c.simulation)}
      {!c.simulation && c.scoring_detail && <div>
        <Row gutter={12} style={{ marginBottom: 12 }}>
          <Col span={6}><Card size="small" title="客户总数"><b>{c.last_scoring_run?.n_rows ?? c.scoring_detail.length}</b></Card></Col>
          <Col span={6}><Card size="small" title="建议触达人数"><b>{c.last_scoring_run?.budget_max_contacts}</b>（{pct(c.last_scoring_run?.budget_share, 0)}）</Card></Col>
          <Col span={6}><Card size="small" title="模型估计净收益（USD，非因果）"><b>{usd(c.last_scoring_run?.estimated_net_benefit_usd, 2)}</b></Card></Col>
          <Col span={6}><Card size="small" title="适用性提示"><b>{c.applicability?.status}</b><div className="hs-footnote">{(c.applicability?.flags || []).join(' · ') || '无告警'}</div></Card></Col>
        </Row>
        <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={c.metric_definition}
          description="模型外推估计，不展示真实 ATE / AUUC / Qini 或真实营销收益。" />
        <Space style={{ marginBottom: 10 }}>已落库最近评分批次：{c.last_scoring_run?.run_id || '暂无'}
          {c.export_url && <a href={c.export_url} download><DownloadOutlined /> 导出已落库名单</a>}</Space>
        <Table size="small" pagination={{ pageSize: 8 }} rowKey="customer_id"
          dataSource={c.scoring_detail || []} columns={[
            { title: 'customer_id', dataIndex: 'customer_id' },
            { title: 'recency', dataIndex: 'recency' },
            { title: 'history USD', dataIndex: 'history', render: (v: any) => usd(v, 2) },
            { title: '排序分', dataIndex: 'rank_score', render: (v: any) => v == null ? 'N/A' : Number(v).toFixed(4) },
            { title: '是否触达', dataIndex: 'selected', render: (v: any) => Number(v) ? '是' : '否' },
            { title: '建议组别', dataIndex: 'recommended_arm' },
          ]} />
      </div>}
      {c.applicability && <Descriptions size="small" bordered style={{ marginTop: 12 }} column={2}
        items={[{ key: 'status', label: '适用性状态', children: c.applicability.status },
          { key: 'flags', label: '适用性提示', children: (c.applicability.flags || []).join(' · ') || '无' },
          { key: 'sha', label: '冻结模型 SHA256', children: c.applicability.model_sha256 },
          { key: 'claim', label: '因果声明', children: 'false（模型外推估计，非真实实验效果）' }]} />}
    </Card>}

    {page === 'lab' && <Card size="small" title={c.mode === 'formal_experiment_analysis' ? '满足准入条件的正式实验效果' : '冻结模型情景模拟（非因果收益）'}>
      {c.mode === 'formal_experiment_analysis' ? <div>
        <Alert type="success" showIcon message={c.note} style={{ marginBottom: 12 }} />
        {experimentStats(c.statistics)}
      </div> : <div>
        <Alert type="warning" showIcon message={c.reason} style={{ marginBottom: 12 }} />
        <Space style={{ marginBottom: 10 }}>预算占比<Select value={budgetShare} onChange={setBudgetShare} style={{ width: 100 }}
          options={[0.1, 0.2, 0.3, 0.5, 1].map(v => ({ value: v, label: `${(v * 100).toFixed(0)}%` }))} /></Space>
        {rankingTable(c.simulation)}
      </div>}
    </Card>}
    {(page === 'uplift' || page === 'lab') && <div style={{ marginTop: 14 }}>
      <Card size="small" title="营销方案保存与同口径比较"
        extra={<Space>
          <Button disabled={selectedIds.length < 2} onClick={async () => {
            try {
              setCompare(await apiPost('/data/scenarios/compare', {
                scenario_ids: selectedIds,
                current_context: { dataset_id: data.dataset_id, dataset_version: data.dataset_version,
                  experiment_id: experimentId || c.selected_experiment_id || null },
              }))
              setScenarioErr(null)
            } catch (e: any) { setScenarioErr(e.message) }
          }}>比较所选方案</Button>
          <a href={apiDownloadUrl('/data/scenarios/export.csv')} download><Button icon={<DownloadOutlined />}>导出方案</Button></a>
        </Space>}>
        <Table size="small" pagination={false} rowKey="scenario_id" dataSource={scenarios}
          rowSelection={{ selectedRowKeys: selectedIds, onChange: (keys: any[]) => setSelectedIds(keys.map(String)) }}
          columns={[
            { title: '方案名称', dataIndex: 'scenario_name' },
            { title: '预算占比', render: (_: any, r: any) => `${((r.parameters?.budget_share || 0) * 100).toFixed(0)}%` },
            { title: '数据集版本', render: (_: any, r: any) => `${r.dataset_id} · v${r.dataset_version}` },
            { title: '实验', render: (_: any, r: any) => r.experiment_id || '自有客户' },
            { title: '关键结果', render: (_: any, r: any) => {
              const s = r.result_snapshot || {}
              return `触达 ${s.budget_max_contacts ?? '—'} · 估计净收益 USD ${s.estimated_net_benefit_usd ?? '—'}（非因果）`
            }},
            { title: '操作', render: (_: any, r: any) => <Space size={4}>
              <Button size="small" icon={<CopyOutlined />} onClick={async () => {
                try { await apiPost(`/data/scenarios/${r.scenario_id}/copy`, {}); loadScenarios() }
                catch (e: any) { setScenarioErr(e.message) }
              }} />
              <Button size="small" danger icon={<DeleteOutlined />} onClick={async () => {
                try {
                  await apiDelete(`/data/scenarios/${r.scenario_id}`)
                  setSelectedIds(x => x.filter(i => i !== r.scenario_id))
                  loadScenarios()
                } catch (e: any) { setScenarioErr(e.message) }
              }} />
            </Space> },
          ]} />
        {compare && <Alert style={{ marginTop: 10 }} type={compare.comparable ? 'success' : 'warning'} showIcon
          message={compare.comparable ? '同口径可比' : '所选方案不可直接数值排名'}
          description={compare.comparable
            ? `共 ${compare.scenarios.length} 套方案（${compare.comparison_mode_label || '同口径比较'}）；${compare.mode_note || ''} ${compare.marginal?.length ? `边际收益 ${JSON.stringify(compare.marginal)}` : ''}`
            : `${(compare.mismatch_reasons || []).join('；')}。${compare.policy || ''}`} />}
        {scenarioErr && <Alert style={{ marginTop: 10 }} type="error" showIcon message={scenarioErr} />}
      </Card>
    </div>}

    <Modal open={saveOpen} title="保存营销方案" onCancel={() => setSaveOpen(false)} onOk={saveScenario}
      okText="保存" okButtonProps={{ disabled: !saveName.trim() }}>
      <div style={{ marginBottom: 10 }}>方案保存当时的数据集版本、实验、预算占比与模型外推结果快照；不同实验或数据版本不可直接数值排名。</div>
      <Input value={saveName} onChange={e => setSaveName(e.target.value)} placeholder="输入方案名称" />
    </Modal>
    <div className="hs-footnote" style={{ marginTop: 12 }}>{data.footer_note}</div>
  </div>
}
