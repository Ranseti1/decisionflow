# DecisionFlow

**Check the evidence before assigning capacity. Ask for incrementality before choosing customers.**

**Why does following up only on delayed orders still miss 67.55% of negative reviews? With a budget that reaches 20% of customers, is ranking by past spend really better than uplift models?**

DecisionFlow is a local portfolio preview that replays two resource-allocation decisions on public datasets: delivery operations and seller governance on Olist, and incremental evaluation of a three-arm randomized email experiment on Hillstrom. You can inspect the evidence, adjust capacity and budget, compare policies, and export reports.

**Local only · No sign-up · Fully isolated workspaces · Seven sample reports · Historical replay and causal claims clearly separated**　[中文说明](README.md)

![DecisionFlow home](assets/home.png)

## What it helps you answer

| Question | What DecisionFlow provides |
| --- | --- |
| Only 100 follow-up calls per day — who should we contact? | Point-in-time risk rankings separating reviewed and unreviewed orders, compared against a random baseline |
| Are delayed orders the main source of bad reviews? | Cross-tabulated views separating "bad-review rate among delayed orders" from "share of all bad reviews that were delayed" |
| Which sellers should be investigated first? | Leave-One-Seller-Out peer benchmarks, excess negative reviews, and marginal coverage per extra investigation slot |
| Does expanding seller capacity from 20 to 30 pay off? | Historical and future-window coverage comparisons in the strategy lab |
| How much did the emails actually cause? | Three-arm ATE with SRM / SMD checks, Holm correction, and DR / IPW policy evaluation on a held-out sample |

## Case 1: Why following up only on delayed orders misses 67.55% of bad reviews (Olist)

Based on 9 tables and 96,470 delivered orders from the [Olist Brazilian E-Commerce dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), in BRL.

| Measure | Value | Meaning |
| --- | ---: | --- |
| Bad-review rate among delayed orders with a review | **62.40%** | Delayed orders are genuinely high risk |
| Share of all bad reviews coming from non-delayed orders | **67.55%** | A delay-only rule misses most bad reviews |

**Why both are true:** the denominators differ. Delayed orders are fewer but riskier; non-delayed orders are numerous and still contribute most bad reviews in absolute terms. That is why ranked allocation and a single-rule filter are not the same thing.

With a daily capacity of 100 follow-ups, historical replay gives a **14.13%** bad-review hit rate for the model-priority policy versus about **9.76%** for random selection among observable selected orders. For seller investigations, raising capacity from 20 to 30 raises historical coverage from **61.88%** to **75.34%**, with **88.97%** coverage in the first future validation window.

> These figures measure identification ability on historical data, not how many bad reviews outreach or investigation actually prevented. See the [business diagnostics](assets/report_samples/olist_business_diagnostics.pdf), [seller governance](assets/report_samples/olist_seller_governance.pdf) and [strategy comparison](assets/report_samples/olist_strategy_comparison.pdf) reports.

## Case 2: Is uplift ranking better than past-spend ranking at a 20% budget (Hillstrom)

Based on 64,000 records from the [Hillstrom email experiment](https://github.com/maks-sh/scikit-uplift-data/releases/tag/hillstrom-v1), in USD.

| Arm | Purchase rate | Absolute change | Relative change |
| --- | ---: | ---: | --- |
| No e-mail | 0.573% | baseline | baseline |
| Men's e-mail | 1.253% | **+0.681pp** | +118.8% (significant after Holm correction) |
| Women's e-mail | 0.884% | **+0.311pp** | +54.3% (significant after Holm correction) |

At a 20% budget (2,560 contacts), targeting policies are compared on 12,800 held-out records. Values are incremental revenue per person vs. no e-mail, with 95% confidence intervals:

| Targeting policy | Incremental revenue | 95% CI | vs. past-spend ranking |
| --- | ---: | --- | --- |
| Past spend (B1) | **+0.497** | [0.158, 0.836] | baseline |
| Natural purchase probability (B2) | +0.260 | [-0.149, 0.670] | -0.236 (p=0.268) |
| Men's-arm purchase probability (B3) | +0.311 | [-0.153, 0.776] | -0.186 (p=0.388) |
| Partially regularized uplift (B4-A) | +0.281 | [-0.147, 0.710] | -0.215 (p=0.320) |
| Two-Part uplift (B4-B) | +0.311 | [-0.058, 0.680] | -0.186 (p=0.231) |
| Per-arm linear T-Learner (B4-C) | -0.037 | [-0.116, 0.042] | **-0.534 (p=0.003)** |

**Reading the table:** in this holdout, only past-spend ranking is significantly above no e-mail; the uplift policies are not distinguishable from it, and the per-arm T-Learner is significantly worse. The holdout contains only 115 purchases. These results do not establish that uplift models beat past-spend ranking in general, nor that past-spend ranking is always optimal.

> The holdout comes from the same experiment, not a second independent trial. Send cost (0.05 USD) and gross margin (40%) are scenario assumptions. Custom customer scoring does not inherit causal returns from the experiment. See the [experiment](assets/report_samples/hillstrom_experiment.pdf) and [budget strategy](assets/report_samples/hillstrom_budget_strategy.pdf) reports.

## Seven sample reports (no setup required)

[Olist executive summary](assets/report_samples/olist_executive_summary.pdf) · [Business diagnostics](assets/report_samples/olist_business_diagnostics.pdf) · [Seller governance](assets/report_samples/olist_seller_governance.pdf) · [Strategy comparison](assets/report_samples/olist_strategy_comparison.pdf) · [Hillstrom executive summary](assets/report_samples/hillstrom_executive_summary.pdf) · [Experiment report](assets/report_samples/hillstrom_experiment.pdf) · [Budget strategy](assets/report_samples/hillstrom_budget_strategy.pdf)

## Run locally

Use **Python 3.12** (pinned dependency versions are not compatible with Python 3.13) and **Node.js 20 or 22**. Place nine original [Olist CSVs](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) under `data/raw/` and the original [Hillstrom release archive](https://github.com/maks-sh/scikit-uplift-data/releases/tag/hillstrom-v1) under `hillstrom/data/`. Keep the gzip archive compressed. From the repository root:

```sh
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe bootstrap.py
.venv/Scripts/python.exe hillstrom/bootstrap.py
cd frontend && npm ci && cd ..
.venv/Scripts/python.exe run_local.py
```

Open [the local dashboard](http://127.0.0.1:5174/). Use Ctrl+C to stop. Both APIs are required for full functionality. Chinese PDF export is configured for Windows fonts. Verify with `python -m pytest tests hillstrom/tests -q` and `cd frontend && npm run build`. See [release notes](docs/release.md), [terminology dictionary](docs/terminology_dictionary.md) and [seller benchmark rules](docs/seller_benchmark_rules.md).

## Boundaries and license

This is a personal portfolio and local historical replay prototype, without production authentication or access control. Replay precision and coverage are not causal effects; custom customer scoring is model estimation only; cost and margin parameters are scenario assumptions. The two workspaces keep their data, models, currencies (BRL / USD) and filters strictly separate. The UI and sample reports are in Chinese.

Source code: [MIT License](LICENSE) (Copyright (c) 2026 Ranseti1). Olist and Hillstrom datasets, the bundled frozen model and summary tables, and sample reports remain subject to their respective source terms. Raw data and runtime databases are not distributed.
