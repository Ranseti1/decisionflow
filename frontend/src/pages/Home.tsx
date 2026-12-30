import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Modal, Tag, Space, Alert, Spin, List, Tabs } from 'antd'
import {
  ArrowRightOutlined, QuestionCircleOutlined, FilePdfOutlined,
  PlayCircleOutlined, SafetyCertificateOutlined, ThunderboltOutlined,
  FileTextOutlined, CustomerServiceOutlined, InfoCircleOutlined,
} from '@ant-design/icons'
import ReactECharts from 'echarts-for-react'
import { api, num, pct } from '../api'
import { useResource, SourceTag } from '../components'
import type { Workspace } from '../types'

const WORKSPACE_BRAND: Record<string, {
  name: string; en: string; source: string; questions: string[]; metric: string
}> = {
  olist: {
    name: '电商经营治理',
    en: 'E-commerce Operations',
    source: '数据来源 · Olist Brazilian E-Commerce',
    questions: ['哪些订单需要优先回访？', '哪些商家需要重点调查？'],
    metric: '有效送达订单',
  },
  hillstrom: {
    name: '营销增长决策',
    en: 'Marketing Intelligence',
    source: '数据来源 · Hillstrom Email Experiment',
    questions: ['哪些客户值得触达？', '预算怎样分配更合理？'],
    metric: '实验记录',
  },
}

const TASKS = [
  { title: '客服资源配置', desc: '100 个回访名额下，比较模型风险、延迟与随机策略的历史识别效率', route: '/olist/lab', icon: <CustomerServiceOutlined /> },
  { title: '商家治理', desc: '用剔除本商家的同行基准定位重点调查对象，评估扩招是否值得', route: '/olist/sellers', icon: <SafetyCertificateOutlined /> },
  { title: '营销预算', desc: '区分购买概率与营销增量，比较不同客户选择策略', route: '/hillstrom/lab', icon: <ThunderboltOutlined /> },
  { title: '经营报告', desc: '生成一页管理层摘要与可复核的 PDF / Excel 决策报告', route: '/olist/reports', icon: <FileTextOutlined /> },
]

const DEMO_CASES = [
  {
    key: 'case1', title: '今天只有 100 个客服回访名额',
    steps: [
      { label: '发现问题', text: '延迟订单差评率 62.40%，但 67.55% 的差评来自未延迟订单。', route: '/olist/diagnostics' },
      { label: '比较策略', text: '随机 9.76% / 延迟优先 10.48% / 配送时长优先 11.74% / 模型风险优先 14.13%（入选名单差评命中率）。', route: '/olist/lab' },
      { label: '生成执行名单', text: '选择业务日期，查看真实候选订单、入选原因并导出 CSV。', route: '/olist/lab' },
      { label: '生成经营报告', text: '保存方案并生成策略比较报告。', route: '/olist/reports' },
    ],
  },
  {
    key: 'case2', title: '商家治理团队要不要扩招（20 家 → 30 家）',
    steps: [
      { label: '查看集中度', text: '前 20 家商家覆盖 61.88% 的历史正向超额差评。', route: '/olist/sellers' },
      { label: '同行基准与诊断', text: '剔除本商家的同行基准，查看单商家诊断依据。', route: '/olist/sellers' },
      { label: '保存与比较方案', text: '10 / 20 / 30 家方案的历史覆盖率 43.06% → 61.88% → 75.34%，+10 边际收益 13.46pp。', route: '/olist/lab' },
      { label: '生成决策报告', text: '结合候选池上限与窗口重叠判断是否增加调查人力。', route: '/olist/reports' },
    ],
  },
  {
    key: 'case3', title: '营销预算应该分配给哪些客户',
    steps: [
      { label: '查看历史随机实验', text: '64,000 条实验记录，三组真实随机对照。', route: '/hillstrom/workbench' },
      { label: '检查分组与效果', text: '分组比例异常检查、实验前人群平衡性、成熟度与多重比较校正。', route: '/hillstrom/experiments' },
      { label: '区分概率与增量', text: '冻结模型估计购买概率，营销增量只在设计支持范围内解读。', route: '/hillstrom/uplift' },
      { label: '比较预算策略并生成报告', text: '输入预算占比，比较客户选择策略并输出营销预算报告。', route: '/hillstrom/reports' },
    ],
  },
]

function OlistPreview() {
  const ov = useResource(() => api.overview({}), [])
  const tr = useResource(() => api.trends({}), [])
  const rows = tr.data?.rows || []
  const option = {
    animation: false,
    grid: { left: 4, right: 6, top: 12, bottom: 4, containLabel: true },
    xAxis: { type: 'category', data: rows.map(r => r.month), axisLine: { lineStyle: { color: '#CBD5E1' } },
      axisLabel: { color: '#64748B', fontSize: 10, interval: 3 }, axisTick: { show: false } },
    yAxis: { type: 'value', show: false },
    tooltip: { trigger: 'axis', formatter: (p: any) => `${p[0].axisValue}<br/>有效订单 ${num(p[0].value)} 笔` },
    series: [{
      type: 'line', smooth: true, showSymbol: false, data: rows.map(r => r.n_orders),
      lineStyle: { color: '#2454D7', width: 2 },
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [{ offset: 0, color: 'rgba(36,84,215,0.20)' }, { offset: 1, color: 'rgba(36,84,215,0.01)' }] } },
    }],
  }
  return <div className="ws-preview">
    {ov.loading || tr.loading ? <div className="ws-preview-loading"><Spin size="small" /> 正在加载真实经营趋势…</div> : <>
      <div className="ws-preview-metrics">
        <span><b>{num(ov.data?.n_orders)}</b> 笔有效订单</span>
        <span>差评率 <b>{pct(ov.data?.negative_rate_pct)}</b></span>
        <span>延迟率 <b>{pct(ov.data?.delayed_rate_pct)}</b></span>
      </div>
      {rows.length > 0 && <ReactECharts option={option} style={{ height: 76 }} notMerge />}
      <div className="ws-preview-foot">真实历史经营趋势 · 2016-09 ~ 2018-08 · BRL</div>
    </>}
  </div>
}

function HillstromPreview() {
  const ov = useResource(() => api.hillstromOverview(), [])
  const scopes = ov.data?.sample_scopes || {}
  const gm = ov.data?.group_metrics || {}
  const labels = ['No E-Mail', 'Mens E-Mail', 'Womens E-Mail']
  const option = {
    animation: false,
    grid: { left: 4, right: 6, top: 12, bottom: 2, containLabel: true },
    xAxis: { type: 'category', data: ['对照组', '男士邮件', '女士邮件'],
      axisLine: { lineStyle: { color: '#CBD5E1' } }, axisLabel: { color: '#64748B', fontSize: 10 }, axisTick: { show: false } },
    yAxis: { type: 'value', show: false },
    tooltip: { trigger: 'axis', formatter: (p: any) => `${p[0].axisValue}<br/>访问率 ${pct(p[0].value)}` },
    series: [{
      type: 'bar', barWidth: '46%',
      data: labels.map(k => (gm[k]?.visit_rate ?? null)),
      itemStyle: { color: (p: any) => ['#C4B5FD', '#7C3AED', '#A78BFA'][p.dataIndex], borderRadius: [4, 4, 0, 0] },
    }],
  }
  return <div className="ws-preview ws-preview-hillstrom">
    {ov.loading ? <div className="ws-preview-loading"><Spin size="small" /> 正在加载真实营销实验数据…</div> : ov.error
      ? <div className="ws-preview-loading">营销工作空间后端暂不可用，请稍后重试</div> : <>
      <div className="ws-preview-metrics">
        <span><b>{num(scopes.full?.n ?? ov.data?.data_version?.n_rows)}</b> 条实验记录</span>
        <span><b>3</b> 组真实随机对照</span>
      </div>
      <ReactECharts option={option} style={{ height: 76 }} notMerge />
      <div className="ws-preview-foot">真实随机实验三组访问率 · USD</div>
    </>}
  </div>
}

function WorkspaceCard({ ws, onEnter }: { ws: Workspace; onEnter: (ws: Workspace) => void }) {
  const available = ws.status === 'available'
  const brand = WORKSPACE_BRAND[ws.workspace_id] || {
    name: ws.short_name, en: ws.tagline, source: ws.data_source, questions: ws.questions || [], metric: '规模',
  }
  const isHill = ws.workspace_id === 'hillstrom'
  return <div className={`ws-card ${available ? 'ws-card-available' : 'ws-card-pending'}`}
    style={{ '--ws-accent': isHill ? '#7C3AED' : '#2454D7' } as React.CSSProperties}>
    <div className="ws-card-top">
      <div className="ws-brand-block">
        <div className="ws-card-name">{brand.name}</div>
        <div className="ws-card-en">{brand.en}</div>
      </div>
      <Tag color={available ? 'processing' : 'default'} style={{ marginInlineEnd: 0 }}>{ws.status_label}</Tag>
    </div>
    <div className="ws-questions">
      <div className="ws-questions-title">这个工作空间可以回答</div>
      {brand.questions.map(q => <div key={q} className="ws-question"><span className="ws-question-dot" />{q}</div>)}
    </div>
    {isHill ? <HillstromPreview /> : <OlistPreview />}
    <div className="ws-card-bottom">
      <div className="ws-data-source">{brand.source}</div>
      <Button type="primary" disabled={!available}
        style={isHill ? { background: '#7C3AED', borderColor: '#7C3AED' } : undefined}
        icon={available ? <ArrowRightOutlined /> : undefined}
        onClick={() => onEnter(ws)}>{available ? '进入工作空间' : '暂未开放'}</Button>
    </div>
  </div>
}

export function Home() {
  const navigate = useNavigate()
  const [helpOpen, setHelpOpen] = useState(false)
  const [demoOpen, setDemoOpen] = useState(false)
  const [samplesOpen, setSamplesOpen] = useState(false)
  const [activeCase, setActiveCase] = useState('case1')
  const samples = useResource(() => api.sampleReports(), [])
  useEffect(() => { document.title = 'DecisionFlow · 电商经营分析与策略决策平台' }, [])
  const platform = useResource(() => api.platformWorkspaces(), [])
  const health = useResource(() => api.platformHealth(), [])
  const workspaces = platform.data?.workspaces || []
  const hsRuntime = health.data?.workspaces_health?.hillstrom

  const onEnter = (ws: Workspace) => {
    if (ws.status === 'available') navigate(ws.entry_route)
  }
  const currentCase = DEMO_CASES.find(c => c.key === activeCase) || DEMO_CASES[0]

  return <div className="df-home">
    <header className="df-topbar">
      <div className="df-topbar-inner">
        <div className="df-brand">
          <span className="df-brand-mark">◈</span>
          <span className="df-brand-name">DecisionFlow</span>
          <span className="df-brand-divider" />
          <span className="df-brand-sub">电商经营分析与策略决策平台</span>
        </div>
        <Space size={20}>
          <a onClick={() => document.getElementById('df-workspaces')?.scrollIntoView({ behavior: 'smooth' })}>工作空间</a>
          <a onClick={() => document.getElementById('df-tasks')?.scrollIntoView({ behavior: 'smooth' })}>典型任务</a>
          <a onClick={() => setSamplesOpen(true)}>示例报告</a>
          <Button type="link" size="small" icon={<QuestionCircleOutlined />} onClick={() => setHelpOpen(true)}>使用帮助</Button>
        </Space>
      </div>
    </header>

    <main className="df-main">
      <section className="df-hero">
        <div className="df-hero-eyebrow">DecisionFlow · 电商经营分析与策略决策平台</div>
        <h1 className="df-hero-title">让经营决策有据可依。</h1>
        <p className="df-hero-desc">从经营诊断、风险识别到资源配置，在执行策略前评估不同方案的历史表现。</p>
        <div className="df-hero-actions">
          <Button type="primary" size="large" icon={<PlayCircleOutlined />} onClick={() => setDemoOpen(true)}>体验完整决策流程</Button>
          <Button size="large" icon={<FilePdfOutlined />} onClick={() => setSamplesOpen(true)}>查看示例报告</Button>
        </div>
        <div className="df-hero-status">
          {health.data ? <Tag color="success" style={{ marginInlineEnd: 0 }}>数据服务正常</Tag>
            : <Tag color="warning" style={{ marginInlineEnd: 0 }}>{health.error ? '数据服务未连接' : '正在检测服务…'}</Tag>}
          <SourceTag type="历史实测" />
          <span className="df-hero-note">公开数据回放 · 本地处理 · 不公开发布</span>
        </div>
      </section>

      <section id="df-workspaces" className="df-section">
        <div className="df-section-head">
          <div>
            <h2 className="df-section-title">选择业务工作空间</h2>
            <div className="df-section-sub">按经营任务进入对应空间，数据、筛选、模型与币种完全隔离</div>
          </div>
        </div>
        {platform.error && <Alert type="warning" showIcon style={{ marginBottom: 16 }}
          message="工作空间注册信息暂不可用" description={`${platform.error}。请确认平台服务已启动后重试。`} />}
        {hsRuntime?.status === 'unavailable' && <Alert type="warning" showIcon style={{ marginBottom: 16 }}
          message="营销增长决策空间暂不可用"
          description="Hillstrom 业务数据接口暂时无法连接，电商经营治理空间仍可正常使用。恢复后刷新页面即可。" />}
        <div className="df-ws-grid">
          {workspaces.length ? workspaces.map(ws => <WorkspaceCard key={ws.workspace_id} ws={ws} onEnter={onEnter} />)
            : <div className="ws-preview-loading"><Spin /> 正在读取工作空间注册信息…</div>}
        </div>
      </section>

      <section id="df-tasks" className="df-section">
        <div className="df-section-head">
          <div>
            <h2 className="df-section-title">典型决策任务</h2>
            <div className="df-section-sub">直接进入已完成的真实业务模块，无需额外配置</div>
          </div>
        </div>
        <div className="df-task-grid">
          {TASKS.map(t => <div key={t.title} className="df-task-card" onClick={() => navigate(t.route)}>
            <div className="df-task-icon">{t.icon}</div>
            <div className="df-task-title">{t.title}</div>
            <div className="df-task-desc">{t.desc}</div>
            <div className="df-task-link">进入模块 <ArrowRightOutlined /></div>
          </div>)}
        </div>
      </section>

      <section id="df-boundary" className="df-boundary">
        <InfoCircleOutlined style={{ color: '#2454D7', fontSize: 16 }} />
        <div>
          <div className="df-boundary-title">数据来源 · 方法说明 · 使用边界</div>
          <div className="df-boundary-text">
            电商经营治理基于巴西电商公开历史订单数据（96,470 笔有效送达订单，BRL）进行历史回放；营销增长决策基于邮件营销随机实验数据（64,000 条实验记录，USD）。
            未评价订单不默认标为好评，不可计算指标返回「暂无有效评价」；两个空间的数据粒度、模型、币种与统计口径完全独立，禁止虚构客户关联。
            所有策略比较均为历史探索性验证，不构成因果效应估计；配送承诺情景仅做历史重分类，自有客户名单仅允许冻结模型评分与情景模拟。业务数据仅在本地处理，不上传外部服务。
          </div>
        </div>
      </section>
    </main>

    <footer className="df-footer">
      <span>DecisionFlow · 电商经营分析与策略决策平台</span>
      <span>基于真实历史数据与随机实验回放的业务决策工具</span>
    </footer>

    <Modal open={demoOpen} onCancel={() => setDemoOpen(false)} footer={null} title="三分钟体验完整决策流程" width={760}>
      <Tabs activeKey={activeCase} onChange={setActiveCase} items={DEMO_CASES.map(c => ({ key: c.key, label: c.title }))} />
      <Space direction="vertical" size={10} style={{ width: '100%' }}>
        {currentCase.steps.map((s, i) => <div key={s.label} className="df-demo-step">
          <div className="df-demo-step-head"><b>第 {i + 1} 步 · {s.label}</b></div>
          <div className="df-demo-step-text">{s.text}</div>
          <Button type="link" size="small" icon={<ArrowRightOutlined />}
            onClick={() => { setDemoOpen(false); navigate(s.route) }}>前往对应模块</Button>
        </div>)}
      </Space>
    </Modal>

    <Modal open={samplesOpen} onCancel={() => setSamplesOpen(false)} footer={null}
      title="示例报告（仅公开演示数据与聚合指标）" width={680}>
      {samples.loading ? <div className="ws-preview-loading"><Spin /> 正在读取样例报告…</div> :
        <List size="small" dataSource={samples.data?.items || []} renderItem={item => <List.Item
          actions={[<a key="view" href={item.url} target="_blank" rel="noreferrer">预览 PDF</a>,
                   <a key="dl" href={item.url} download={item.filename}>下载</a>]}
        >
          <List.Item.Meta title={item.label}
            description={`${item.workspace === 'olist' ? '电商经营治理 · BRL' : '营销增长决策 · USD'} · ${item.pages} 页`} />
        </List.Item>} />}
    </Modal>

    <Modal open={helpOpen} onCancel={() => setHelpOpen(false)} footer={null} title="使用帮助" width={560}>
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <div><b>1. 先选业务任务</b><br />「电商经营治理」面向运营经理、客服主管与商家管理人员；「营销增长决策」面向增长运营、营销经理与策略分析师。进入后顶部工作空间切换器支持双向切换与返回首页。</div>
        <div><b>2. 三分钟体验路径</b><br />点击首页「体验完整决策流程」，按「发现问题 → 比较策略 → 生成名单 → 生成报告」四个步骤直接跳转真实模块；点击「查看示例报告」可打开七份样例 PDF。</div>
        <div><b>3. 筛选与口径隔离</b><br />各工作空间内部筛选与业务状态独立维护；切换空间不携带另一空间的筛选条件、模型缓存与货币口径。</div>
        <div><b>4. 数据与方法边界</b><br />所有结果来自本地历史数据或随机实验回放，预测时点严格排除未来信息；策略结论仅作历史探索性验证，不代表真实干预效果。方法术语与业务解释对照见 `docs/terminology_dictionary.md`。</div>
      </Space>
    </Modal>
  </div>
}
