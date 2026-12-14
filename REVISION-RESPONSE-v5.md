# 修订说明 v5：回应第三轮评审（`D:/program/paper-v2.1/review.md`）

**评审对象**：`main` @ `551f8b2`（25 页，E1–E4 已运行）
**本轮结果**：27 页；阻断项已按源码重建模型并重跑全部仿真；论文结论随之改写（不是加免责声明）。
逐条对应见 §1–§8，数字变化见 §9。

---

## 0. 一句话结论

第三轮评审的核心指控成立：**仿真的重传机与 `protocol.rs` 不符**，而这条错误正好压在论文的定量贡献上。
修法不是在文字上退让，而是重建消息机、重跑全部数据、把两条更粗的读法留作对照臂，并把"不能"改成
"未观测 + 上界"。修正后论文的第二个贡献从"独立丢包到不了 fail-closed"变成
"到得了，但到达率由**重传语义 × 丢包相关性**决定，两个错误读法各偏两个数量级"——这是一个更弱、
也更难被推翻的主张。

---

## 1. 阻断项：RespHello 重传语义（review §III-1）→ 已修

### 1.1 源码事实

钉定树里 `store_msg_for_retransmission` 只有两处调用：

| 位置 | 存的是什么 | 行号 |
| --- | --- | --- |
| `initiate_handshake` | `InitHello` | `protocol.rs` L735–L742（调用在 L739–740） |
| `handle_msg` 的 `RespHello` 分支 | `InitConf` | L801–L815（调用在 L811–812） |

`RespHello` 在接收 `InitHello` 的分支里生成（L793–L799），**不存储**。
`handle_msg` 的文档注释 L767–768 却写着"if the response is a ResponseHello, store the sealed response
for further retransmission"——注释与代码不符，这很可能就是上一版把三个阶段都建成独立定时器的原因。
论文把这个不一致写进了正文（§III-D），因为它是可核查的，而且解释了错误从哪来。

### 1.2 模型如何改（`data/sim_v3.py`）

- 消息机从"三阶段、各带定时器"改为**两相位**：
  - 相位 A：`InitHello` 发送并入队 → 被送达则应答 `RespHello`（同刻、零延迟）；`RespHello` 丢失则
    **下一次 `InitHello`** 恢复，且**不重置** `InitHello` 的退避索引（定时器是在发 `InitHello` 时上弦的）；
  - 相位 B：收到 `RespHello` 后立刻发 `InitConf`，因存储动作把 `tx_count` 归零，退避从 `n=0` 重启。
- 旧读法**没有删掉**，而是保留为 `semantics="perstage"` 对照臂；`epoch`（把一次握手当三条报文共享
  一个单调退避）作为第二对照臂。三条读法在同一脚本、同一网格、同一种子上跑。

### 1.3 如何被检查（review 要求的"每类丢失位置的实现轨迹对照测试"）

新增 `data/test_semantics.py`：把信道换成脚本化的投递序列，驱动**同一条代码路径**，逐丢失位置断言：

| 不变量 | 内容 |
| --- | --- |
| A1 | 不会连续发两次 `RespHello`（恢复必须经过 `InitHello`） |
| A2 | 每个 `RespHello` 与其触发它的 `InitHello` 同时刻 |
| A3 | 首个 `InitConf` 之后不再出现 `InitHello` |
| A4 | 首个 `InitConf` 的重传间隔在 `[0.25,0.5)` s（即使第一相位吃掉大半个窗口） |
| A5 | 丢失应答不重置索引：第二个 `InitHello` 间隔落在 `n=1` 档 `[0.5,1.0)` |

7 个脚本覆盖：无丢失、首个 `InitHello` 丢失、首个/连续 `RespHello` 丢失、首个/连续 `InitConf` 丢失、
长第一相位、混合。**负对照**用 `semantics="perstage"` 重跑同一组：3 个脚本各违反 A1、A2——
测试有分辨力，不是装饰。判据是上述两个调用点，不是运行 Rust；论文 §VI-A 明写这一点。

### 1.4 结论如何变

§VI-C 整节重写，标题从"Independent Loss Cannot Reach the Fail-Closed Path"改为
"Where Packet Loss Does and Does Not Reach"。摘要、贡献 2、§III-D、结论、Limitations 同步。

---

## 2. "零观测"被升级成"不可达"（review §III-2）→ 已修

- 删除"cannot reach""unreachable""structural rather than numerical"三处措辞，
  改为"本次样本未观察到；率为 k/n；单侧上界 x%"。
- 表格里零计数一律打印为 `0/29,000` 并附上界（0.013%/周期），不打印 `0.00%`。
- 明写概率论事实：窗口内重传次数有限时，`p>0` 下全丢的概率为正；样本观察不到不等于不可能。

---

## 3. "只有 κ 无界"与冻结场景矛盾（review §III-3）→ 已修

- §II-C 改写：**keypair 年龄无条件有界；OSK 年龄与 κ 同值，二者都只由运行中的守护进程约束**；
  两端同时停止时两者一起无界。明确写出"上一版说只有 κ 无界，是把定时器当成了不依赖进程的东西"。
- P2 评分改为三档：两端运行（κ 被重置）/ 一端运行（存活端擦除，这是断流而不是维持新鲜度）/
  两端停止（κ 无界）。删掉"至少一端运行即可使 κ 有界"。
- Table I 的 P2 行、结论、契约小节措辞同步（契约原本就写"answer is both"，现在与 §III-F 一致）。

---

## 4. `wg set` 的异步性（review §III-4）→ 已修（部分靠收缩，部分靠新实验脚本）

- §III-C 从"唯一残留路径是写入失败"改为**三条路径**：(i) 非零退出（有 `error!`、不重试）；
  (ii) 两次写入重叠、代码里没有串行化（`app_server.rs` L628–653：spawn 后把子进程交给脱离线程等待，
  主循环不等）；(iii) 成功记录是子进程退出后的 `debug!`，日志顺序 ≠ 写入顺序。
- 明说 (ii) 的窗口宽度**本文没有测量**，模型把写入当作"原子且有序"，这是 §VI-A 的假设之一，
  而 E4 已经从另一个方向证伪了原子性。
- 新增 `experiments/e5_wgset_order.sh`（**未运行**）测 (ii)：背靠背写 A、B 再读回，统计"旧值获胜"次数；
  判定与禁令写进 `TESTING.md` §5。论文在 Table IX 后明写"第五个脚本在树上、未运行、
  本文没有结论依赖它"。

---

## 5. E4 只能支持"一次试验多耗时 5.09 s"（review §III-5）→ 已修

- §VII-G 的 E4 段改写：只报告"该次窗口内写入比基线多一个重传间隔（6.50 s vs 1.41 s），
  全部试验结束后隧道恢复"。
- **撤回**"no half-open state""no silent AEAD failure""one retry interval and nothing else"，
  并说明为什么：每个偏移只跑一次、只观察单侧 `latest-handshakes` 与结束时的 ping，
  未记录双端 keypair、半开状态或 AEAD 错误。
- Table IX 的 E4"Measured"列改为"one trial per offset … half-open and AEAD failure not observed for"。
- `TESTING.md` 增补若要支持更强结论所需的重复、方向、双端观测与抓包清单。

---

## 6. 统计区间与敏感性设计（review §III-6）→ 已修

- **聚类区间**：所有擦除率改为 **run 级 cluster bootstrap**（1000 次重采样，百分位 95%），
  因为同一小时内的 refresh cycle 共享一次信道实现。表格、正文、图 1(b) 的阴影带都用它；
  图注明说"pointwise Wilson 会太窄，这正是第三轮指出的错误"。
- **突发长度真扫了**：新增 `data/sim_v3.py --burst-scan`，β ∈ {1,2,5,10,20,40,80} s × p ∈ {10,20,30}%，
  产出 Table VIII。30% 档：0 / 0 / 0.003 / 0.235 / 2.3 / 7.8 / 13.5%。
  删掉"near-step function of burst length"——它原本只是对一个 β 值的断言。
- **"每几秒突发一次"是错的**：改为给出信道算术——p=0.3、β=10 s 时平均 UP = 23.3 s、周期 33.3 s，
  "每半分钟一个洞，每个洞 10 s"。
- **不单调**：50% 档突发臂（1.1%）低于独立臂（3.3%），因为 10 s 的好窗口足够跑完一次握手。
  论文写出这一点，并说明"相关 ≠ 更糟，它是第二个参数"。
- **场景 B 的定性**：新增一段，明确小时数是**条件情景结果**（崩溃率、log-normal 停机、初始相位、
  单对 peer、5% 基线丢包都是输入），不是部署预期。

---

## 7. P4/P5 的汇总评分（review §III-7）→ 已修

- P4 从"E only"改为"no; E conditional"，并按 **E / Q / M 三个维度**分述：
  E 只有在配 `outfile` 时存在、且只报告"转移"不回答"现在多老"；Q 缺失；M 缺失；
  默认 verbosity 连 E 也被压掉。
- P5 从"no"改为"no; externally detectable"：内置报告无、外部查询可判"全零 vs 非零"、
  持续监控可由脚本实现——三件事分开说，不再把"没有内置接口"与"外部完全不可检测"合并。
- Table I 两行同步改写。

---

## 8. 次要问题（review §IV 1–8）→ 已修

| # | 问题 | 处理 |
| --- | --- | --- |
| 1 | 文档版本漂移（main.tex "两项实验"、E4 写成开放、REPRO "No testbed"、TESTING 标题过期） | 全部更新：main.tex 改为"四个实验"，E4 不再是开放项；REPRO §8/§11 重写；TESTING 标题与状态改为 v8（E1–E4 已跑、E5 待跑） |
| 2 | `claim_evidence.csv` 的 C2 gap 仍称 E3/E4 未执行 | 重写 C2 的 statement / verification / gap_note：四实验已跑、E4 只支持单次试验、三条 wg set 路径未测 |
| 3 | `lean/Combiner.lean` 头注释仍称 C1 是 IND-CCA；`proverif/gen_model.py` 称组合器已由 Lean 验证 | 两处都改为"论文的 C1 是负结果；Lean 只检查算术"，与正文一致 |
| 4 | 摘要"四个实验均未产生日志"不准 | 改为"E2/E3 的两个 daemon 在默认 verbosity 下没有写日志"（E1/E4 没有 daemon） |
| 5 | 原始实验材料有限 | 无法在本轮补：`TESTING.md` 与 REPRO §11 明写现有材料是汇总日志，补测清单已列出 |
| 6 | 字节复现声明需限定 | §VI-F 与 REPRO §2 明写：CSV 字节一致，summary JSON 含 `elapsed_s` 故非字节一致 |
| 7 | 表达重复（组合器/Lean/ProVerif 边界反复出现） | 未做结构搬家（见 §10），但压缩了重复段（证据边界、Limitations、结论各留一处最完整的表述） |
| 8 | 排版警告（underfull、字体替换） | 0 overfull、0 未解析引用；77 条 underfull 来自不可断词的长标识符，REPRO §9 记录其来源与取舍（宁可松行不溢出）；`OT1/ptm/m/scit` 是 IEEEtran 的 small-caps italic 回退，正文无字形变化 |

---

## 9. 数字变化对照（v4 → v5）

| 量 | v4（评审对象） | v5（本轮） |
| --- | --- | --- |
| 30% 丢包、独立、源语义的擦除数 | 0 / 29,000（称"不可达"） | **11 / 28,994 = 0.038%**，聚类区间 [0.017, 0.062]% |
| 同上，逐消息读法（错） | 0 / 29,000 | 0 / 29,000（上界 0.013%） |
| 同上，逐尝试读法（错） | 202 / 28,624 = 0.706% | 199 / 28,600 = 0.696% |
| 同上，10 s 突发 | 67 / 28,549 = 0.235% | 67 / 28,549 = 0.235%（不变） |
| 同上，80 s 突发 | —（未扫） | **13.5%**（新增扫描） |
| 静默窗口 W：均值 / p95 / 最大 | 0.80 / 2.9 / 48.9 s | **1.55 / 6.2 / 60.0 s** |
| 单端崩溃 1.00 h⁻¹：停机 / 不一致 | 2.38 h / 0.94 h | **2.30 h / 0.92 h** |
| 双端停止 1.00 h⁻¹：κ>180 s / 最长 OSK 年龄 | 2.70 h / 6,314 s | **2.74 h / 7,381 s** |
| 永久封端口：到擦除 / 擦除到断流 | 62 s / 118.3 s | 61.9 s / 118.1 s |
| 基线 24 h 密钥易手 | 1,438（719 + 719） | 不变 |
| 页数 | 25 | 27 |

变化方向可解释：`RespHello` 丢失要多付一次 `InitHello`，且退避索引不重置，所以窗口变长、
擦除从 0 变成 11；场景 B 的差别来自握手时序的微调，量级不变。

---

## 10. 未完成与需作者确认

1. **结构搬家未做**（review §IV-7 建议把组合器/Lean 与 ProVerif 完整矩阵移入附录）。理由：这会改动
   全部交叉引用与 5 个浮标，收益是"主线更集中"，风险是把已经核对一致的编号体系打乱。若需要，下一轮可做，
   届时 §IV、§V-B、§VIII 会变成附录 A/B/C。
2. **E5 未运行**：需要一台 Linux（同一台即可，不需要 Rosenpass）。脚本与判定标准已在树上。
3. **作者块/基金/AI 披露**仍为匿名占位——需要作者提供。
4. **上游 BLAKE2s 文档 PR** 未提（需要作者账号与许可）。
5. `REPRO.md` §9 记录页数 27 与 underfull 的来源；若课程/期刊有硬页数限制，需要作者决定裁哪一块。

---

## 11. 本轮改动的文件

```
paper/main.tex                         §I-C / §I-D / §II-C / §III-C / §III-D / §III-F / §VI-A..F / §VII-G / §VIII-B / 结论
paper/tables/make_numbers.py           四读法 + 聚类区间 + Table VIII（burst）
paper/tables/tab_sens.tex              (重新生成) 四读法合并表
paper/tables/tab_burst.tex             (新增) 突发长度扫描
paper/tables/tab_delta.tex             (删除) 内容并入 tab_sens
paper/figures/make_figures.py          图 1(b) 改为 run 级聚类带宽；arm 名 stage→src
paper/generated/numbers.tex            (重新生成) 115 个宏
data/sim_v3.py                         两阶段消息机 + perstage/epoch 对照臂 + run 级 bootstrap + 突发扫描 + trace
data/test_semantics.py                 (新增) 轨迹测试 5 不变量 × 7 脚本 + 负对照
data/refresh_v3.csv 等                 (重新生成) 4 臂 × 7 档；burst_v3.csv 新增
experiments/e5_wgset_order.sh          (新增，未运行)
experiments/precheck.sh                verdict 增加 E5
lean/Combiner.lean                     头注释改为"C1 是负结果"
proverif/gen_model.py                  删除"组合器已由 Lean 验证"的表述
claim_evidence.csv                     C2 行重写（statement/verification/gap）
README.md / REPRO.md / TESTING.md / paper.spec.yaml   版本、页数、实验状态、四读法口径
```
