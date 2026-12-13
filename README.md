# Fail-Closed but Unobserved

**Key-Refresh Agility and Lifecycle Observability in Hybrid WireGuard–Rosenpass VPNs**

> 研究论文草稿及其可复现证据包：WireGuard–Rosenpass 混合后量子 VPN 中 PSK 刷新、降级语义与可观测性的源码级分析。
> 当前版本 **v3**（依据第二轮同行评审 `crypto-agility-review-v2.md` 修订，逐条回应见
> `REVISION-RESPONSE-v3.md`）。

本仓库包含论文的 LaTeX 源稿与编译产物、仿真脚本与数据、ProVerif 2.05 模型（基模型 + 5 个变异体）、
Lean 4 开发、主张—证据映射、证据清单（manifest）及其校验工具。**论文里的比例与小时数由脚本从
已提交的 CSV/JSON 生成**（`paper/generated/numbers.tex`），正文不含手写数字。

> **状态：DRAFT。** `paper/main.tex` 的作者块仍是 IEEE 占位符，投稿前必须补齐真实姓名、单位、
> 通讯作者声明与基金信息。本仓库不代填这些内容。

---

## 一、论文回答的问题

不是"混合后量子密钥交换是否安全"（已有充分文献），而是：**密钥生命周期的实现，在运行时对数据面
到底做了什么；运维者能否从外部判断它何时停止工作。**

- Rosenpass 把 OSK 写入 WireGuard PSK 的刷新语义是什么？
- 刷新失败时是沿用旧 PSK、擦除、还是静默降级？（答案：擦除，fail-closed，但只作用于 PSK）
- "无告警窗口"由哪个计时器决定？（答案：Rosenpass 的 $\Trej-\Treq$，不是 WireGuard 的 180 s）
- 控制进程停止后，密钥新鲜度还有上界吗？（答案：数据面密钥有，**组合年龄 κ 没有**）
- 这些判断能否被符号模型、仿真与 Lean 工件交叉支撑？（答案：能，但各自边界写在正文里）

三条纠正性结论：擦除不在擦除时刻断流（断流在 0–180 s 后，机制是下一次握手失败）；进程停止时
无界增长的是组合年龄而非数据面密钥；最大的静默曝光是从未协商的对端与已停止的控制面。

## 二、证据边界（先读这一节）

本仓库**不含真机测量**，且没有任何一处把模型输出写成实测：

| 证据 | 它是什么 | 它不是什么 |
| --- | --- | --- |
| 源码分析 | 对 Rosenpass v0.2.3（`512fe42`）逐行阅读，18 条行为→行号映射 | 不是运行观测；PSK 写入不影响 keypair 的假设来自内核 `netlink.c` 与协议文档 |
| ProVerif 2.05 | 事件序抽象上的**查询敏感性检查**：5 个查询 × 5 个单规则变异体 | 不是对 Rust 代码的 refinement 证明；无实时时序 |
| 离散事件仿真 | 显式参数化抽象模型的输出（种子 `20261213`，可字节级复现） | 不是部署流量；数据面无丢包，故中断时长是**下界** |
| Lean 4 | 装配两项损失界的**算术** | 不是 IND-CCA 归约；(Ext) 假设未被证明 |

E1/E2 两个真机实验**尚未运行**，运行说明见 `TESTING.md`。

## 三、目录结构

```text
.
├── paper/
│   ├── main.tex                  # IEEEtran 源稿（v3）
│   ├── main.pdf                  # 编译产物，22 页
│   ├── refs.bib
│   ├── generated/numbers.tex     # 正文/图注数字的宏（由 make_numbers.py 生成）
│   ├── figures/
│   │   ├── make_figures.py       # 由 CSV/JSON 生成矢量图（11 个配置全覆盖）
│   │   └── *.pdf
│   └── tables/
│       ├── make_tables.py        # -> tab_sim.tex, tab_proverif.tex
│       ├── make_numbers.py       # -> generated/numbers.tex, tab_sens.tex
│       ├── tab_sim.tex           # 表 VI：场景 B（24 h 预算）
│       ├── tab_sens.tex          # 表 V：丢包扫描（含 40%/50% 敏感性行）
│       └── tab_proverif.tex      # 表 VII：5×5 查询矩阵 + 工件状态
├── data/
│   ├── sim_v2.py                 # 论文所报模型（联合状态机）
│   ├── sim_v2_sensitivity.py     # 扩展丢包网格 p=40%/50%
│   ├── refresh_v2.csv            # 场景 A 逐周期行（279k 行）
│   ├── downgrade_v2.csv          # 场景 B 逐运行行（4,400 行）
│   ├── sim_v2_summary.json       # 表格与图的数据源
│   ├── sensitivity_v2/           # 扩展网格输出
│   └── sim_refresh.py / sim_downgrade.py / sim_sensitivity.py   # v1 家族，仅历史对照
├── proverif/
│   ├── gen_model.py              # 由单一模型源生成基模型 + 5 个变异体
│   ├── run_proverif.py           # 运行并写出 results.json / results.md
│   ├── rosenpass_refresh.pv      # 基模型（含 keypair 对象）
│   ├── mutants/                  # mut_leak / mut_static / mut_kp_keep / mut_fallback / mut_kp_ghost
│   └── out/                      # 6 份 ProVerif 原始输出 + 结果矩阵
├── lean/                         # Combiner.lean（两项界的算术），build.txt
├── experiments/
│   └── e1_psk_swap.sh            # E1：单机两 netns，测 PSK 写入后的断流时刻（未运行）
├── tools/
│   ├── build_manifest.py         # 重建 manifest.json（LF 归一化哈希）
│   └── verify_manifest.py        # 校验：逐条报告，跨平台一致
├── TESTING.md                    # 交给 Linux 云主机的实验说明（E1/E2/manifest/复现）
├── REPRO.md                      # 完整复现说明、页数记录、manifest 设计
├── REVISION-RESPONSE-v3.md       # 逐章修订说明 + 38 条逐条回应表
├── claim_evidence.csv            # 主张—证据—风险映射
├── paper.spec.yaml               # 草案规格与页预算
├── manifest.json                 # 55 条：sha256(LF 归一化内容) + 字节数
└── reviewer_report.md            # 历史自审记录（已标注过期）
```

## 四、快速开始

```bash
# 1) 仿真（约 11 s + 3 s）
python data/sim_v2.py --out-dir data
python data/sim_v2_sensitivity.py

# 2) 符号模型（需要 ProVerif 2.05；未随仓库分发）
python proverif/gen_model.py
python proverif/run_proverif.py          # 期望：5 个模型全部 OK，exit 0

# 3) 表格、数字宏、图（图需要 matplotlib）
python paper/tables/make_tables.py
python paper/tables/make_numbers.py
python paper/figures/make_figures.py

# 4) 编译（22 页）
cd paper && pdflatex -interaction=nonstopmode main.tex && bibtex main \
  && pdflatex -interaction=nonstopmode main.tex \
  && pdflatex -interaction=nonstopmode main.tex && cd ..

# 5) 校验证据清单（任何改动之后都要重跑第 5 步）
python tools/build_manifest.py
python tools/verify_manifest.py          # 期望：0 failed
```

`run_proverif.py` 在 `_CANDIDATES` 中查找 `proverif.exe`（作者环境为
`../tools/proverif/proverif2.05/proverif.exe`）；其它路径请自行修改该列表或设置环境变量。

## 五、主张与证据

| ID | 主张 | 主要证据 | 状态 |
| --- | --- | --- | --- |
| C1 | 组合器**未被**证明为"任一组件安全即整体 IND-CCA"；缺口是 (Ext)/dual-PRF 型提取假设 | `main.tex` §IV；`lean/Combiner.lean` | 负结果（已按定位性结果标注） |
| C2 | 擦除 fail-closed 但只作用于 PSK；断流在 keypair 自身 180 s 期限；冻结时 κ 无界 | 源码分析；ProVerif Q1/Q2/Q4；`refresh_v2.csv`/`downgrade_v2.csv` | 成立，未实测（E1/E2 待跑） |
| C3 | 混合部署的降级路径与覆盖性缺口 | ProVerif Q3；`downgrade_v2.csv`；`silent_classic_s` | 成立（模型内） |
| C4 | 联合状态模型与三个年龄（OSK / keypair / composition） | `main.tex` §III；表 II | 描述性贡献 |
| C5 | 仿真工件：三报文/双时钟/置信区间/丢包扫描 | `sim_v2.py` + 6 个 CSV/JSON | 可字节复现 |

缺口与逐条证据以 `claim_evidence.csv` 为准。

## 六、论文里几个可被独立复核的数字

| 量 | 值 | 来源 |
| --- | --- | --- |
| 30% 丢包下静默窗口为零的周期占比 | 34.1%（即首次尝试成功，$(1-0.3)^3$） | `refresh_v2.csv`，n=27,449 |
| 30% 丢包下擦除率（三报文臂） | 243/27,449 = 0.885% | 同上 |
| 有效尝试容量 $C$（由 $\text{rate}=q^{C}$ 反解） | 11.3（两臂一致，$p\in\{30,40,50\}\%$） | 同上 + `sensitivity_v2/` |
| 丢包 40% / 50% 的擦除率 | 6.36% / 21.85% | `sensitivity_v2/refresh_v2_ext.csv` |
| 永久封端口：到擦除 / 擦除到断流 / 停机 | 82 s / 97.8 s / 22.95 h | `downgrade_v2.csv` |
| 冻结时 $\kappa>180$ s 的占比（1 h$^{-1}$） | 6,445 / 6,446 s | 同上 |

## 七、现在能做什么、还不能做什么

| | 状态 |
| --- | --- |
| 论文 + 全部表图 + PDF | ✅ 可一键重建（22 页，0 undefined reference） |
| 仿真可复现性 | ✅ 固定种子，两次运行字节一致 |
| ProVerif 5×5 矩阵 | ✅ 已在本机用 2.05 二进制跑通，对角线成立，transcript 已提交 |
| manifest 跨平台校验 | ✅ LF 归一化哈希；转 CRLF 后仍全部通过 |
| E1（PSK 写入是否使 keypair 失效） | ⛔ 未运行：需要 Linux + WireGuard；脚本已备，说明见 `TESTING.md` |
| E2（SIGKILL 控制面） | ⛔ 未运行：需要 Rosenpass 二进制（v0.2.3） |
| 作者块 / 基金 / AI 披露口径 | ⛔ 占位符，需作者提供 |
| 上游 BLAKE2s 文档 PR | ⛔ 未提交（需作者账号与网络） |

## 八、版本钉定

论文中所有针对 Rosenpass 的 `file:line` 引用均指向：

```text
repository: https://github.com/rosenpass/rosenpass
tag:        v0.2.3
commit:     512fe426be9281366d92a910d391fe8ddd72bd10
date:       2026-08-03
```

该源码树不在本仓库中（避免 artifact 膨胀）；复核 `file:line` 请单独检出上述提交。

## 九、使用注意

- 不要把这些仿真输出当作真实隧道的部署测量；中断时长是下界，恢复时间偏乐观。
- 不要把 ProVerif 结果当作实时时序证明；秒数来自源码常量与仿真。
- 不要把 Lean 结果当作完整密码学归约；它只检查装配两项界的算术。
- 修改图中的域分隔标签（`"…BLAKE2s"`）、PSK 注入位置或重传常量会改变协议语义与互操作性，
  不只是排版调整。
- 任何文件改动后都要最后重跑 `tools/build_manifest.py`，否则 manifest 会立刻与树不一致。

## 十、引用与许可

论文尚未定稿，作者信息与投稿状态待确认。当前未指定许可证；公开发布或引用前请由作者明确选择。
