import React, { useEffect, useMemo, useRef, useState } from 'react'
import { BrowserRouter, useLocation, useNavigate, useSearchParams, Routes, Route, Navigate } from 'react-router-dom'

import { Layout, Menu, Select, Button, Tag, Space, Alert, Tooltip, ConfigProvider, Dropdown } from 'antd'
import {
  DashboardOutlined, BarChartOutlined, WarningOutlined, SafetyCertificateOutlined,
  ExperimentOutlined, FileTextOutlined, DatabaseOutlined, MenuFoldOutlined,
  MenuUnfoldOutlined, HistoryOutlined, ReloadOutlined, HomeOutlined, SwapOutlined,
  TeamOutlined, ThunderboltOutlined, AimOutlined,
} from '@ant-design/icons'
import { api } from './api'
import type { Filters } from './types'
import { useResource, SourceTag } from './components'
import { Home } from './pages/Home'
import { Workbench } from './pages/Workbench'
import { Diagnostics } from './pages/Diagnostics'
import { Orders } from './pages/Orders'
import { DataManagement } from './pages/DataManagement'
import { SellerGovernance } from './pages/SellerGovernance'
import { StrategyLab } from './pages/StrategyLab'
import { ReportCenter } from './pages/ReportCenter'
import { Workbench as HsWorkbench } from './hillstrom/pages/Workbench'
import { Customers as HsCustomers } from './hillstrom/pages/Customers'
import { Experiments as HsExperiments } from './hillstrom/pages/Experiments'
import { Uplift as HsUplift } from './hillstrom/pages/Uplift'
import { Lab as HsLab } from './hillstrom/pages/Lab'
import { DataManagement as HsDataManagement } from './hillstrom/pages/DataManagement'
import { CustomDataPage as HsCustomDataPage } from './hillstrom/pages/CustomDataPage'
import { Reports as HsReports } from './hillstrom/pages/Reports'
import { apiGet as hsApiGet, getActiveDataset as hsGetActiveDataset, getActiveExperiment as hsGetActiveExperiment } from './hillstrom/api'

const { Sider, Header, Content } = Layout

const OLIST_PREFIX = '/olist'
const OLIST_COLOR = '#2454D7'
const HILLSTROM_COLOR = '#7C3AED'
const NAV = [
  { key: '/olist/workbench', label: '01 工作台', icon: <DashboardOutlined />, ready: true },
  { key: '/olist/diagnostics', label: '02 经营诊断', icon: <BarChartOutlined />, ready: true },
  { key: '/olist/orders', label: '03 订单风险', icon: <WarningOutlined />, ready: true },
  { key: '/olist/sellers', label: '04 商家治理', icon: <SafetyCertificateOutlined />, ready: true },
  { key: '/olist/lab', label: '05 策略实验室', icon: <ExperimentOutlined />, ready: true },
  { key: '/olist/reports', label: '06 报告中心', icon: <FileTextOutlined />, ready: true },
  { key: '/olist/data', label: '07 数据管理', icon: <DatabaseOutlined />, ready: true },
]
const HS_NAV = [
  { key: '/hillstrom/workbench', label: '01 营销工作台', icon: <DashboardOutlined />, cap: 'workbench' },
  { key: '/hillstrom/customers', label: '02 客户分析', icon: <TeamOutlined />, cap: 'customers' },
  { key: '/hillstrom/experiments', label: '03 营销实验', icon: <ExperimentOutlined />, cap: 'experiments' },
  { key: '/hillstrom/uplift', label: '04 客户增量预测', icon: <AimOutlined />, cap: 'uplift' },
  { key: '/hillstrom/lab', label: '05 营销策略实验室', icon: <ThunderboltOutlined />, cap: 'lab' },
  { key: '/hillstrom/data', label: '06 营销数据管理', icon: <DatabaseOutlined />, cap: 'data' },
  { key: '/hillstrom/reports', label: '07 营销报告中心', icon: <FileTextOutlined />, cap: 'reports' },
] as const
const LEGACY_PATHS = ['/workbench', '/diagnostics', '/orders', '/sellers', '/lab', '/reports', '/data']

function useDocumentTitle(title: string) {
  useEffect(() => { document.title = title }, [title])
}

/** 统一工作空间切换器：切换时清空另一业务空间的筛选条件 */
function WorkspaceSwitcher({ current }: { current: 'olist' | 'hillstrom' }) {
  const navigate = useNavigate()
  const items = [
    { key: 'home', icon: <HomeOutlined />, label: 'DecisionFlow 平台首页' },
    { key: 'olist', icon: <DashboardOutlined />, label: 'Olist 电商经营工作空间' },
    { key: 'hillstrom', icon: <ExperimentOutlined />, label: 'Hillstrom 营销增长工作空间' },
  ]
  return <Dropdown menu={{
    items,
    selectedKeys: [current],
    onClick: ({ key }) => {
      if (key === 'home') navigate('/')
      if (key === 'olist') navigate('/olist/workbench')
      if (key === 'hillstrom') navigate('/hillstrom/workbench')
    },
  }} trigger={['click']}>
    <Button type="text" className="workspace-switch" icon={<SwapOutlined />}>
      {current === 'olist' ? 'Olist 电商经营工作空间' : 'Hillstrom 营销增长工作空间'}
    </Button>
  </Dropdown>
}

function InDevelopment({ name }: { name: string }) {
  return (
    <div className="page-head">
      <div className="page-title-row">
        <div><h1 className="page-title">{name}</h1><div className="page-desc">该模块属于后续开发阶段，当前版本尚未开放</div></div>
        <SourceTag type="历史实测" />
      </div>
      <Alert type="info" showIcon message={`${name} · 开发中`}
        description="当前版本完整开放「01 工作台」「02 经营诊断」「03 订单风险与客户干预」。为避免出现可点击但无实际功能的按钮，本页暂不提供模拟操作。" />
    </div>
  )
}

function LegacyRedirect() {
  const location = useLocation()
  const navigate = useNavigate()
  useEffect(() => {
    navigate(`${OLIST_PREFIX}${location.pathname}${location.search}`, { replace: true })
  }, [location.pathname, location.search, navigate])
  return null
}

function OlistShell() {
  const navigate = useNavigate()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const [collapsed, setCollapsed] = useState(false)
  useDocumentTitle('DecisionFlow · Olist 电商经营工作空间')

  const filters: Filters = useMemo(() => ({
    start_month: params.get('start_month') || undefined,
    end_month: params.get('end_month') || undefined,
    category: params.get('category') || undefined,
    customer_state: params.get('customer_state') || undefined,
    seller_state: params.get('seller_state') || undefined,
  }), [params])

  const health = useResource(() => api.health(), [])
  const meta = useResource(() => api.meta(), [])
  const platform = useResource(() => api.platformWorkspaces(), [])
  const dataSets = useResource(() => api.dataDatasets(), [])
  const currentDataset = dataSets.data?.datasets.find(d => d.dataset_id === dataSets.data?.active_dataset_id)

  const setFilter = (key: keyof Filters, val?: string) => {
    const next = new URLSearchParams(params)
    if (val) next.set(key, val)
    else next.delete(key)
    setParams(next)
  }
  const resetFilters = () => {
    const next = new URLSearchParams()
    const tab = params.get('tab')
    if (tab) next.set('tab', tab)
    setParams(next)
  }
  const activeFilterCount = Object.values(filters).filter(Boolean).length
  const months = meta.data?.months || []
  const metaFilters = meta.data

  const onMenuClick = ({ key }: { key: string }) => {
    const qs = params.toString()
    navigate(key + (qs ? `?${qs}` : ''))
  }
  const goHome = () => navigate('/')

  return (
    <Layout className="app-shell">
      <Sider collapsible collapsed={collapsed} trigger={null} width={224} className="app-sider" theme="light">
        <div className="brand" onClick={goHome} title="返回 DecisionFlow 平台首页">
          <div className="brand-mark" style={{ background: OLIST_COLOR }}>DF</div>
          {!collapsed && <div className="brand-text">
            <div className="brand-name">DecisionFlow</div>
            <div className="brand-sub">企业经营分析与策略决策平台</div>
          </div>}
        </div>
        <Menu mode="inline" selectedKeys={[location.pathname]} items={NAV.map(n => ({
          key: n.key, icon: n.icon, label: <Space size={6}>{n.label}{!n.ready && <Tag className="dev-tag">开发中</Tag>}</Space>,
        }))} onClick={onMenuClick} className="nav-menu" />
        <div className="sider-footer">
          <div className="sider-foot-line">模型 v{meta.data?.model_version || '1.0.0'}</div>
          <div className="sider-foot-line">历史数据回放模式</div>
        </div>
      </Sider>
      <Layout>
        <Header className="app-header">
          <Space size={12}>
            <Button type="text" icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
              onClick={() => setCollapsed(!collapsed)} />
            <WorkspaceSwitcher current="olist" />
            <Tag color="blue" className="ws-badge">Olist 工作空间</Tag>
            <Tag icon={<HistoryOutlined />} color="processing">{currentDataset ? `${currentDataset.dataset_name} · v${currentDataset.dataset_version}` : '历史数据回放'}</Tag>
            {health.data && <span className="header-range">数据范围 {health.data.data_range.start_month} ~ {health.data.data_range.end_month}</span>}
          </Space>
          <Space size={10}>
            <Button type="link" size="small" icon={<HomeOutlined />} onClick={goHome}>平台首页</Button>
            {health.loading ? <span className="status-line">检测服务中…</span>
              : health.error ? <Tag color="error" icon={<ReloadOutlined />} onClick={health.retry} style={{ cursor: 'pointer' }}>后端未连接 · 点击重试</Tag>
              : <Tag color="success" className="status-tag">数据状态正常</Tag>}
          </Space>
        </Header>
        <Content className="app-content">
          <div className="filter-bar">
            <span className="filter-label">全局筛选</span>
            <Select allowClear placeholder="开始月份" value={filters.start_month} onChange={v => setFilter('start_month', v)}
              options={months.map(m => ({ label: m, value: m }))} style={{ width: 128 }} />
            <span className="filter-sep">至</span>
            <Select allowClear placeholder="结束月份" value={filters.end_month} onChange={v => setFilter('end_month', v)}
              options={months.map(m => ({ label: m, value: m }))} style={{ width: 128 }} />
            <Select allowClear placeholder="全部品类" value={filters.category} onChange={v => setFilter('category', v)}
              options={(metaFilters?.categories || []).map(v => ({ label: v, value: v }))} style={{ width: 180 }} showSearch optionFilterProp="label" />
            <Select allowClear placeholder="买家州" value={filters.customer_state} onChange={v => setFilter('customer_state', v)}
              options={(metaFilters?.customer_states || []).map(v => ({ label: v, value: v }))} style={{ width: 120 }} showSearch optionFilterProp="label" />
            <Select allowClear placeholder="卖家州" value={filters.seller_state} onChange={v => setFilter('seller_state', v)}
              options={(metaFilters?.seller_states || []).map(v => ({ label: v, value: v }))} style={{ width: 120 }} showSearch optionFilterProp="label" />
            <Button onClick={resetFilters} disabled={activeFilterCount === 0}>重置</Button>
            {activeFilterCount > 0 && <Tooltip title="筛选条件已同步至全部模块，并在页面跳转时继承">
              <Tag color="blue" style={{ marginInlineEnd: 0 }}>已应用 {activeFilterCount} 项条件</Tag>
            </Tooltip>}
          </div>
          {health.error && <Alert type="error" showIcon style={{ marginBottom: 16 }}
            message="无法连接数据服务" description={`${health.error}。请确认分析服务已启动，然后点击重试。`} />}
          <Routes>
            <Route path="/workbench" element={<Workbench filters={filters} onReset={resetFilters} />} />
            <Route path="/diagnostics" element={<Diagnostics filters={filters} onReset={resetFilters} />} />
            <Route path="/orders" element={<Orders filters={filters} meta={metaFilters || undefined} />} />
            <Route path="/data" element={<DataManagement />} />
            <Route path="/sellers" element={<SellerGovernance filters={filters} />} />
            <Route path="/lab" element={<StrategyLab />} />
            <Route path="/reports" element={<ReportCenter filters={filters} />} />
            {NAV.filter(n => !n.ready).map(n =>
              <Route key={n.key} path={n.key.replace(OLIST_PREFIX, '')} element={<InDevelopment name={n.label.replace(/^\d+\s*/, '')} />} />)}
            <Route path="*" element={<Navigate to="/olist/workbench" replace />} />
          </Routes>
        </Content>
      </Layout>
    </Layout>
  )
}

/** Hillstrom 工作空间：复用统一平台外壳与导航，业务页面保留冻结版本全部逻辑 */
function HillstromShell() {
  const navigate = useNavigate()
  const location = useLocation()
  const [collapsed, setCollapsed] = useState(false)
  useDocumentTitle('DecisionFlow · Hillstrom 营销增长工作空间')

  const platform = useResource(() => api.platformHealth(), [])
  const registry = useResource(() => api.platformWorkspaces(), [])
  const ws = registry.data?.workspaces.find(w => w.workspace_id === 'hillstrom')
  const runtime = platform.data?.workspaces_health?.hillstrom
  const unavailable = runtime?.status === 'unavailable'
  const activeKey = HS_NAV.find(i => location.pathname === i.key || location.pathname.startsWith(i.key + '/'))?.key || '/hillstrom/workbench'
  const [hsContext, setHsContext] = useState<any>(null)
  const [hsReloadSeq, setHsReloadSeq] = useState(0)
  useEffect(() => {
    const refresh = () => setHsReloadSeq(s => s + 1)
    window.addEventListener('decisionflow-dataset-change', refresh)
    return () => window.removeEventListener('decisionflow-dataset-change', refresh)
  }, [])
  const hsCtxSeq = useRef(0)
  useEffect(() => {
    const seq = ++hsCtxSeq.current
    hsApiGet('/data/context', {
      ...(hsGetActiveExperiment() ? { experiment_id: hsGetActiveExperiment() } : {}),
    }).then(d => { if (seq === hsCtxSeq.current) setHsContext(d) })
      .catch(() => { if (seq === hsCtxSeq.current) setHsContext(null) })
  }, [location.pathname, hsGetActiveDataset(), hsReloadSeq])
  const hsCaps = hsContext?.capabilities || {}
  const hsReason = (cap: string) => hsCaps[cap]?.reason || ''
  const hsActiveCap = activeKey.slice('/hillstrom/'.length)
  const hsIsCustom = !!hsContext && hsContext.display_class !== 'historical_demo'
  const hsCustomPages = ['workbench', 'customers', 'experiments', 'uplift', 'lab']
  const hsBlocked = hsActiveCap !== 'data' && hsCaps[hsActiveCap] !== undefined && hsCaps[hsActiveCap].enabled === false
  const goHome = () => navigate('/')

  return (
    <Layout className="app-shell">
      <Sider collapsible collapsed={collapsed} trigger={null} width={224} className="app-sider" theme="light">
        <div className="brand" onClick={goHome} title="返回 DecisionFlow 平台首页">
          <div className="brand-mark" style={{ background: HILLSTROM_COLOR }}>DF</div>
          {!collapsed && <div className="brand-text">
            <div className="brand-name">DecisionFlow</div>
            <div className="brand-sub">企业经营分析与策略决策平台</div>
          </div>}
        </div>
        <Menu mode="inline" selectedKeys={[activeKey]} items={HS_NAV.map(n => {
          const disabled = hsCaps[n.cap] !== undefined && hsCaps[n.cap].enabled === false
          return {
            key: n.key, icon: n.icon, disabled,
            label: disabled ? <Tooltip title={hsReason(n.cap)}>{n.label}</Tooltip> : n.label,
          }
        })} onClick={({ key }) => navigate(key)} className="nav-menu" />
        <div className="sider-footer">
          <div className="sider-foot-line">模型 {ws?.model_versions?.frozen_model || 'hillstrom_frozen_v1'}</div>
          <div className="sider-foot-line">营销实验回放 · USD</div>
        </div>
      </Sider>
      <Layout>
        <Header className="app-header">
          <Space size={12}>
            <Button type="text" icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
              onClick={() => setCollapsed(!collapsed)} />
            <WorkspaceSwitcher current="hillstrom" />
            <Tag color="purple" className="ws-badge">Hillstrom 工作空间</Tag>
            <Tag icon={<HistoryOutlined />} color="processing">实验数据回放</Tag>
            <span className="header-range">64,000 条实验记录 · 开发集 51,200 / 测试集 12,800</span>
          </Space>
          <Space size={10}>
            <Button type="link" size="small" icon={<HomeOutlined />} onClick={goHome}>平台首页</Button>
            {platform.loading ? <span className="status-line">检测服务中…</span>
              : unavailable ? <Tag color="error" icon={<ReloadOutlined />} onClick={platform.retry} style={{ cursor: 'pointer' }}>Hillstrom 后端不可用 · 点击重试</Tag>
              : <Tag color="success" className="status-tag">数据状态正常</Tag>}
          </Space>
        </Header>
        <Content className="app-content">
          {unavailable && <Alert type="warning" showIcon style={{ marginBottom: 16 }}
            message="Hillstrom 业务后端暂不可用"
            description={`无法连接 127.0.0.1:8100（${runtime?.reason || '服务未启动'}）。Olist 工作空间不受影响，可继续正常使用；恢复后点击右上角重试。`} />}
          {hsContext && <Alert style={{ marginBottom: 16 }} type={hsIsCustom ? 'warning' : 'info'}
            showIcon message={<Space>
              <Tag color={hsIsCustom ? 'orange' : 'purple'}>{hsIsCustom ? '自有数据' : '当前数据集'}：{hsContext.version?.dataset_name}</Tag>
              <span className="hs-mono">v{hsContext.version?.active_version}</span>
              <span>货币单位 USD · 冻结模型 {hsContext.version?.model_version}</span>
              <a onClick={() => navigate('/hillstrom/data')}>切换 / 管理数据集</a>
            </Space>}
            description={hsIsCustom
              ? `${hsContext.data_source_label} · ${hsContext.data_source_policy}`
              : '历史演示与自有数据严格隔离；不会用演示库真实结果填充自有数据页面。'} />}
          {!hsContext ? <div>正在加载当前数据集上下文…</div>
            : hsBlocked
              ? <Alert type="error" showIcon message="当前页面能力不可用"
                  description={`${hsReason(hsActiveCap) || '当前活动数据集不支持直接进入该页面'}，请先在营销数据管理中完成对应导入或切换回历史演示。`} />
              : (hsIsCustom && hsCustomPages.includes(hsActiveCap)
                ? <HsCustomDataPage page={hsActiveCap} />
                : <Routes>
                    <Route path="/workbench" element={<HsWorkbench />} />
                    <Route path="/customers" element={<HsCustomers />} />
                    <Route path="/experiments" element={<HsExperiments />} />
                    <Route path="/uplift" element={<HsUplift />} />
                    <Route path="/lab" element={<HsLab />} />
                    <Route path="/data" element={<HsDataManagement />} />
                    <Route path="/reports" element={<HsReports />} />
                    <Route path="*" element={<Navigate to="/hillstrom/workbench" replace />} />
                  </Routes>)}
          <div className="hs-footer">
            {hsContext?.footer_note || '数据来源：Hillstrom Email Marketing Dataset（scikit-uplift hillstrom-v1）· 全部统计结果基于真实实验数据 · 成本与毛利率为情景假设 · 与 Olist 数据与模型完全隔离'}
          </div>
        </Content>
      </Layout>
    </Layout>
  )
}

function AppRoutes() {
  const location = useLocation()
  const isHillstrom = location.pathname.startsWith('/hillstrom')
  const primary = isHillstrom ? HILLSTROM_COLOR : OLIST_COLOR
  return <ConfigProvider theme={{
    token: { colorPrimary: primary, colorText: '#172B4D', colorTextSecondary: '#64748B',
      colorBgLayout: '#F5F7FA', borderRadius: 8, fontFamily: 'Inter, "Source Han Sans SC", "Microsoft YaHei", sans-serif' },
    components: { Menu: { itemSelectedBg: isHillstrom ? '#F3EEFF' : '#EBF1FF', itemSelectedColor: primary } },
  }}>
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/olist/*" element={<OlistShell />} />
      <Route path="/hillstrom/*" element={<HillstromShell />} />
      {LEGACY_PATHS.map(p => <Route key={p} path={p} element={<LegacyRedirect />} />)}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  </ConfigProvider>
}

export default function App() {
  return <BrowserRouter><AppRoutes /></BrowserRouter>
}
