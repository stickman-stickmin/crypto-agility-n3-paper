# REVISION-RESPONSE-v4

**对象**：《Fail-Closed but Unobserved》v3 → v4
**依据**：《论文深入同行评审报告》（下称"报告"），其阻断项 A1–A5、重大项 B1–B5、文字与规范项 C1–C9
**原则**：技术结论按证据改，不改措辞掩盖；未能完成的项写明未完成及其对结论的影响。
**正文不含修订叙述**：v3 正文中 35 处 "earlier …" 一类的评审往返语句已全部移出，集中在本文件第五节。

---

## 一、阻断项（A）：模型与实现不符的两处，已重做

### A1 重传抽象 → 按阶段的状态机

报告指出 v2 的"一次尝试 = 三条报文、退避指数单调累加"与 `protocol.rs` 不符。
核对结论：报告正确。源码在**阶段推进时**把当前阶段的**单条**报文存入 `ih.tx_buf`，
把 `ih.tx_count` 归零并重新登记重传（L1117–1127），重发的是这条报文（L1129–1134），
退避指数取该阶段自己的 `tx_count`（L1138–1156）；调用点 L740（发 InitHello）与 L812（发 InitConf）
都会重置计数。

处置：新脚本 `data/sim_v3.py` 实现 stage ∈ {0,1,2} = {InitHello, RespHello, InitConf}，
每阶段一条报文、阶段内独立 `tx_count`、推进时保留已完成进度；每阶段成功概率 $(1-p)$。
旧约定保留为同脚本内的 `epoch` 对照臂，专门用于量化这次建模修正的幅度（见 A4）。
论文落点：§III-D（`s:retrans`）、§VII-A、§VII-C。

### A2 单端模型 → 双端模型

报告指出 v2 把"单边进程死亡"建模为全局冻结，导致"崩溃时可用性完全不受影响"这一结论不可靠。
核对结论：报告正确，且后果比报告估计的更结构化——不是数字偏移，而是**结论方向反了**。

处置：`sim_v3.py` 维护两端各自独立的状态：会话计时器、崩溃过程、配置 PSK 字段；
握手成功需要两端都活着且报文送达；"是否匹配"由两条 PSK 时间线的值判定，而不是由标志位设定。
崩溃按两种模式分别扫描：`independent`（一次一端）与 `paired`（两端同时，对应车队动作）。
论文落点：§III-E（"Freezing is a property of the pair"）、§VII-A、§VII-D。

修正后的结论（Table VIII，1.00 h⁻¹）：

| 情形 | 停机 | 两端配置值不一致 | κ>180 s | 判定 |
| --- | --- | --- | --- | --- |
| 单端崩溃 | 2.38 h/24 h | 0.94 h/24 h | 0.18 h/24 h | 响的中断，但不可归因 |
| 双端停止 | 0.00 h/24 h | 0.00 h/24 h | 2.70 h/24 h | 静默，κ 无界 |

因此 v3 摘要中"最大静默曝光是已停止的控制面"这一句必须重写：它只对**双端同时停止**成立；
单端崩溃会**转成中断**（1.00 h⁻¹ 下 42.8 次崩溃中有 24.0 次转成中断，57%）。
论文落点：摘要、§I-C 贡献 1、§II-E（P2 的量化改写）、§III-E、§VII-D、§VIII-A 第 2 条、§X。

### A4 重跑全部生成器，并把"差异本身"写成一项发现

已重跑：`sim_v3.py`（场景 A+B，35 s）、`sim_v3.py --only a --ext --out-dir sensitivity_v3`（4 s）、
`make_numbers.py`、`make_tables.py`、`make_figures.py`；`numbers.tex` 现为 75 个宏，
正文与图注中不存在手写数字。

新增 **Table VI**（`tables/tab_delta.tex`）：同一量在三种抽象下的对照，是本次修订的核心方法论产出。

| $p$ | stage（源码语义） | burst（同均值、10 s 突发） | epoch（旧抽象） |
| --- | --- | --- | --- |
| 20% | 0/29,000 | 40/28,867 = 0.14% | 5/29,000 = 0.02% |
| 30% | **0/29,000** | 67/28,549 = 0.235% | **202/28,624 = 0.706%** |
| 40% | 3/28,994 = 0.010% | 160/28,126 = 0.57% | 1,547/27,049 = 5.72% |
| 50% | 23/28,769 = 0.080% | 317/27,665 = 1.15% | 5,149/24,786 = 20.77% |

两条独立结论由此产生，并写进 §VII-B 与 §VII-C：
(i) 旧抽象**高估** fail-closed 路径可达性 1–3 个数量级，且随丢包上升而放大（50% 处 260 倍）；
(ii) 独立丢包在任何 ≤30% 的档位都**无法**触发擦除，真正把它推到那里的是**时间相关性**
（同均值的突发注入即可），所以"擦除率"必须同时声明重传语义与丢包相关性。

图也按新数据重画：Fig. 1(b) 改成 stage 臂 + burst 臂的生存函数（并标注 60 s 上限）；
Fig. 3 的 24 h 预算从 4 段改为 **5 段**，新增"两端配置值不一致（静默、中断在即）"，
使 §III-C 的机制第一次在预算图里可见。

### A5 摘要与结论按新证据重写

- 摘要：压缩到约 190 词，删除"changes three conclusions"式元叙述与过多数值，只保留三条结论。
- 结论：改为四条纠正，并明确"单端崩溃是中断、双端停止才是静默"。
- agility contract 第 2 条新增一个字段："**多少个参与方必须同时运行**，这个上界才成立"——
  单端模型下这个字段被隐藏了，而它恰好决定失效形态（中断 vs 无界）。

### A3 未完成：E1/E2 仍未运行

`experiments/e1_psk_swap.sh` 需要 Linux + WireGuard 模块，本环境（Windows，无 wg）无法执行；
E2 还需要 Rosenpass v0.2.3 二进制。**本轮没有伪造或近似这两项数据**。

对论文的影响已按报告要求处理：
- Table IX（原 Table VII）逐条列出四个实验与"会证伪什么"；
- §VIII-B 明确"在 E1/E2 运行之前，每一个 '≤180 s' 都是推导而非实测"；
- TESTING.md 的定位改写为实验方案（protocol），不再是"交给后续代理的任务说明"。

---

## 二、重大项（B）

| # | 处置 | 落点 |
| --- | --- | --- |
| B1 | 新增参考文献条目 `rosenpass2026analysis`（`analyze.sh` + `analysis/01_secrecy.entry.mpv` + `02_availability.entry.mpv`，钉到 `512fe42`）；新增 §V-F 逐项对照上游模型与本文模型在抽象层次、查询词汇（`@lemma/@query/@reachable` vs Q0–Q4 + 单规则变异）、保证类型上的差异；§V-G 说明四类工件之间无 refinement 关系 | `refs.bib`、§V-F、§V-G |
| B2 | 新增 §IV-C："符号充分性不是计算归约"。正面回应 whitepaper"单个安全封装即足够"与 `01_secrecy` 对应引理：Dolev–Yao 下的充分性 ≠ 计算模型下带界的归约；本节的负结果不推翻符号结论，只指出计算侧缺的那一步就是 (Ext) | §IV-C（`s:symcomp`） |
| B3 | 所有含区间的表注/图注加"intervals are within-model"；§VII-A 末段显式说明区间不含模型形式不确定性；§VIII-B 新增"模型形式不确定性压过抽样不确定性"一段，并给出 1–3 个数量级的量级对比 | 表 VII、表 VIII 注；§VII-A、§VIII-B |
| B4 | 贡献 5 由 "Evidence of four kinds" 改为 "Four artefacts with explicitly stated reach"，并加一句"四类工件之间未建立 refinement 关系"（另设 §V-G 展开） | §I-C 第 5 条、§V-G |
| B5 | §I-D 第 3 条与 §VI-B 明确：P4/P5 的判定是**源码路径分析**，未做任何 verbosity 下的日志实测；并列出由此排除的问题（时间戳粒度、时钟偏移、`wg set` 失败率） | §I-D、§VI-B |

---

## 三、文字与规范（C）

| # | 动作 | 状态 |
| --- | --- | --- |
| C1 | 清理全部修订往返语句（原 35 处 "earlier"），正文只留最终结论；原句移入本文件第五节 | ✅ |
| C2 | 摘要压缩至约 190 词，去元叙述与过多数值 | ✅ |
| C3 | 删除 `TODO(authors)` / `TODO(refs)`；作者块改为匿名占位（双盲评审用），不以虚构姓名填充；`\markboth` 与 `\thanks` 中的 "draft" 字样删除 | ✅（真实姓名/基金仍需作者提供） |
| C4 | 页数统一为 **23**（README、REPRO、paper.spec.yaml、`pdfinfo` 实测一致） | ✅ |
| C5 | "widely used" 改为 "a documented reference design" | ✅ |
| C6 | refs.bib 六项：CSWP 39 → **CSWP 39-upd1**（DOI `10.6028/NIST.CSWP.39-upd1`，2026-06-24）；PQ-WireGuard 改 `@inproceedings`（IEEE S&P 2021, pp. 304–321, DOI `10.1109/SP40001.2021.00030`）；whitepaper 改为带 commit + 访问日期的 `@misc` 并注明"工程指南、非同行评审"；ProVerif 改为工具条目并说明"2.05 是版本号，年份是访问年"；`wireguardprotocol` 注明"页面无署名/日期，年份为访问年"；新增上游分析条目 | ✅ |
| C7 | §II-C 固定 κ 的量纲（秒）、起点（产生当前共享 OSK 的握手完成时刻）与定义域（两端配置值一致时才有定义） | ✅ |
| C8 | 删除 Table VII（相关工作对比表），改为 3 段文字（含"timer 与 state 的所有权"这条轴） | ✅ |
| C9 | REPRO.md 与 README 均写明 `verify_manifest.py` 必须在仓库根目录运行 | ✅ |

---

## 四、其他随之变动的部分

- **§V 合并**：原 §V"Formal Models and Their Reach"与原 §VIII"Symbolic Results"合并为一节
  （现 §V），删除了 Q2 结构性 vacuous 这一结论在四处重复的表述；Lean 状态并入 §IV-D。
- **节数**：11 节 → 10 节（I 引言、II 背景、III 刷新语义、IV 组合器、V 符号分析与可达性、
  VI 源码分析、VII 仿真、VIII 讨论、IX 相关工作、X 结论）。
- **表格重编号**：Table I–IX 与正文引用全部由 LaTeX 解析，未手写。
- **图注**：Fig. 1(b) 的"零窗口比例方向"改为宏输出（`\numZeroWinPct`），Fig. 3 改为 5 段并重写图注。
- **生成器修正**：`make_numbers.py` 的宏名去掉数字（`\newcommand` 不允许数字，`\numWinP95Stage`
  曾导致编译失败）；`tab_delta.tex` 由单栏 `table` 改为 `table*`（单栏浮标在本模板下丢失 `\label`）。

---

## 五、从正文移出的修订痕迹（供审稿人核对，正文已不含）

| 原文（v3）位置与语句 | 现在的处理 |
| --- | --- |
| §III-D："The earlier text said every handshake message carried one." | 直接陈述 biscuit 只出现在 RespHello/InitConf；删去对旧文的指涉 |
| §III-F："which is how the earlier reading of this implementation went wrong" | 改为"collapsing them is how the properties stop being testable" |
| §IV："the claim we made in an earlier analysis of it" | 保留一次自陈（"one we made ourselves"），不再展开往返 |
| §IV-B："That is the specific error we correct here." | 改为"is the endpoint step of the natural argument"，只描述论证，不描述修订 |
| §IV-E："an earlier version of this section overstated it in three ways" | 改为"The reach of that development is narrow in three specific ways" |
| §VII-C 图注："The earlier caption asserted the complement … factor of two" | 图注只给比例与方向，由宏输出 |
| §VII-C："The earlier text asserted that the window admits 'about eleven attempts'" | 该段整体删除：新模型下"有效容量 C"这一量已不成立，改为按阶段的分析 |
| §VIII-C："It establishes two things, and the earlier version claimed three." | 改为"It establishes two things." |
| §VIII-B："The earlier version wrote that these errors point in opposite directions" | 改为按方向逐条陈述（相关丢包↑、数据面丢包↑、长尾停机↑，故为上界/下界） |
| §IX 末："The earlier text listed them among the commands … wrong in both directions" | 改为"Two superseded scripts … no table or figure reads them" |

---

## 六、数字对照（v3 → v4）

| 量 | v3 | v4 | 变化原因 |
| --- | --- | --- | --- |
| 30% 丢包擦除率 | 243/27,449 = 0.885% | **0/29,000**（上界 0.013%） | 阶段化重传（A1） |
| 同档 epoch 臂 | —（即 v3 的模型） | 202/28,624 = 0.706% | 复现旧抽象，作为对照 |
| 静默窗口均值 / p95 | 3.90 s / 24.2 s | 0.80 s / 2.9 s | 同上 |
| 单端崩溃 1.00 h⁻¹：停机 | 0.00 h | **2.38 h** | 双端（A2） |
| 单端崩溃 1.00 h⁻¹：κ>180 s | 1.791 h（几乎全 frozen） | 0.18 h（残差为两端停机偶然重叠） | 同上 |
| 双端停止 1.00 h⁻¹：κ>180 s | —（未建模） | 2.70 h，停机 0.00 h | 新增臂 |
| 封端口：阻断→擦除 / 擦除→断流 | 82 s / 97.8 s | 62 s / 118.3 s | 阶段化重传改变了握手完成时间 |
| 封端口：永久停机 | 22.95 h | 22.95 h | 不变（不依赖握手细节） |
| 基线 24 h 决策点 | 1,409（690+719） | 1,438（719+719） | 双端计数口径 |

---

## 七、仍未闭合（残差风险，正文已声明）

1. **E1/E2 未运行**：全部 "≤180 s" 仍是推导；PSK 写入不清除 keypair 仍是承重假设。
2. **无双端符号模型**：ProVerif 模型仍是单进程，pair 级性质（A2 的核心）没有符号侧对应物；
   §V-F 已把它列为下一件要做的工件。
3. **模型形式不确定性只量化了两条**：单次握手在飞、`wg set` 原子性、零握手时延、数据面零丢包
   仍是假设；§VIII-B 已逐条列出方向但未量化。
4. **突发信道只有一个尺度**（10 s）；更长的突发等价于分区，已在正文说明但未扫描。
5. **作者信息、基金、AI 披露口径**：需作者决定；当前为匿名占位。

---

# 增补：v4 → v5（实验轮）

v4 的第七节把"E1/E2 未运行"列为最大的残差风险。这一轮把前两个实验做了，
以下只记变化，其余结论不变。

## 1. 新增 §VII-G（"Two Measurements, and What They Do Not Settle"）

原来 §VIII-B 只有一张"四个我们没做的实验"表（Table IX）。现在该表移进 §VII-G，
并加"Measured"列；§VII-D 的单端崩溃段、§III-H 的 P2/P4 评分、§VI-C 的待办项
（"we did not test it"）、§I-D 的证据边界，全部改为引用实测。

## 2. 实测结果

| 实验 | 设定 | 结果 | 原预测 |
|---|---|---|---|
| E1 | 隧道建立后向一端写入对端不共享的 PSK，逐秒轮询 | **178.7 s** 后断流；断流时握手已 3 min 1 s，即 keypair 在写入前约 2 s 安装；恢复共享 PSK 即恢复 | 断流落在 keypair 自身 180 s 期限 ✓ |
| E2 | PSK 匹配后 `SIGKILL` 一端，逐秒比对两端 PSK 与可达性 | 擦除 **170.2 s**；再转发 **120.3 s**（两端值不同）；合计 **290.4 s** 断流；两端日志 **0 字节** | 擦除 ≤180 s、断流 ≤360 s、无记录 ✓ |

单机环境：Ubuntu 24.04.5 / 内核 6.8.0-155 / 两个 netns + veth / `wireguard-tools` 1.0.20210914 /
Rosenpass 0.2.3 发布包。日志 `experiments/results/e1_20261213T121548.log`、`e2_20261213T124309.log`。

## 3. 措辞层面的三处降级/升级

- **升级**："PSK 写入不清除已装 keypair" 从"读源码得到的承重假设"改为"已实测"，
  但只限该假设本身。
- **降级**：§VIII-B 的限制条目从 "No live measurement" 改为 "One host is not a deployment"，
  明确单机 netns 不提供路由/MTU/NAT 差异与丢包到达过程，因而只校准**形状**不校准**量级**。
- **不变**：丢包与突发仍是模型输入；E3/E4 未运行，"阻断后 ≤360 s 断流"与
  "PSK 写入相对握手的原子性"仍是推导。

## 4. 执行时暴露的脚本缺陷（已修）

E1：`listen-port` 位置错误、`wg set` 不装路由、路由早于接口 `up`、`sleep 2` 后即判定握手。
E2：残留 netns/daemon 导致后续全程 `File exists`、**两端都配 `endpoint` 会跑出两个会话**
导致 PSK 永不相等（改为单端发起）。细节见 `TESTING.md` §2.1、§3.4。

## 5. 数字来源

四个间隔由 `paper/tables/make_numbers.py` 从日志正则解析成宏
（`\numEOneOutage` 等），与仿真数字同一条流水线，正文仍无手写数字。

---

# 续：v5 → v6（E3 已运行，E4 只核验可行性）

## 6. E3 的结果并入论文

`block→erase` **170.9 s**、`erase→down` **119.7 s**、`block→down` **290.5 s**、
**最后一次成功握手→down 180.8 s**、解封后 **5.1 s** 恢复、两端日志 **0 字节**；
两端各自擦除且**值不同**。§VII-G 增加一段，Table IX 的 E3 行改为“run”，
摘要与 §I-D／§VIII-B 的“两个实验”改为“三个”。

## 7. 一次被作废的运行，以及它换来的结论

第一版 E3 用 `iptables -I OUTPUT -p udp --dport 9999 -j DROP`（连出向一起打掉）。
initiator 在 `T_stale`≈120 s 退出，报 `Operation not permitted (os error 1)`。
单独验证确认：本内核上本地生成的 UDP 包被 DROP 时 `sendto(2)` 返回 **EPERM**，
而 Rosenpass 0.2.3 把发送错误直接冒泡出事件循环。

因此“封端口”只能是**接收侧**的丢弃：包照常发出、在对端被丢。正式运行改为
`INPUT --dport 9999`，两端 daemon 都能走到自己的定时器。作废的那次运行留在
`experiments/results/negative/`，附 README 说明为什么它不是证据。

## 8. E4：只核验了可行性，没有结果

- `tc netem delay 700ms` 双向 → veth RTT 0.037 ms → 1404 ms；
- 强制握手后轮询 `latest-handshakes`：**1.41 s** 完成（三次 1.408–1.416 s），即窗口可测；
- 在 initiation 后 0.6 s 写入，确实落在窗口内。

探针**不是** E4：它只在单端写入不同 PSK，此后两端永不匹配，隧道不通由不一致造成，
不是竞态。做 E4 需两端写同一新值（或写完写回），才能回答“是否只丢一个重试间隔”。
论文 Table IX 的 E4 行仍为未运行。
