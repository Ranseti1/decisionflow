import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Button, Card, Collapse, Empty, InputNumber, Select, Slider, Space, Table, Tabs, Tag, Tooltip } from 'antd'
import { apiGet, apiPost, pct, usd } from '../api'
import { Chart, Kpi, Loading, Panel } from '../components'

const SHARES = [0.10, 0.20, 0.30, 0.50, 1.00]
const MODEL_STRATEGIES = ['B4-A', 'B4-B', 'B4-C']

const EVIDENCE_TAG: Record<string, { color: string; text: string }> = {
  primary: { color: 'purple', text: '主要预注册比较' },
  secondary: { color: 'blue', text: '次要预注册比较' },
  exploratory: { color: 'orange', text: '探索性比较' },
  identical_policy: { color: 'default', text: '策略等价' },
}
const FAMILY_LABELS: Record<string, string> = {
  A_primary: '全量发送主要模型比较',
  A_secondary_vs_P0: '全量策略相对不发送对照',
  A_secondary_vs_P1: '全量策略相对全量发送对照',
  B_primary_B4_vs_B1: '主要预注册：增量模型相对历史消费排序',
  B_secondary_vs_B0: '同预算随机触达对照',
  'B_secondary_B4-A_vs_prob': '增量模型 A 相对概率排序',
  'B_secondary_B4-B_vs_prob': '增量模型 B 相对概率排序',
  'B_secondary_B4-C_vs_prob': '增量模型 C 相对概率排序',
  B_sensitivity_q10_B4_vs_B1: '10% 预算增量模型敏感性比较',
  B_sensitivity_q30_B4_vs_B1: '30% 预算增量模型敏感性比较',
  B_sensitivity_q50_B4_vs_B1: '50% 预算增量模型敏感性比较',
  C_primary_P6_vs_P1: '主要预注册：个性化策略相对全量发送',
  C_secondary_P6_vs_P0: '个性化策略相对不发送对照',
  exploratory_user_defined: '自由探索性比较（未预注册）',
  identical_policy: '恒等策略（不作为统计证据）',
}
const evidenceTag = (type?: string, level?: string) => {
  const e = EVIDENCE_TAG[type || ''] || { color: 'orange', text: level || '探索性比较' }
  return <Tag color={e.color}>{e.text}</Tag>
}
const familyText = (family?: string) => FAMILY_LABELS[family || ''] || '自由探索性比较（未预注册）'
const pText = (v: number | null | undefined, digits = 4) =>
  v == null ? '未提供确认性校正值' : v.toFixed(digits)
const ciText = (lo?: number | null, hi?: number | null, digits = 4) =>
  lo == null || hi == null ? 'N/A' : `[${usd(lo, digits)}, ${usd(hi, digits)}]`

/** 收入差与人均贡献利润差及其配对 95% 区间（禁止平移为绝对策略价值区间） */
const DifferenceChart: React.FC<{ comp: any }> = ({ comp }) => {
  const cats = ['人均收入差', '人均贡献利润差']
  const rows = [
    [0, comp.ci_low, comp.ci_high, comp.delta_revenue_usd],
    [1, comp.profit_ci_low_usd, comp.profit_ci_high_usd, comp.delta_profit_per_customer_usd],
  ]
  return <Chart height={210} option={{
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => {
        const v = p.value || []
        return `${cats[v[0]]}<br/>点估计：${usd(v[3], 4)} USD/人<br/>配对 95% 区间：${ciText(v[1], v[2], 4)} USD/人`
      },
    },
    grid: { left: 110, right: 32, top: 18, bottom: 36 },
    xAxis: { type: 'value', name: 'USD/人（相对差）', nameLocation: 'middle', nameGap: 24, axisLabel: { fontSize: 11 } },
    yAxis: { type: 'category', data: cats, axisLabel: { fontSize: 12 } },
    series: [{
      type: 'custom',
      name: '差值与配对 95% 区间',
      renderItem: (_: any, api: any) => {
        const y = api.coord([0, api.value(0)])[1]
        const lo = api.coord([api.value(1), 0])[0]
        const hi = api.coord([api.value(2), 0])[0]
        const pt = api.coord([api.value(3), 0])[0]
        return {
          type: 'group',
          children: [
            { type: 'line', shape: { x1: lo, y1: y, x2: hi, y2: y }, style: { stroke: '#7C3AED', lineWidth: 3 } },
            { type: 'line', shape: { x1: lo, y1: y - 7, x2: lo, y2: y + 7 }, style: { stroke: '#7C3AED', lineWidth: 2 } },
            { type: 'line', shape: { x1: hi, y1: y - 7, x2: hi, y2: y + 7 }, style: { stroke: '#7C3AED', lineWidth: 2 } },
            { type: 'circle', shape: { cx: pt, cy: y, r: 6 }, style: { fill: '#7C3AED', stroke: '#fff', lineWidth: 1.5 } },
          ],
        }
      },
      data: rows,
    }],
  }} />
}

export const Lab: React.FC = () => {
  const [q, setQ] = useState(0.20)
  const [g, setG] = useState(0.40)
  const [c, setC] = useState(0.05)
  const [tab, setTab] = useState('compare')

  const [sim, setSim] = useState<any>(null)
  const [marg, setMarg] = useState<any>(null)
  const [be, setBe] = useState<any>(null)
  const [beP1P0, setBeP1P0] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')

  const [sA, setSA] = useState('B1')
  const [sB, setSB] = useState('B0')
  const [comp, setComp] = useState<any>(null)
  const [compLoading, setCompLoading] = useState(false)
  const [compErr, setCompErr] = useState('')

  const [modelStrategy, setModelStrategy] = useState('B4-A')
  const [fixedCost, setFixedCost] = useState(0)
  const [inv, setInv] = useState<any>(null)
  const [invLoading, setInvLoading] = useState(false)
  const [invErr, setInvErr] = useState('')

  const seqRef = useRef(0)
  const compareSeqRef = useRef(0)
  const invSeqRef = useRef(0)

  const label = useCallback((code: string) => sim?.strategy_labels?.[code] || code, [sim])

  const runCompare = useCallback((a: string, b: string) => {
    const seq = ++compareSeqRef.current
    setComp(null); setCompErr(''); setCompLoading(true)
    apiPost('/strategy/compare', {
      strategy_a: a, strategy_b: b, budget_share: q, gross_margin: g, send_cost_usd: c,
    }).then((d: any) => {
      if (seq !== compareSeqRef.current) return
      setComp(d); setCompLoading(false)
    }).catch((e: any) => {
      if (seq !== compareSeqRef.current) return
      setCompErr(e.message); setCompLoading(false)
    })
  }, [q, g, c])

  // 情景参数变化：作废旧请求、清空旧结果，按当前预算重置对比策略并刷新
  useEffect(() => {
    const seq = ++seqRef.current
    compareSeqRef.current += 1
    invSeqRef.current += 1
    setLoading(true); setErr('')
    setComp(null); setCompErr(''); setCompLoading(false)
    setInv(null); setInvErr(''); setInvLoading(false)
    const nextA = q === 1.0 ? 'P1' : 'B1'
    const nextB = q === 1.0 ? 'P0' : 'B0'
    setSA(nextA); setSB(nextB)
    const baseB = q < 1.0 ? 'B0' : 'P0'
    Promise.all([
      apiGet('/strategy/simulate', { budget_share: q, gross_margin: g, send_cost_usd: c }),
      apiGet('/strategy/marginal', { gross_margin: g, send_cost_usd: c }),
      apiGet('/strategy/break-even', { strategy_a: 'P1', strategy_b: baseB, budget_share: q, gross_margin: g }),
      apiGet('/strategy/break-even', { strategy_a: 'P1', strategy_b: 'P0', budget_share: 1.0, gross_margin: g }),
    ]).then(([s, m, b, bFull]) => {
      if (seq !== seqRef.current) return
      setSim(s); setMarg(m); setBe(b); setBeP1P0(bFull); setLoading(false)
      runCompare(nextA, nextB)
    }).catch((e: any) => {
      if (seq !== seqRef.current) return
      setErr(e.message); setLoading(false)
    })
  }, [q, g, c, runCompare])

  useEffect(() => {
    if (q >= 1.0) {
      invSeqRef.current += 1
      setInv(null); setInvErr(''); setInvLoading(false)
      return
    }
    const seq = ++invSeqRef.current
    setInvLoading(true); setInvErr(''); setInv(null)
    apiPost('/strategy/investment', {
      strategy: modelStrategy, budget_share: q, gross_margin: g,
      send_cost_usd: c, extra_fixed_cost_usd: fixedCost,
    }).then((d: any) => {
      if (seq !== invSeqRef.current) return
      setInv(d); setInvLoading(false)
    }).catch((e: any) => {
      if (seq !== invSeqRef.current) return
      setInvErr(e.message); setInvLoading(false)
    })
  }, [q, g, c, modelStrategy, fixedCost])

  const changeParam = (setter: (v: number) => void, v: number) => {
    compareSeqRef.current += 1
    invSeqRef.current += 1
    setComp(null); setCompErr(''); setCompLoading(false)
    setInv(null); setInvErr(''); setInvLoading(false)
    setter(v)
  }

  const selectCompare = (a: string, b: string) => {
    setSA(a); setSB(b)
    runCompare(a, b)
  }

  const strategyOptions = (q === 1.0 ? ['P0', 'P1'] : ['P0', 'P1', ...(sim?.allowed_strategies || []).filter((x: string) => x.startsWith('B'))])
    .filter((v, i, a) => a.indexOf(v) === i)
    .map((code: string) => ({
      value: code,
      label: label(code) + (q === 1.0 && code === 'P1' ? '（含全部发送策略）' : ''),
      title: sim?.strategy_technical_names?.[code] || code,
    }))

  const targeted = Math.round(12800 * q)
  const baseline = sim?.comparison_baseline || 'B0'
  const b1Row = sim?.strategies?.find((r: any) => r.strategy === 'B1')
  const p1Row = sim?.strategies?.find((r: any) => r.strategy === 'P1')

  const presets: { text: string; a: string; b: string }[] = q === 1.0
    ? [{ text: '全量发送 vs 不发送', a: 'P1', b: 'P0' }]
    : [
      { text: '历史消费排序 vs 随机触达', a: 'B1', b: 'B0' },
      { text: '历史消费排序 vs 收入增量模型 C', a: 'B1', b: 'B4-C' },
      { text: '历史消费排序 vs 全量发送', a: 'B1', b: 'P1' },
      { text: '全量发送 vs 不发送', a: 'P1', b: 'P0' },
    ]

  return <>
    <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 12 }}>
      <h1 className="hs-page-title">营销策略实验室</h1>
      <Tag color="purple" style={{ marginBottom: 4 }}>历史实验回放 · 情景假设</Tag>
    </div>

    <div className="hs-filter" style={{ marginBottom: 12 }}>
      <div style={{ minWidth: 150 }}>
        <div className="hs-kpi-title">营销覆盖率</div>
        <Select className="hs-select-share" value={q} onChange={(v: number) => changeParam(setQ, v)} style={{ width: 145, marginTop: 4 }}
          options={SHARES.map(s => ({ value: s, label: `${pct(s, 0)} · ${(12800 * s).toLocaleString()} 人` }))} />
      </div>
      <div style={{ minWidth: 170 }}>
        <div className="hs-kpi-title">商品毛利率（情景假设） {pct(g, 0)}</div>
        <Slider min={0} max={0.8} step={0.05} value={g} onChange={(v: number) => changeParam(setG, v)} style={{ width: 160, margin: '6px 0 0' }} />
      </div>
      <div style={{ minWidth: 170 }}>
        <div className="hs-kpi-title">单封触达成本（情景假设） {usd(c, 3)}</div>
        <Slider min={0} max={0.15} step={0.005} value={c} onChange={(v: number) => changeParam(setC, v)} style={{ width: 160, margin: '6px 0 0' }} />
      </div>
      <Tooltip title="仅按当前预算档位估算的参考支出；跨预算对比时，方案 A、B 的实际触达支出分别见对比结果，不等同于该参考值。">
        <div style={{ minWidth: 165 }}>
          <div className="hs-kpi-title">当前档位参考支出</div>
          <div className="hs-kpi-value" style={{ fontSize: 20, marginTop: 4 }}>{usd(targeted * c, 2)}</div>
        </div>
      </Tooltip>
      <div style={{ flex: 1, minWidth: 180 }}>
        <div className="hs-footnote" style={{ marginTop: 0 }}>
          毛利率与单封成本为情景假设，不是企业真实经营成本；所有收益均来自历史实验保留样本离线评价。
        </div>
      </div>
    </div>

    {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 12 }} />}

    <Loading loading={loading}>{sim && <Tabs activeKey={tab} onChange={setTab} items={[
      {
        key: 'compare', label: '方案对比', children: <>
          <Card className="hs-card" size="small" style={{ marginBottom: 14 }}>
            <Space wrap style={{ width: '100%' }}>
              <span className="hs-kpi-title">方案 A</span>
              <Tooltip title={sim?.strategy_technical_names?.[sA]}>
                <Select className="hs-select-a" value={sA} onChange={(v: string) => selectCompare(v, sB)} style={{ width: 210 }} options={strategyOptions} />
              </Tooltip>
              <span style={{ color: '#7C3AED', fontWeight: 700 }}>VS</span>
              <span className="hs-kpi-title">方案 B</span>
              <Tooltip title={sim?.strategy_technical_names?.[sB]}>
                <Select className="hs-select-b" value={sB} onChange={(v: string) => selectCompare(sA, v)} style={{ width: 210 }} options={strategyOptions} />
              </Tooltip>
              <Button onClick={() => runCompare(sA, sB)} loading={compLoading}>重新计算</Button>
            </Space>
            <div style={{ marginTop: 8 }}>
              <span className="hs-kpi-title" style={{ marginRight: 8 }}>典型场景：</span>
              {presets.map(p => <Button key={p.text} size="small" style={{ marginRight: 6, marginBottom: 6 }}
                onClick={() => selectCompare(p.a, p.b)}>{p.text}</Button>)}
            </div>
          </Card>

          {compLoading && <div className="hs-footnote" style={{ padding: '8px 0' }}>正在计算当前选择的结果...</div>}
          {compErr && <Alert type="error" showIcon message={compErr} description="可点击「重新计算」重试，或更换方案组合。"
            style={{ marginBottom: 12 }} />}
          {!compLoading && !comp && !compErr && <Empty description="请选择方案 A、B 后查看对比结果" />}
          {comp && <>
            <div className="hs-lab-hero">
              <Kpi title="预计总贡献利润差（方案 A − 方案 B）" value={usd(comp.total_delta_profit_usd, 2)}
                hint={`人均 ${usd(comp.delta_profit_per_customer_usd, 4)} · 总额 95% 区间 ${ciText(comp.profit_ci_low_usd * comp.n_holdout, comp.profit_ci_high_usd * comp.n_holdout, 2)}`} />
              <Kpi title="人均收入差" value={usd(comp.delta_revenue_usd, 4)}
                hint={`人均 95% 区间 ${ciText(comp.ci_low, comp.ci_high, 4)} USD · ${comp.effect_direction_label}`} />
              <Kpi title="触达人数 / 成本差" value={`${(comp.n_targeted_a - comp.n_targeted_b).toLocaleString()} 人`}
                hint={`方案 A ${comp.n_targeted_a.toLocaleString()} 人（${usd(comp.cost_a_usd, 2)}） · 方案 B ${comp.n_targeted_b.toLocaleString()} 人（${usd(comp.cost_b_usd, 2)}）`} />
            </div>

            <Card className="hs-decision-card" size="small" style={{ marginBottom: 14 }}>
              <div className="hs-decision-title">当前建议：{comp.decision_summary}</div>
              <div className="hs-decision-body">
                {comp.decision_reason}
              </div>
              {comp.coverage_clarification && Math.abs((comp.send_share_a ?? q) - (comp.send_share_b ?? q)) > 1e-9 &&
                <div className="hs-footnote" style={{ marginTop: 6 }}>{comp.coverage_clarification}</div>}
              <div className="hs-decision-next"><strong>建议下一步：</strong>{comp.recommended_next_step}</div>
              <div style={{ marginTop: 8 }}>
                <Tag color="purple">{comp.evidence_strength}</Tag>
                <Tag color={EVIDENCE_TAG[comp.evidence_type]?.color || 'default'}>{comp.evidence_level}</Tag>
                {(comp.decision_tags || []).map((t: string) => <Tag key={t}>{t}</Tag>)}
              </div>
            </Card>

            <Panel title="方案差值与配对置信区间" subtitle="仅展示方案 A 相对方案 B 的差值区间；人均与总额已分别标注，不代表任一方案的绝对经营收益。">
              <DifferenceChart comp={comp} />
            </Panel>

            <Collapse style={{ marginTop: 14 }} items={[
              {
                key: 'detail', label: '详细统计依据（展开查看）', children: <Table size="small" pagination={false} rowKey="k" scroll={{ x: 'max-content' }}
                  dataSource={[
                    { k: '对比方向', v: `${comp.label_a} 相对 ${comp.label_b}` },
                    { k: '实际覆盖率与触达人数', v: `方案 A ${pct(comp.send_share_a, 0)} / ${comp.n_targeted_a.toLocaleString()} 人；方案 B ${pct(comp.send_share_b, 0)} / ${comp.n_targeted_b.toLocaleString()} 人` },
                    { k: '触达人数与预计支出', v: `${comp.n_targeted_a.toLocaleString()} 人 / ${usd(comp.cost_a_usd, 2)} vs ${comp.n_targeted_b.toLocaleString()} 人 / ${usd(comp.cost_b_usd, 2)}` },
                    { k: '成本单位与触达率差', v: `单封触达成本 ${usd(comp.unit_send_cost_usd, 3)}（单封成本差 $0.00）· 人均触达成本差 ${usd(comp.delta_cost_per_customer_usd, 4)} · 总触达成本差 ${usd(comp.total_cost_delta_usd, 2)} · 触达人数差 ${(comp.n_targeted_a - comp.n_targeted_b).toLocaleString()} 人 · 触达率差 ${comp.delta_send_share_pp >= 0 ? '+' : ''}${comp.delta_send_share_pp.toFixed(0)} 个百分点 · 相对触达量变化 ${comp.relative_send_volume_change == null ? '不适用' : `${comp.relative_send_volume_change < 0 ? '减少' : '增加'} ${Math.abs(comp.relative_send_volume_change * 100).toFixed(0)}%`}` },
                    { k: '经济拆解（总额）', v: comp.cost_breakdown ? Object.entries(comp.cost_breakdown).map(([k2, v2]) => `${k2} ${v2}`).join(' · ') : 'N/A' },
                    { k: '完整经济判断', v: comp.decision_dimensions?.['经济判断'] || 'N/A' },
                    { k: '人均收入差与 95% 区间', v: `${usd(comp.delta_revenue_usd, 4)}，${ciText(comp.ci_low, comp.ci_high)}` },
                    { k: '证据等级与比较分族', v: `${comp.evidence_level} · ${familyText(comp.comparison_family)}` },
                    { k: '多重比较校正', v: `原始 P 值 ${pText(comp.p_raw, 6)} · 校正 P 值 ${pText(comp.p_adjusted, 6)}` },
                    { k: '研究登记方向', v: comp.preregistered_direction == null ? '未预注册' : (comp.direction_matches_research ? '与研究登记方向一致' : '与研究登记方向相反，已继承相同分族与校正结果') },
                    { k: '收益方向与增量 ROI', v: `${comp.effect_direction_label} · ${comp.incremental_roi == null ? '不适用' : comp.incremental_roi.toFixed(2)}（${comp.incremental_roi_note || '仅当 A 发送更多时定义'}）` },
                    { k: '策略变化人数与相关购买事件', v: comp.changed_diagnostics_applicable
                      ? `${comp.n_changed_decisions.toLocaleString()} 人变化；相关购买 ${comp.n_changed_purchases_relevant} 次（全部变化内 ${comp.n_changed_purchases_all} 次）`
                      : (comp.changed_diagnostics_note || '不适用（含解析随机策略）') },
                    { k: '方案技术编号', v: `${comp.technical_name_a} vs ${comp.technical_name_b}` },
                  ]}
                  columns={[{ title: '指标', dataIndex: 'k', width: 220 }, { title: '结果', dataIndex: 'v' }]} /> },
                {
                  key: 'method', label: '方法与风险说明（展开查看）', children: <div className="hs-footnote" style={{ marginTop: 0 }}>
                    <div>{comp.evidence_note}</div>
                    <div>仅开放研究已评价的 10/20/30/50/100% 档位，不插值生成未验证档位；100% 时所有发送策略等价并归并为全量发送。</div>
                    <div>统计推断沿用研究预注册分族与多重比较校正，不针对当前勾选临时重算；不显著不能解释为等效，显著也不构成上线决定。</div>
                    <div>保留样本 12,800 人、115 次购买，仅用于冻结策略评价，不是另一次独立随机实验；新客户评分不继承历史实验的因果收益。</div>
                  </div>,
                },
              ]} />
          </>}
        </>,
      },
      {
        key: 'simulate', label: '策略模拟', children: <>
          <div className="hs-lab-hero">
            <Kpi title="可参与客户" value={sim.n_holdout.toLocaleString()} hint="冻结保留样本，非企业真实客户数" />
            <Kpi title="预计触达人数" value={targeted.toLocaleString()} hint={`覆盖率 ${pct(q, 0)}；触达支出 ${usd(targeted * c, 2)}`} />
            <Kpi title="预计人均收入（历史消费排序）" value={b1Row ? usd(b1Row.v_dr_usd, 3) : usd(p1Row?.v_dr_usd, 3)}
              hint={q < 1 ? 'DR 主评价估计' : '100% 归并全量发送'} />
            <Kpi title="相对不发送人均收入增量（历史消费排序）" value={b1Row ? usd(b1Row.comparisons.P0.delta_revenue_usd, 3) : usd(p1Row?.comparisons.P0.delta_revenue_usd, 3)}
              hint={`人均 95% 区间 ${b1Row ? ciText(b1Row.comparisons.P0.ci_low, b1Row.comparisons.P0.ci_high, 3) : ciText(p1Row?.comparisons.P0.ci_low, p1Row?.comparisons.P0.ci_high, 3)}`} />
          </div>
          <Panel title="各营销方案经济价值与证据等级"
            subtitle={`当前基准：${label(baseline)}；业务名称优先，技术编号见下表。DR 主评价模型与 IPW 分配概率细节可在方法说明中查看。`}>
            <Chart option={{
              tooltip: { trigger: 'axis' },
              legend: { data: ['人均收入（主评价）', '人均收入（敏感性）'], top: 0 },
              grid: { left: 56, right: 24, top: 36, bottom: 72 },
              xAxis: { type: 'category', data: sim.strategies.map((r: any) => r.label), axisLabel: { rotate: 22, interval: 0, fontSize: 11 } },
              yAxis: { type: 'value', name: 'USD/人' },
              series: [
                { name: '人均收入（主评价）', type: 'bar', barMaxWidth: 34, data: sim.strategies.map((r: any) => r.v_dr_usd) },
                { name: '人均收入（敏感性）', type: 'line', data: sim.strategies.map((r: any) => r.v_dr_sensitivity_usd) },
              ],
            }} />
            <Table size="small" pagination={false} rowKey="strategy" style={{ marginTop: 12 }} scroll={{ x: 'max-content' }}
              dataSource={sim.strategies}
              columns={[
                { title: '营销方案', fixed: 'left', render: (_: any, r: any) => <Tooltip title={r.technical_name}><div>{r.label}</div></Tooltip> },
                { title: '触达人数', render: (_: any, r: any) => r.n_targeted.toLocaleString() },
                { title: '触达成本', render: (_: any, r: any) => usd(r.n_targeted * c, 2) },
                { title: '预计人均收入', render: (_: any, r: any) => usd(r.v_dr_usd, 4) },
                { title: '相对不发送人均收入差', render: (_: any, r: any) => usd(r.comparisons.P0.delta_revenue_usd, 4) },
                { title: '相对不发送人均 95% 区间', render: (_: any, r: any) => ciText(r.comparisons.P0.ci_low, r.comparisons.P0.ci_high) },
                { title: '预计总增量贡献利润', render: (_: any, r: any) => usd(r.comparisons.P0.total_delta_profit_usd, 2) },
                { title: `相对${label(baseline)}证据等级`, render: (_: any, r: any) => evidenceTag(r.comparisons[baseline].evidence_type, r.comparisons[baseline].evidence_level) },
                { title: '原始 P 值 / 校正 P 值', render: (_: any, r: any) => {
                  const x = r.comparisons[baseline]
                  return `${pText(x.p_raw, 6)} / ${pText(x.p_adjusted, 6)}`
                } },
              ]} />
            <div className="hs-footnote">{sim.top_strategy_note} {q === 1.0 ? sim.full_coverage_equivalence : ''}</div>
            <Collapse style={{ marginTop: 10 }} items={[{ key: 'm', label: '评价方法与风险说明', children: <div className="hs-footnote" style={{ marginTop: 0 }}>
              {sim.statistical_caveats.map((x: string, i: number) => <div key={i}>· {x}</div>)}
            </div> }]} />
          </Panel>
        </>,
      },
      {
        key: 'marginal', label: '预算扩张', children: <>
          <Panel title="新增触达客户的边际收益（历史消费排序）"
            subtitle="相邻已评价档位差，探索性分析；不自动宣称存在最优预算。">
            <div className="hs-warn" style={{ marginBottom: 12 }}>{marg?.budget_claim_note}</div>
            <Chart option={{
              tooltip: { trigger: 'axis' },
              legend: { data: ['每封边际收入', '每封边际贡献利润', '边际收入区间下界', '边际收入区间上界'], top: 0 },
              grid: { left: 56, right: 24, top: 36, bottom: 48 },
              xAxis: { type: 'category', data: marg.intervals.map((r: any) => `${pct(r.from_share, 0)}→${pct(r.to_share, 0)}`), axisLabel: { fontSize: 11 } },
              yAxis: { type: 'value', name: 'USD/封' },
              series: [
                { name: '每封边际收入', type: 'bar', barMaxWidth: 36, data: marg.intervals.map((r: any) => r.marginal_revenue_per_send_usd) },
                { name: '每封边际贡献利润', type: 'line', data: marg.intervals.map((r: any) => r.marginal_profit_per_send_usd) },
                { name: '边际收入区间下界', type: 'line', lineStyle: { type: 'dashed' }, data: marg.intervals.map((r: any) => r.marginal_revenue_ci_low_usd) },
                { name: '边际收入区间上界', type: 'line', lineStyle: { type: 'dashed' }, data: marg.intervals.map((r: any) => r.marginal_revenue_ci_high_usd) },
              ],
            }} />
            <Table size="small" pagination={false} rowKey="from_share" style={{ marginTop: 12 }} scroll={{ x: 'max-content' }}
              dataSource={marg.intervals}
              columns={[
                { title: '覆盖变化', render: (_: any, r: any) => `${pct(r.from_share, 0)} → ${pct(r.to_share, 0)}` },
                { title: '新增触达', render: (_: any, r: any) => r.added_sends.toLocaleString() },
                { title: '累计人均收入变化', render: (_: any, r: any) => usd(r.delta_revenue_per_customer_usd, 4) },
                { title: '每封边际收入', render: (_: any, r: any) => usd(r.marginal_revenue_per_send_usd, 4) },
                { title: '边际收入 95% 区间', render: (_: any, r: any) => ciText(r.marginal_revenue_ci_low_usd, r.marginal_revenue_ci_high_usd, 3) },
                { title: '每封边际贡献利润', render: (_: any, r: any) => usd(r.marginal_profit_per_send_usd, 4) },
                { title: '区间总边际利润', render: (_: any, r: any) => usd(r.total_marginal_profit_usd, 2) },
                { title: '不确定性', render: (_: any, r: any) => r.ci_crosses_zero ? <Tag color="orange">区间跨零</Tag> : <Tag color="blue">区间不含零</Tag> },
              ]} />
          </Panel>
        </>,
      },
      {
        key: 'breakeven', label: '投入评估', children: <>
          <Panel title="单封成本盈亏平衡临界点"
            subtitle={`比较方向与不等式随所选参数更新；毛利率 ${pct(g, 0)}，仅在触达规模不同时适用。`}>
            <div className="hs-lab-hero">
              <Kpi title={`${be?.label_a || '全量发送'} 相对 ${be?.label_b || (q < 1 ? '随机触达' : '不发送')} 临界单封成本`}
                value={be?.breakeven_send_cost_usd == null ? 'N/A' : usd(be.breakeven_send_cost_usd, 4)}
                hint={be?.inequality_direction} />
              <Kpi title="临界成本区间下界" value={be?.breakeven_cost_ci_low_usd == null ? 'N/A' : usd(be.breakeven_cost_ci_low_usd, 4)}
                hint="按触达比例差符号正确排序" />
              <Kpi title="临界成本区间上界" value={be?.breakeven_cost_ci_high_usd == null ? 'N/A' : usd(be.breakeven_cost_ci_high_usd, 4)}
                hint="情景估计，非真实成本" />
              <Kpi title="点估计状态" value={be?.point_estimate_state || 'N/A'}
                hint={be?.statistical_evidence_sufficient ? '收入差区间不含零' : '收入差区间跨零，证据不足'} />
            </div>
            <div className="hs-footnote">{be?.reason}</div>
            <div className="hs-footnote">
              全量发送相对不发送（100% 覆盖，毛利率 {pct(g, 0)}）临界单封成本 =
              {beP1P0?.breakeven_send_cost_usd == null ? 'N/A' : usd(beP1P0.breakeven_send_cost_usd, 4)}
              ，区间 {ciText(beP1P0?.breakeven_cost_ci_low_usd, beP1P0?.breakeven_cost_ci_high_usd)}。
            </div>
          </Panel>

          <Panel title="模型建设投入情景分析（相对历史消费排序）"
            subtitle="可覆盖的额外投入为带符号预计总贡献利润差，非负投入上限取其正值部分。"
            style={{ marginTop: 16 }}>
            <Space wrap style={{ marginBottom: 12 }}>
              <span className="hs-kpi-title">模型方案</span>
              <Select value={modelStrategy} onChange={setModelStrategy} style={{ width: 210 }}
                options={MODEL_STRATEGIES.map(m => ({ value: m, label: label(m), title: sim?.strategy_technical_names?.[m] }))} />
              <span className="hs-kpi-title">假设额外固定成本（USD）</span>
              <InputNumber min={0} max={100000} step={100} value={fixedCost} onChange={(v: number | null) => setFixedCost(v ?? 0)} />
              <span className="hs-footnote" style={{ marginTop: 0 }}>假设值，不虚构实际搭建成本</span>
            </Space>
            {q >= 1.0 && <Alert type="info" showIcon message="100% 覆盖时所有策略与全量发送等价，投入评估不适用；请切换至 10/20/30/50% 档位。" />}
            {invLoading && <div className="hs-footnote">正在计算投入评估...</div>}
            {invErr && <Alert type="error" showIcon message={invErr} />}
            {!invLoading && !inv && !invErr && q < 1.0 && <Empty description="选择模型方案与假设固定成本后展示投入评估" />}
            {inv && <>
              <div className="hs-lab-hero-4">
                <Kpi title="可覆盖的额外投入（相对历史消费排序总贡献利润差）" value={usd(inv.f_star_total, 2)}
                  hint={`总额 95% 区间 [${usd(inv.f_star_ci_low, 2)}, ${usd(inv.f_star_ci_high, 2)}]`} />
                <Kpi title="可承担新增固定成本上限" value={usd(inv.affordable_fixed_cost_point, 2)}
                  hint="点估计为负代表收益缺口" />
                <Kpi title="扣除假设固定成本后净差额" value={usd(inv.net_delta_after_investment_usd, 2)}
                  hint={`假设额外固定成本 ${usd(inv.extra_fixed_cost_usd, 2)}`} />
                <Kpi title="证据是否支持进一步投入" value={inv.evidence_supports_investment ? '支持（仍需线上验证）' : '证据不足'}
                  hint={`${EVIDENCE_TAG[inv.evidence_type]?.text || '探索性比较'} · 校正 P 值 ${pText(inv.p_adjusted, 4)}`} />
              </div>
              <Alert type={inv.evidence_supports_investment ? 'success' : 'warning'} showIcon message="投入判断"
                description={<div><div>{inv.verdict}</div><div className="hs-footnote" style={{ marginTop: 6 }}>当前建议：{inv.decision_summary}。{inv.recommended_next_step}</div></div>} />
            </>}
          </Panel>
        </>,
      },
    ]} />}</Loading>
  </>
}
