# DecisionFlow · 电商经营与营销决策平台

**分配名额之前，先看依据；选择客户之前，先问增量。**

**只跟进延迟订单，为什么仍会漏掉 67.55% 的差评？营销预算只够覆盖 20% 的客户，按消费金额选人真的比增量模型更好吗？**

DecisionFlow 用两组公开数据回放这两项资源分配决策：一边是巴西电商的履约与商家治理，一边是三组随机邮件实验的增量评估。你可以查看数据依据、调整名额与预算、比较不同策略，并导出报告。

**本地运行 · 无需注册 · 两组工作空间完全隔离 · 七份示例报告 · 历史回放与因果结论明确区分**　[English](README.en.md)

[快速开始](#快速开始) · [真实案例：Olist](#真实案例一只跟进延迟订单为什么仍会漏掉-6755-的差评) · [真实案例：Hillstrom](#真实案例二预算只覆盖-20增量模型比按历史消费选人更好吗) · [界面导览](#界面导览) · [七份示例报告](#不用准备数据先看这七份报告) · [数据来源与许可](#数据来源与许可)

![DecisionFlow 双工作空间首页](assets/home.png)

*统一首页：左侧进入 Olist 电商经营工作空间（BRL），右侧进入 Hillstrom 营销增长工作空间（USD）。两个数据集没有客户关联。*

## 它能帮你回答什么问题？

| 你遇到的问题 | DecisionFlow 怎么帮你 |
| --- | --- |
| 客服每天只能回访 100 笔订单，应该联系谁？ | 按「只看到当时数据」的时间快照生成风险排序，分开处理已评价和未评价订单，并对比随机回访基准 |
| 延迟订单是不是差评的主要来源？ | 把延迟与差评拆成交叉口径，区分「延迟订单里有多少差评」和「差评里有多少来自延迟订单」 |
| 差评多的商家该先查哪几家？ | 用剔除本店的同行基准（LOSO）估算「本该有多少差评」，按超额差评量排序，并给出调查名额的边际覆盖率 |
| 商家调查名额从 20 扩到 30 值不值？ | 在策略实验室比较不同容量下的历史覆盖率与未来验证窗口覆盖率，再结合调查成本判断 |
| 邮件到底带来了多少增量，而不是「本来就会买」？ | 用三组随机实验的对照组估计访问率、转化率与人均消费的增量，并检查分组比例与实验前平衡性 |
| 预算固定时，按消费金额、购买概率还是增量排序？ | 在 12,800 条保留样本上比较六种策略的增量收入、置信区间与方案重合度，明确哪些差异尚未被证实 |
| 如何把结论交给同事？ | 报告中心按工作空间生成 PDF / Excel / CSV / JSON 快照；首页也直接提供七份基于公开数据的样例报告 |

## 真实案例一：只跟进延迟订单，为什么仍会漏掉 67.55% 的差评？

数据来自 [Olist 巴西电商公开数据集](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) 的 9 张表、96,470 笔有效送达订单，金额单位为 BRL。

把「延迟」和「差评」放在同一张表里看，会出现两个方向相反的数字：

| 观察口径 | 数值 | 含义 |
| --- | ---: | --- |
| 延迟订单中，有评分订单的差评率 | **62.40%** | 延迟确实高度危险，值得优先跟进 |
| 全部差评中，来自未延迟订单的比例 | **67.55%** | 只盯延迟订单，会漏掉大部分差评 |

**为什么两者不矛盾？** 分母不同。延迟订单数量相对少，风险密度高；未延迟订单基数大，即使差评率很低，贡献的差评总量仍占多数。因此「按风险排序分配名额」和「只按单一规则筛选」不是一回事。

在「订单风险」与「策略实验室」中，把每日回访容量设为 100，历史回放得到：

| 回访策略（每日 100 笔） | 可观测入选订单中的差评命中率 | 说明 |
| --- | ---: | --- |
| 模型优先 | **14.13%** | 按严格时间快照生成风险分 |
| 随机回访 | 约 **9.76%** | 同一候选池的随机基准 |

同样的方法用于商家调查：按历史超额差评量排序，把调查容量从 20 家增加到 30 家，历史覆盖率从 **61.88%** 上升到 **75.34%**，首个未来验证窗口的覆盖率仍为 **88.97%**。是否扩容应结合多个窗口与实际调查成本判断。

> **口径提醒**：命中率和覆盖率衡量的是「从历史数据里识别问题的能力」，尚未证明回访或调查本身能减少多少差评；覆盖率在同一批历史数据上排序并计算，对该目标天然占优。[经营诊断报告](assets/report_samples/olist_business_diagnostics.pdf) · [商家治理报告](assets/report_samples/olist_seller_governance.pdf) · [策略比较报告](assets/report_samples/olist_strategy_comparison.pdf)

## 真实案例二：预算只覆盖 20%，增量模型比按历史消费选人更好吗？

数据来自 [Hillstrom 邮件营销实验](https://github.com/maks-sh/scikit-uplift-data/releases/tag/hillstrom-v1) 的 64,000 条记录，随机分为不发送、男士商品邮件、女士商品邮件三组，金额单位为 USD。

第一步，先看实验本身是否带来了增量（9 项 Holm 校正后的结果）：

| 对比 | 购买转化率 | 绝对变化 | 相对变化 |
| --- | ---: | ---: | --- |
| 不发送 | 0.573% | 基准 | 基准 |
| 男士商品邮件 | 1.253% | **+0.681pp** | +118.8%（显著） |
| 女士商品邮件 | 0.884% | **+0.311pp** | +54.3%（显著） |

第二步，在预算占比 20%（触达 2,560 人）下，比较「选谁」的不同策略。数值为 12,800 条保留样本上相对不发送的人均增量收入，方括号为 95% 置信区间：

| 选人策略 | 相对不发送的增量收入 | 95% 置信区间 | 相对历史消费排序 |
| --- | ---: | --- | --- |
| 按历史消费金额排序（B1） | **+0.497** | [0.158, 0.836] | 基准 |
| 按自然购买概率排序（B2） | +0.260 | [-0.149, 0.670] | -0.236（p=0.268） |
| 按男士邮件后购买概率排序（B3） | +0.311 | [-0.153, 0.776] | -0.186（p=0.388） |
| 部分正则化模型增量排序（B4-A） | +0.281 | [-0.147, 0.710] | -0.215（p=0.320） |
| Two-Part 模型增量排序（B4-B） | +0.311 | [-0.058, 0.680] | -0.186（p=0.231） |
| 分臂线性 T-Learner 增量排序（B4-C） | -0.037 | [-0.116, 0.042] | **-0.534（p=0.003）** |

**怎么看这张表？** 在这份保留样本里，只有按历史消费金额排序相对不发送显著为正；几个增量排序策略与它相比置信区间都跨零，分臂 T-Learner 还显著更差。也就是说，**这份数据尚未证实增量模型稳定优于传统历史消费排序**，但这也不等于历史消费排序在任何场景下都最优。保留样本只有 115 次购买，统计功效有限。

> **口径提醒**：12,800 条保留样本来自同一实验，不是另一次独立随机试验；单封触达成本 0.05 USD 与毛利率 40% 均为情景假设，不是企业真实成本；导入自有客户名单后只允许冻结模型评分与情景模拟，不继承实验的因果收益。[营销实验报告](assets/report_samples/hillstrom_experiment.pdf) · [预算策略报告](assets/report_samples/hillstrom_budget_strategy.pdf)

## 界面导览

首页进入任一工作空间，左侧导航按「先看事实 → 再定策略 → 最后出报告」组织：

| Olist 电商经营工作空间 | Hillstrom 营销增长工作空间 | 做什么 |
| --- | --- | --- |
| 01 工作台 / 02 经营诊断 | 01 营销工作台 / 02 客户分析 | 看总体指标、趋势、差评与实验分组质量 |
| 03 订单风险 | 03 营销实验 / 04 客户增量预测 | 按时间快照看风险分流、评估三组实验增量与单客评分 |
| 04 商家治理 / 05 策略实验室 | 05 营销策略实验室 | 调名额、容量与预算，比较方案与保存情景 |
| 06 报告中心 / 07 数据管理 | 06 营销数据管理 / 07 营销报告中心 | 生成导出报告、切换数据集版本与导入自有数据 |

## 不用准备数据，先看这七份报告

如果只想看成果，直接打开以下基于公开数据聚合生成的静态 PDF（无需安装环境）：

| 报告 | 回答的问题 |
| --- | --- |
| [经营管理层摘要](assets/report_samples/olist_executive_summary.pdf) | Olist 工作空间一页速览 |
| [经营诊断报告](assets/report_samples/olist_business_diagnostics.pdf) | 延迟、差评、履约承诺与数据质量 |
| [商家治理报告](assets/report_samples/olist_seller_governance.pdf) | LOSO 同行基准与调查优先级 |
| [策略比较报告](assets/report_samples/olist_strategy_comparison.pdf) | 回访容量与调查名额的容量对比 |
| [营销管理层摘要](assets/report_samples/hillstrom_executive_summary.pdf) | Hillstrom 工作空间一页速览 |
| [营销实验报告](assets/report_samples/hillstrom_experiment.pdf) | 三组随机实验的平衡性、显著性与增量 |
| [营销预算策略报告](assets/report_samples/hillstrom_budget_strategy.pdf) | 不同预算档位下的选人策略比较 |

## 快速开始

请使用 **Python 3.12**（`requirements.txt` 固定的依赖版本不兼容 Python 3.13）与 **Node.js 20 或 22**。以下命令适用于 Windows PowerShell，从仓库根目录运行。

### 1. 准备原始数据

- 从 [Olist Brazilian E-Commerce](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) 下载数据，将九张原始 CSV 直接解压到 `data/raw/`。保留原文件名和编码；[模板](templates/olist/)仅列出字段，不含数据。
- 从 [scikit-uplift-data 的 hillstrom-v1](https://github.com/maks-sh/scikit-uplift-data/releases/tag/hillstrom-v1) 下载发行附件 `hillstorm_no_indices.csv.gz`，保持压缩状态放到 `hillstrom/data/`，该目录只放一份 `.csv.gz` 文件。请使用原始发行附件，重新压缩会改变校验值。原始数据与运行数据库不随仓库发布。

### 2. 首次初始化

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe bootstrap.py
.venv\Scripts\python.exe hillstrom/bootstrap.py
cd frontend
npm ci
cd ..
```

根目录脚本重建 Olist 数据层和三个版本的模型，可能需要数分钟。Hillstrom 脚本校验原始数据和冻结模型，重建分层划分、预测与策略动作，并导入随包提供的汇总研究表，无需额外克隆研究仓库。已有数据库时脚本会停止，重新初始化前请先备份。

### 3. 启动平台

```powershell
.venv\Scripts\python.exe run_local.py
```

按 Ctrl+C 关闭本次启动的服务；后续启动无需重建数据库。打开 [统一首页](http://127.0.0.1:5174/) · [Olist API](http://127.0.0.1:8000/docs) · [Hillstrom API](http://127.0.0.1:8100/docs)。中文 PDF 导出建议使用装有黑体或微软雅黑的 Windows 环境；前端使用 Vite 开发代理，静态托管页面本身无法运行两个后端。

初始化后，可运行 `python -m pytest tests hillstrom/tests -q` 与 `cd frontend && npm run build` 复核构建与测试。详见[验证记录与已知边界](docs/release.md)、[业务术语分层词典](docs/terminology_dictionary.md)与[商家基准规则](docs/seller_benchmark_rules.md)。

## 工作原理

- **Olist 侧**：清洗 9 张原始表并落库 DuckDB；所有排序与验证采用严格时间快照（左闭右开，排除未来签收与评价）。商家基准用 LOSO 逐品类逐州扣除自身、Beta-Binomial 平滑与 Wilson 区间；回访模型输出风险分，策略实验室按容量计算命中率与覆盖率。
- **Hillstrom 侧**：冻结模型预测三臂结果，保留 12,800 条测试样本不参与训练与调参；用 DR / IPW 与加权估计比较策略增量，检查 SRM、SMD 与 Holm 多重比较校正。两个工作空间共享前端与导航，数据库、模型、筛选条件与情景记录彼此隔离。

<details>
<summary>工程结构与测试</summary>

| 目录 | 职责 |
| --- | --- |
| `frontend/src/` | React、TypeScript、Ant Design、ECharts，共用导航与两套业务页面 |
| `analytics/`、`models/` | 履约数据清洗、特征、回访模型与策略评估 |
| `backend/app/` | 平台注册、Olist API、数据版本、报告快照 |
| `hillstrom/` | 独立 FastAPI、DuckDB、冻结模型与实验统计 |
| `assets/report_samples/` | 七份公开数据聚合报告 |

两套测试共 85 项（`tests/` 30 项、`hillstrom/tests/` 55 项）。完整运行需要先完成上面的数据准备与初始化；仅验证代码与构建时，可直接运行 `python -m pytest --collect-only -q tests hillstrom/tests` 与 `npm run build`。

</details>

## 使用边界与数据口径

- **本地原型**：个人作品集与本地历史回放原型，尚未提供生产环境的身份验证及权限管理；使用可信来源的文件，勿上传真实客户明细。
- **历史回放不等于因果**：Olist 的命中率、覆盖率与规则建议不构成因果效应估计；配送承诺情景仅做历史订单重分类。
- **实验结论不外推**：Hillstrom 的 ATE 与策略评价仅限原始随机实验内的保留样本；自有客户评分仅为冻结模型估计，不继承实验的因果收益。
- **情景参数**：成本与毛利率是明确标注的情景假设，不是企业真实经营成本。
- **两个工作空间隔离**：数据、模型、币种（BRL / USD）与筛选完全独立，不虚构客户关联；`mens` / `womens` 是历史商品购买记录，不代表客户性别。
- **运行环境**：中文 PDF 导出依赖 Windows 字体；静态托管页面无法替代本地双后端。

## 数据来源与许可

- **原创代码**：[MIT License](LICENSE)（Copyright (c) 2026 Ranseti1）。
- **Olist 数据**：[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)，按 Kaggle 数据集页面的相应条款使用，不随仓库发布。
- **Hillstrom 数据**：[scikit-uplift-data hillstrom-v1](https://github.com/maks-sh/scikit-uplift-data/releases/tag/hillstrom-v1) 原始发行附件；随包提供的 `hillstrom/models/hillstrom_frozen_v1.joblib` 冻结模型与 16 张研究汇总表用于复现历史结果，须遵守相应来源条款。
- **示例报告与汇总分析**：基于公开数据的静态演示快照，按各自来源条款使用；不含客户名单、原始 CSV 或逐客户预测文件。
