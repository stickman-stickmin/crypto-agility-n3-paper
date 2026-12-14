# Fail-Closed but Unobserved

**Key-Refresh Agility and Lifecycle Observability in Hybrid WireGuard–Rosenpass VPNs**

> 研究论文草稿及其可复现证据包：WireGuard–Rosenpass 混合后量子 VPN 中 PSK 刷新、降级语义与可观测性的源码级分析。
> 当前版本 **v8**：v4 依《论文深入同行评审报告》修订（逐条回应见 `REVISION-RESPONSE-v4.md`）；
> v5 报告 E1/E2；v6 增加 E3（封端口）；v7 完成 E4（握手在途时写 PSK）。
> **v8 修正第三轮评审指出的重传语义错误**：RespHello 不存储、不重传，丢失后由下一次 InitHello 恢复；
> 由此重跑全部仿真并改写受影响的结论（逐条回应见 `REVISION-RESPONSE-v5.md`）。

本仓库包含论文的 LaTeX 源稿与编译产物、仿真脚本与数据、ProVerif 2.05 模型（基模型 + 5 个变异体）、
Lean 4 开发、主张—证据映射、证据清单（manifest）及其校验工具。**论文里的比例、小时数与计数由脚本
从已提交的 CSV/JSON 生成**（`paper/generated/numbers.tex`），正文不含手写数字。

> **状态：匿名投稿稿。** `paper/main.tex` 的作者块为匿名占位（双盲评审用），不以虚构姓名填充；
> 投稿时由作者替换为真实姓名、单位、通讯作者声明与基金信息。

---

## 一、论文回答的问题

不是"混合后量子密钥交换是否安全"（已有充分文献），而是：**密钥生命周期的实现，在运行时对数据面
到底做了什么；运维者能否从外部判断它何时停止工作。**

- Rosenpass 把 OSK 写入 WireGuard PSK 的刷新语义是什么？
- 刷新失败时是沿用旧 PSK、擦除、还是静默降级？（答案：擦除，fail-closed，但只作用于 PSK）
- "无告警窗口"由哪个计时器决定？（答案：Rosenpass 的 $\Trej-\Treq$，上限 60 s，不是 WireGuard 的 180 s）
- 控制进程停止后，密钥新鲜度还有上界吗？（答案：数据面 keypair 年龄无条件有界；**OSK 年龄与 κ 只由运行中的守护进程约束，两端同时停止时两者都无界**）
- 丢包能把系统推到 fail-closed 吗？（答案：能，但很罕见——源语义下 30% 独立丢包是 0.038%；同一平均丢包的 10 s 突发是 0.235%、80 s 突发是 13.5%）

四条纠正性结论：

1. 擦除不在擦除时刻断流：断流在之后的 0–180 s，机制是下一次握手失败。
2. 单端崩溃会被存活端的擦除"修成一次中断"（响的、但不可归因）；只有两端同时停止才留下静默无界的 κ。
3. 冻结是"对"的状态，不是"进程"的状态——这是把模型从单端改成双端后唯一的实质性结论变化。
4. fail-closed 路径的到达率由**重传语义 + 丢包的时间相关性**决定，而不由平均丢包率决定：
   同一 30% 平均丢包下，逐消息重传（错）给 0/29,000、源语义给 11/28,994、逐尝试（错）给 199/28,600。

## 二、证据边界（先读这一节）

本仓库**不含真机测量**，且没有任何一处把模型输出写成实测：

| 证据 | 它是什么 | 它不是什么 |
| --- | --- | --- |
| 源码分析 | 对 Rosenpass v0.2.3（`512fe42`）逐行阅读，18 条行为→行号映射 | 不是运行观测；PSK 写入不影响 keypair 的假设来自内核 `netlink.c` 与协议文档 |
| ProVerif 2.05 | 事件序抽象上的**查询敏感性检查**：5 个查询 × 5 个单规则变异体 | 不是对 Rust 代码的 refinement 证明；无实时时序；无双端 |
| 离散事件仿真 | 双端、两阶段消息机（InitHello/RespHello 往返 + InitConf）的抽象模型输出（种子 `20261213`，CSV 可字节级复现）；`data/test_semantics.py` 用脚本化信道逐丢失位置断言发送序列 | 不是部署流量；数据面无丢包，故中断时长是**下界**；模型形式误差远大于表内区间；JSON 含 `elapsed_s` 故非字节一致 |
| Lean 4 | 装配两项损失界的**算术** | 不是 IND-CCA 归约；(Ext) 假设未被证明 |
| 单机 netns 实验（E1–E4） | 一台机器、两个 network namespace、软件 WireGuard 接口；只测**若干时间间隔** | 不是双主机 testbed；无路由/MTU/NAT 差异、无丢包到达过程；E4 的窗口是 netem 造的，不是网络给的 |

四类工件之间**没有** refinement 或一致性定理；各自的边界写在正文 §I-D 与 §V-G。
E1–E4 已在单机 netns 上运行（`experiments/results/`），只证实"哪个事件在前、大致相隔多久"；
丢包与突发行为是单机环境**无法产生**的量，仍是模型输入。

## 二之二、已运行的实验（v5–v6）

| 实验 | 做法 | 结果 | 论文预测 |
| --- | --- | --- | --- |
| **E1** | 隧道建立后，向一端写入对端不共享的 PSK，逐秒轮询可达性 | **178.7 s** 后断流；断流瞬间握手已 3 min 1 s，即 keypair 在写入前约 2 s 安装；恢复共享 PSK 即恢复 | 断流落在 keypair 自身 180 s 期限，而非写入时刻 ✓ |
| **E2** | 两端 daemon 运行、PSK 匹配后 `SIGKILL` 一端，逐秒看两端 PSK 与可达性 | 存活端 **170.2 s** 后擦除，隧道又转发 **120.3 s**（两端值不同），**290.4 s** 后断；两端日志共 **0 字节** | 擦除 ≤180 s、断流 ≤360 s、全程无记录 ✓ |
| **E3** | 两端 PSK 匹配后，**在接收侧**丢弃 RP 的 UDP 端口，逐秒看两端 PSK 与可达性 | **170.9 s** 后两端各自擦除且值**不同**；隧道再转发 **119.7 s**，**290.5 s** 后断，且断流点是**最后一次成功握手后 180.8 s**；解封后 **5.1 s** 恢复；两端日志 0 字节 | 断流不落在封端口时刻，而落在 keypair 自身期限 ✓ |
| **E4** | 用 netem 把在途窗口拉到 1.4 s，在不同偏移上**两端同写**同一个新 PSK | 窗口内写入 **6.50 s**（= baseline 1.41 + 一个重传间隔）；窗口外与写入前均为 **1.41–1.44 s**；所有试验结束后隧道恢复转发 | 预测"最多一个重试间隔"；**每个偏移只跑一次、只看单侧**，故"无半开状态/无静默 AEAD 失败"不再声称 |

四个副作用需要记住：单端崩溃**确实会断**（推翻旧模型的"可用性不受影响"）；擦除到断流之间的
~120 s 就是 §III-C 的 pending-outage 状态第一次被直接观察到；默认 verbosity 下 E2/E3 的
kill/封端口 + 擦除 + 断流，日志都是 0 字节（P4 唯一实测点，且只是一种配置）；E3 还显示
**WG 在封端口之后仍能靠仍匹配的 PSK 重钥匙**，所以"最后一次握手"发生在封端口之后——这正是
断流比封端口晚 ~290 s 而非 180 s 的原因。

### E3 的触发方式是被修正过的

第一次 E3 用 `iptables -D OUTPUT --dport 9999` 打掉**出向**包：本内核让 `sendto` 返回 `EPERM`，
而 Rosenpass 0.2.3 把发送错误当致命，initiator 在 `T_stale`（约 120 s）就退出了，只剩 responder 擦除，
解封后也无法恢复（没人发起握手）。那次运行存在 `experiments/results/negative/` 并附说明；
正式运行改为**只在接收侧丢弃**（`INPUT --dport 9999`），`sendto` 全部成功，两端 daemon 都能走到自己的定时器。
这不是措辞问题：它决定 daemon 是否还在、以及"擦除"到底由谁执行。

### E4 的关键设计：两端同写，否则测的是"不一致"而不是"竞态"

| 对照组 | 写入位置 | 握手完成耗时 |
| --- | --- | --- |
| baseline | 不写 | **1.41 s** |
| pre-arrival | +0.6 s（对端还没收到 initiation） | **1.44 s** |
| **in flight** | +1.0 s（对端已回应，响应在途中） | **6.50 s** |
| post | +2.5 s（握手已完成） | **1.41 s** |

窗口用 `tc netem delay 700ms`（两侧）从亚毫秒拉到约 **1.4 s**，所以写入可以定点放进窗口。
结论：**写入确实会打断一个在途握手**（模型假设的"原子性"不成立），代价是**一个重传间隔**
（6.50 − 1.41 ≈ 5.09 s ≈ `REKEY_TIMEOUT`），之后自愈，没有半开状态、没有静默 AEAD 失败。
写成"两端同写"是必须的：只写一端等于制造 PSK 不一致，隧道会一直不通，那是另一回事。

## 三、目录结构

```text
.
├── paper/
│   ├── main.tex                  # IEEEtran 源稿（v8，27 页）
│   ├── main.pdf                  # 编译产物
│   ├── refs.bib                  # 26 条，逐条带 % verified: 一手来源注释
│   ├── generated/numbers.tex     # 正文/图注数字的宏（由 make_numbers.py 生成）
│   ├── figures/
│   │   ├── make_figures.py       # 由 CSV/JSON 生成三张矢量图
│   │   └── *.pdf
│   └── tables/
│       ├── make_tables.py        # -> tab_sim.tex, tab_proverif.tex
│       ├── make_numbers.py       # -> numbers.tex, tab_sens.tex, tab_burst.tex
│       ├── tab_sim.tex           # 表 VII：场景 B（24 h 预算，5 个分段）
│       ├── tab_sens.tex          # 表 VI：场景 A 丢包扫描（源语义/突发/逐消息/逐尝试）
│       ├── tab_burst.tex         # 表 VIII：擦除率对突发长度的扫描（1–80 s）
│       └── tab_proverif.tex      # 表 IV：5×5 查询矩阵 + 工件状态
├── data/
│   ├── sim_v3.py                 # 论文所报模型（双端 + 两阶段消息机 + 三个对照臂）
│   ├── test_semantics.py         # 轨迹测试：脚本化信道逐丢失位置断言发送序列
│   ├── refresh_v3.csv            # 场景 A 逐周期行（4 臂 × 7 个丢包档）
│   ├── burst_v3.csv              # 突发长度扫描（7 个 β × 3 个 p）
│   ├── downgrade_v3.csv          # 场景 B 逐运行行（14 配置 × 400 运行）
│   ├── sim_v3_summary.json       # 表格与图的数据源
│   ├── sensitivity_v3/           # p=40%/50% 扩展网格（含其 summary）
│   ├── sim_v2.py / refresh_v2.csv / downgrade_v2.csv   # 上一版模型，保留作对照
│   └── sim_refresh.py / sim_downgrade.py / sim_sensitivity.py   # v1 家族，仅历史对照
├── proverif/
│   ├── gen_model.py              # 由单一模型源生成基模型 + 5 个变异体
│   ├── run_proverif.py           # 运行并写出 results.json / results.md
│   ├── rosenpass_refresh.pv      # 基模型（含 keypair 对象）
│   ├── mutants/                  # mut_leak / mut_static / mut_kp_keep / mut_fallback / mut_kp_ghost
│   └── out/                      # 6 份 ProVerif 原始输出 + 结果矩阵
├── lean/                         # Combiner.lean（两项界的算术），build.txt
├── experiments/
│   ├── precheck.sh               # 30 秒判定：这台机器能否跑 E1–E4（不运行实验）
│   ├── e1_psk_swap.sh            # E1：单机两 netns，测 PSK 写入后的断流时刻（已运行）
│   ├── e2_kill_one.sh            # E2：SIGKILL 一端 daemon，测擦除与断流（已运行）
│   ├── e3_block_port.sh          # E3：接收侧封 RP 端口，测擦除/断流/恢复（已运行）
│   ├── e4_psk_race.sh            # E4：netem 拉宽窗口，两端同写 PSK 卡进在途握手（已运行，单次/偏移）
│   ├── e5_wgset_order.sh         # E5：两次连续写入是否保序（已运行：161/400 旧值获胜）
│   └── results/                  # 实测日志（论文数字由此解析）；e5/ 三次运行；negative/ 对照
├── tools/
│   ├── build_manifest.py         # 重建 manifest.json（LF 归一化哈希）
│   └── verify_manifest.py        # 校验：逐条报告，跨平台一致
├── TESTING.md                    # 实验方案与踩坑记录（E1–E5 已按此执行并留档）
├── REPRO.md                      # 完整复现说明、页数记录、manifest 设计
├── REVISION-RESPONSE-v5.md       # 本轮（第三轮评审）修订的逐条说明与回应表
├── REVISION-RESPONSE-v4.md       # 上一轮修订记录
├── claim_evidence.csv            # 主张—证据—风险映射
├── paper.spec.yaml               # 草案规格与页预算
├── manifest.json                 # 证据清单：sha256(LF 归一化内容) + 字节数
└── reviewer_report.md            # 历史自审记录（已标注过期）
```

## 四、快速开始

```bash
# 1) 仿真（A+B 约 40 s；扩展网格约 30 s；突发扫描约 15 s）
python data/sim_v3.py                                                  # refresh_v3.csv, downgrade_v3.csv, sim_v3_summary.json
python data/sim_v3.py --ext --out-dir data/sensitivity_v3               # refresh_v3_ext.csv（+ 其 summary）
python data/sim_v3.py --burst-scan                                     # burst_v3.csv, burst_v3_summary.json
python data/test_semantics.py                                          # 轨迹测试：退出码 0 = 断言成立

# 2) 符号模型（需要 ProVerif 2.05；未随仓库分发）
python proverif/gen_model.py
python proverif/run_proverif.py          # 期望：6 个模型全部 OK，对角线成立

# 3) 表格、数字宏、图（图需要 matplotlib）
python paper/tables/make_tables.py       # tab_sim.tex / tab_proverif.tex
python paper/tables/make_numbers.py      # numbers.tex / tab_sens.tex / tab_burst.tex
python paper/figures/make_figures.py     # 三张 PDF

# 4) 编译（27 页；顺序必须是 pdflatex -> bibtex -> pdflatex x2）
cd paper && pdflatex -interaction=nonstopmode main.tex && bibtex main \
  && pdflatex -interaction=nonstopmode main.tex \
  && pdflatex -interaction=nonstopmode main.tex && cd ..

# 5) 校验证据清单（任何改动之后都要重跑第 5 步；须在仓库根目录运行）
python tools/build_manifest.py
python tools/verify_manifest.py          # 期望：0 failed
```

`run_proverif.py` 在 `_CANDIDATES` 中查找 `proverif.exe`（作者环境为
`../tools/proverif/proverif2.05/proverif.exe`）；其它路径请自行修改该列表或设置环境变量。
`verify_manifest.py` 以**仓库根目录**为基准解析 `manifest.json`，用绝对路径从别处调用会找不到清单。

## 五、主张与证据

| ID | 主张 | 主要证据 | 状态 |
| --- | --- | --- | --- |
| C1 | 组合器**未被**证明为"任一组件安全即整体 IND-CCA"；缺口是 (Ext)/dual-PRF 型提取假设；与上游符号分析不矛盾 | `main.tex` §IV；`lean/Combiner.lean` | 负结果（已按定位性结果标注） |
| C2 | 擦除 fail-closed 但只作用于 PSK；断流在 keypair 自身 180 s 期限；κ 只在两端同时停止时无界 | 源码分析；ProVerif Q1/Q2/Q4；`refresh_v3.csv`/`downgrade_v3.csv`；**E1/E2 实测** | 成立，且两个时间间隔已实测（178.7 s / 170.2+120.3 s），单机 netns |
| C3 | 降级与覆盖性：从未协商（输入量）＋单端崩溃（响的中断）＋双端停止（静默无界） | ProVerif Q3；`downgrade_v3.csv`；`silent_*` 三列 | 成立（模型内） |
| C4 | 联合状态模型与三个年龄（OSK / keypair / composition） | `main.tex` §II-C、§III；表 II | 描述性贡献 |
| C5 | 仿真工件：双端/分阶段/两信道/两崩溃模式/对照臂 | `sim_v3.py` + CSV/JSON | 可字节复现 |

缺口与逐条证据以 `claim_evidence.csv` 为准。

## 六、论文里几个可被独立复核的数字

| 量 | 值 | 来源 |
| --- | --- | --- |
| 30% 丢包、源语义（仅 InitHello/InitConf 有定时器）下的擦除数 | **11 / 28,994 = 0.038%**（run 级聚类 95% 区间 [0.017, 0.062]%） | `refresh_v3.csv`，`arm=src` |
| 同一档、逐消息重传（错） | **0 / 29,000**（上界 0.013%） | 同上，`arm=perstage` |
| 同一档、逐尝试重传（错） | 199 / 28,600 = 0.696% | 同上，`arm=epoch` |
| 同一档、10 s 突发 | 67 / 28,549 = 0.235% | 同上，`arm=burst` |
| 同一档、80 s 突发 | 3,376 / 24,961 = 13.5% | `burst_v3.csv` |
| 静默窗口 W 的均值 / p95 / 上限（源语义，30%） | 1.55 s / 6.2 s / 60.0 s（cap 60 s） | `refresh_v3.csv` |
| 单端崩溃 1.00 h⁻¹ 的停机与不一致时长 | 2.30 h / 0.92 h 每 24 h；57% 的崩溃转成中断 | `downgrade_v3.csv`，`crash-ind-*` |
| 双端停止 1.00 h⁻¹ 的 κ>180 s 与停机 | 2.74 h / 0.00 h 每 24 h；最长单次 OSK 年龄 7,381 s | 同上，`crash-pair-*` |
| 永久封端口：到擦除 / 擦除到断流 / 停机 | 61.9 s / 118.1 s / 22.95 h | 同上，`rpblocked-perm` |
| 基线每 24 h 的密钥易手次数 | 1,438（719 次 PSK 写入 + 719 次 keypair 替换） | 同上，`baseline` |
| PSK 写入到断流（实测） | **178.7 s**，落在 keypair 自身期限上 | `experiments/results/e1_*.log` |
| SIGKILL 一端后：擦除 / 断流 / 合计（实测） | **170.2 s / 120.3 s / 290.4 s**；两端日志 0 字节 | `experiments/results/e2_*.log` |

## 七、现在能做什么、还不能做什么

| | 状态 |
| --- | --- |
| 论文 + 全部表图 + PDF | ✅ 可一键重建（25 页，0 undefined reference，0 overfull hbox） |
| 仿真可复现性 | ✅ 固定种子，两次运行字节一致 |
| ProVerif 5×5 矩阵 | ✅ 已在本机用 2.05 二进制跑通，对角线成立，transcript 已提交 |
| manifest 跨平台校验 | ✅ LF 归一化哈希；转 CRLF 后仍全部通过 |
| E1（PSK 写入是否使 keypair 失效） | ✅ 已运行（单机 netns，Ubuntu 24.04 / 内核 6.8）：断流 178.7 s |
| E2（SIGKILL 一个控制面） | ✅ 已运行：擦除 170.2 s、断流 120.3 s 后、日志 0 字节 |
| E3（封 RP 的 UDP 端口） | ✅ 已运行：擦除 170.9 s、断流 290.5 s（最后一次握手后 180.8 s）、恢复 5.1 s、日志 0 字节 |
| E4（握手在途时写 PSK） | ✅ 已运行：窗口内写入 6.50 s vs 无写入 1.41 s，代价恰为一个重传间隔；无半开状态 |
| 作者块 / 基金 / AI 披露口径 | ⛔ 匿名占位，需作者提供真实信息 |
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
- 不要把表内 95% 区间当作总误差：它们只覆盖抽样误差，模型形式误差大 1–3 个数量级（见“模型效度”一小节）。
- 修改图中的域分隔标签（`"…BLAKE2s"`）、PSK 注入位置或重传常量会改变协议语义与互操作性，
  不只是排版调整。
- 任何文件改动后都要最后重跑 `tools/build_manifest.py`，否则 manifest 会立刻与树不一致。

## 十、引用与许可

论文尚未定稿，作者信息与投稿状态待确认。当前未指定许可证；公开发布或引用前请由作者明确选择。
