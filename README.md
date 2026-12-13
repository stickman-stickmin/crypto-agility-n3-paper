# Fail-Closed or Silent? Rethinking Crypto-Agility in Hybrid WireGuard–Rosenpass VPNs

> 研究论文草稿及其可复现证据包：WireGuard–Rosenpass 混合后量子 VPN 中的 PSK 刷新、降级语义与可观测性。

本仓库包含论文 *Fail-Closed or Silent? Rethinking Crypto-Agility in Hybrid WireGuard–Rosenpass VPNs* 的 LaTeX 源稿、编译后的 PDF、仿真脚本与数据、ProVerif 符号模型、Lean 形式化开发，以及主张—证据映射表。仓库中的数值结果由脚本从已提交的工件生成，不手工转录。

> **状态：DRAFT。**&#8203; `paper/main.tex` 中的作者信息仍是占位符；正式投稿或公开发布前需补齐作者、单位、投稿状态与引用信息。

## 研究问题

论文关注的问题不是“混合后量子密钥交换是否安全”，而是密钥生命周期实现在运行时实际做了什么，以及运维者能否从外部判断它是否按预期工作：

- Rosenpass 向 WireGuard 写入 PSK 的刷新语义是什么？
- 刷新失败时系统是沿用旧 PSK、擦除密钥，还是静默降级？
- “无告警窗口”到底由哪个计时器决定？
- 次级控制进程停止后，密钥新鲜度是否仍有上界？
- 这些行为能否被 ProVerif、离散事件仿真和 Lean 工件交叉支撑？

## 证据边界

本仓库明确**不包含真机测量**：

- 120 s / 130 s / 180 s 等常量来自 Rosenpass 源码，不是实网隧道测量。
- ProVerif 模型是事件序抽象，不表示真实时间。
- 仿真是参数化离散事件模型，不是部署流量追踪。
- Lean 只检查组合器归约中的组合算术核心，不验证密码学 hop loss 本身。
- Rosenpass 源码树不随本仓库提交；正文中的 `file:line` 指向固定版本 `v0.2.3`。

因此，本仓库应被理解为“源码级分析 + 符号模型 + 参数化仿真 + 小型形式化工件”的研究 artifact，而不是部署测量数据集。

## 目录结构

```text
.
├── paper/
│   ├── main.tex                 # IEEEtran 论文源稿
│   ├── main.pdf                 # 已编译 PDF（15 页）
│   ├── refs.bib                 # 参考文献
│   ├── figures/
│   │   ├── make_figures.py      # 由 CSV 生成矢量图
│   │   └── *.pdf                # 论文使用的矢量图
│   └── tables/
│       ├── make_tables.py       # 由 CSV/JSON 生成 LaTeX 表格
│       └── *.tex                # 自动生成的表格 float
├── data/
│   ├── sim_refresh.py           # 场景 A：PSK 刷新与静默窗口
│   ├── sim_downgrade.py         # 场景 B：降级路径
│   ├── sim_sensitivity.py       # 退避参数敏感性分析
│   └── *.csv                    # 固定种子生成的仿真输出
├── proverif/
│   ├── gen_model.py             # 生成基模型与 4 个变异体
│   ├── run_proverif.py          # 运行模型并写出结果矩阵
│   ├── rosenpass_refresh.pv     # 基模型
│   ├── mutants/                 # 单片段变异体
│   └── out/                     # ProVerif 原始输出与结果汇总
├── lean/
│   ├── Combiner.lean            # 组合器归约的组合核心
│   ├── build.txt                # 干净构建输出
│   ├── lakefile.toml
│   └── README.md                # Lean 工件说明
├── claim_evidence.csv           # C1/C2/C3/M1 与证据、风险、状态映射
├── paper.spec.yaml              # 草案规格与写作/证据计划
├── REPRO.md                     # 完整复现说明与已验证工具链版本
└── reviewer_report.md           # 审稿/修改意见记录
```

## 主张与证据

| ID | 主题 | 主要证据 |
| --- | --- | --- |
| C1 | 组合器的密码学归约与组合核心 | `paper/main.tex` §IV；`lean/Combiner.lean`；`lean/build.txt` |
| C2 | PSK 刷新三态语义与无告警窗口 | Rosenpass v0.2.3 源码分析；`proverif/`；`data/refresh_sim.csv` |
| C3 | 混合部署中的降级路径 | Rosenpass v0.2.3 源码分析；`data/downgrade_sim.csv`；ProVerif Q3 |
| M1 | 密码敏捷性动机 | 文献证据；见 `claim_evidence.csv` |

当前状态与缺口以 `claim_evidence.csv` 为准；正式使用前应重新核对其中标记为 `PARTIAL` 的条目。

## 环境与依赖

作者在 `REPRO.md` 中记录的已验证版本如下：

| 组件 | 版本 | 用途 |
| --- | --- | --- |
| MiKTeX | 25.12 (`pdflatex` 4.23, `bibtex` 4.2) | 编译 PDF |
| Python | 3.14.7；matplotlib 3.11.2；PyYAML | 仿真、表格和图形 |
| ProVerif | 2.05 | 符号模型与变异测试 |
| Lean | 4.36.0 | 组合器开发 |

仿真脚本本身只依赖 Python 标准库；表格和图形生成需要 matplotlib。

## 复现步骤

以下命令默认从仓库根目录开始。Windows 环境下的已验证 PATH 设置和机器特定说明见 `REPRO.md`。

### 1. 重新生成仿真数据

```bash
cd data
python sim_refresh.py       # -> refresh_sim.csv
python sim_downgrade.py     # -> downgrade_sim.csv
python sim_sensitivity.py   # -> sensitivity_sim.csv
cd ..
```

固定随机种子为 `20261213`。场景 A 为 1000 runs × 5 个丢包等级；场景 B 为 400 runs × 8 个配置。

### 2. 重新生成表格和图形

```bash
cd paper
python tables/make_tables.py
python figures/make_figures.py
cd ..
```

`make_tables.py` 读取 `data/*.csv` 和 `proverif/out/results.json`，生成 LaTeX 表格 float；`make_figures.py` 读取同样的 CSV，生成论文使用的 PDF 图。

### 3. 编译论文

```bash
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
cd ..
```

`latexmk` 在本作者环境中因缺少 Perl 不可用；上述四步是已验证路径。

### 4. 运行 ProVerif 模型

```bash
cd proverif
python gen_model.py --outdir .
python run_proverif.py
cd ..
```

`run_proverif.py` 会写出：

- `proverif/out/*.txt`：原始 ProVerif 输出；
- `proverif/out/results.json`：机器可读结果；
- `proverif/out/results.md`：人类可读结果矩阵。

ProVerif 二进制未随仓库提交。脚本当前在 `run_proverif.py` 的 `_CANDIDATES` 中查找 Windows 版 `proverif.exe`；如使用其他路径，需相应修改该列表。

### 5. 检查 Lean 开发

```bash
cd lean
lean Combiner.lean
cd ..
```

干净构建应只输出四条 `#print axioms` 行，无 `sorryAx`。记录见 `lean/build.txt`。

## 源代码版本钉定

论文中针对 Rosenpass 的所有 `file:line` 引用均指向：

```text
repository: https://github.com/rosenpass/rosenpass
tag:        v0.2.3
commit:     512fe426be9281366d92a910d391fe8ddd72bd10
date:       2026-08-03
```

该源码树不在本仓库中，以免膨胀论文 artifact。若需复核 `file:line`，请单独检出上述固定提交。

## 使用注意事项

- 不要将仿真输出解释为真实 WireGuard 隧道的部署测量。
- 不要把 ProVerif 结果解释为实时时序证明；秒数来自源码常量和仿真。
- 不要把 Lean 结果解释为完整密码学归约的机器验证；它只验证组合算术核心。
- 修改图中的域分隔标签、PSK 注入位置或重传常量会改变协议语义与兼容性，不只是排版或文字调整。
- 正式发布前请补齐作者信息、许可协议和引用格式。

## 引用

论文尚未定稿，作者信息和投稿状态待确认。正式引用信息将在作者块与发表状态确定后补充。

## 许可

当前未指定许可证。公开发布或引用前请由作者明确选择许可条款。
