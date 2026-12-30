# DecisionFlow · 商家同行基准与调查优先级规则

复用 `analytics/seller_governance.py`（源自原实证研究 `p1_analysis.py` 的 LOSO / Beta-Binomial / Wilson 实现），并在 `analytics/seller_governance_service.py` 中提供数据集版本、截止时间、候选筛选与策略比较封装。

## 1. LOSO 逐格扣除基准

对商家 `i` 的每个 `(category, seller_state)` 组合：

```text
p_{-i,c,s} = (B_{c,s} - B_{i,c,s}) / (N_{c,s} - N_{i,c,s})
E_i = Σ_{c,s} N_{i,c,s} × p_{-i,c,s}
Excess_i = B_i - E_i
```

其中 `B` 为差评数，`N` 为有评价订单数。扣除自身，避免商家自己的评价抬高同行基准。剩余样本不足 `min_n` 时依次回退：

1. 同品类 LOSO（保留卖家州维度放宽）；
2. 全局 LOSO；
3. 全局兜底（仅当全局剩余样本亦不足）。

`benchmark_level` 与 `fallback_cells` 完整记录回退层级与格数，商家诊断页可逐格复核 `expected_bad`。主营品类仅用于展示，不参与基准计算。

## 2. 平滑、置信区间与覆盖率

- Beta-Binomial 平滑先验 `a0=1.0, b0=7.0`：`rate_smooth = (bad + 1) / (n + 8)`，`excess_smooth = n × (rate_smooth - benchmark)`。
- Wilson 95% 置信区间：`wilson(k, n, z=1.96)`，返回差评率区间 `[ci_lo, ci_hi]`。
- 覆盖率按未四舍五入 `_excess` 正向部分计算：`coverage(k) = Σ_{i≤k} max(Excess_i, 0) / Σ_i max(Excess_i, 0)`。
- 全过程保留完整浮点精度，仅展示与报告输出时四舍五入。

## 3. 基准范围与候选范围的严格区分

```text
benchmark universe = 当前活动数据集版本、截止时点内、满足 min_n 的全部合格商家
candidate list     = benchmark universe 应用品类 / 卖家州 / 商家 ID 查询后的子集
```

筛选单个商家或单一品类时，该商家的同行基准**不会**因参照池缩小而失效。页面同时展示 `benchmark_scope` 与 `candidate_scope` 说明。

## 4. 五种排序策略

| 策略 | 排序键 | 说明 |
|---|---|---|
| `excess` | `_excess` | 正向超额差评量，历史问题集中度优先 |
| `excess_smooth` | `excess_smooth` | 平滑超额，降低小样本波动 |
| `rate` | `rate` | 实际差评率，忽略订单规模 |
| `bad` | `bad` | 实际差评数量，忽略同行基准 |
| `random` | 固定种子洗牌 | 基础对照，默认 100 个种子输出均值与 P5–P95 |

## 5. 调查名额与边际收益

- `capacity` 为当前可用调查名额，名单表按 `selected` 标记入选并导出。
- `minimal_sellers_for_coverage(g, target)` 反推达到目标历史覆盖率所需最少商家数。
- 边际收益计算 `coverage(capacity+10) - coverage(capacity)` 与对应正向超额差评增量。
- 典型场景固定比较容量 5 / 10 / 20 / 50。

## 6. 口径边界

历史覆盖率在同一批历史数据上排序并计算，对该目标天然占优，只能说明问题集中程度，不能代表治理后的实际改善，也不能解释为实际可消除差评数量。
