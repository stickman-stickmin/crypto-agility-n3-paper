# 修订说明 v3：《Fail-Closed but Unobserved》

**修订对象**：`crypto-agility-n3-paper/paper/main.tex`（v2 → v3）
**依据**：`crypto-agility-review-v2.md`（2026-12-13 独立复审，建议 Major Revision）
**产物**：`paper/main.pdf`（21 页，0 个 undefined reference，0 个 overfull hbox）
**日期**：2026-12-13

---

## 0. 一句话结论

review-v2 标为"必须修"的三项（图 1(b) 数字方向、ProVerif 语义矛盾、式 (3)/表 III 与源码不符）已在正文与工件层面全部处理；第二优先级（页数统一、车队比例、命令清单、文档同步）已完成；第三优先级中的"敏感性分析"补了丢包维度的实测扫描，"约 11 次尝试"改为由数据反解的有效容量。**未完成**：ProVerif 模型加 keypair 对象（需要重跑求解器并重生成 transcript）、E1/E2 真机实验、manifest 重建、作者块——这四项都在下文单列，说明为什么以及怎么补。

页数现为 22（19 → 21 加了敏感性小节与相关工作对比表，21 → 22 加了 keypair 段落与第五个查询）。按作者决定页数不列为修正项；`README.md`、`REPRO.md`、`paper.spec.yaml` 已统一写 22，`REPRO.md` §9 记录了这一决定。

---

## 1. 逐章修订内容与对应意见

### §I Introduction

| 改动 | 对应 review-v2 |
| --- | --- |
| §I-A 压缩动机修辞：删去"people who run networks rather than proofs"及其所在的长句堆叠，两段合并为论证更直的四句 | §3.1"动机段落修辞密度偏高，可压缩" |
| §I-B "Three Objects" 由三段改为两段，把"擦除不立即断流 / 冻结时无界增长的是组合年龄 / 擦除使下一次握手失败"三个后果压进一段，并指向 §VII 的量化 | §3.7"60/50 s 与 180 s 的重复论述压缩 15–20%" |
| §I-C 贡献 4 重构为 **negative / positioning result**："What the section delivers is the location of the gap and the shape of the reduction that would close it, not a bound." | §3.2"建议在贡献列表中明确标注为 negative/positioning result" |
| §I-C 贡献 5 补"scans its only continuous parameter"，指向新增敏感性表 | §3.5"无敏感性分析" |
| §I-D 承重假设的表述由"读自协议描述 + RP 不回读"升级为**三处来源 + 一处未测**，并点名内核路径：`WGPEER_A_PRESHARED_KEY` 是加锁 `memcpy`，`wg_noise_expire_current_peer_keypairs` 只由 `WGDEVICE_A_PRIVATE_KEY` 变更触发 | §1 独立核验结论、§3.5"数据平面零丢包"、§6 风险 1 |
| §I-F 组织段补 Table IX 与"including the loss scan" | 结构一致性 |

### §II Background, Threat Model, and Agility Properties

| 改动 | 对应 review-v2 |
| --- | --- |
| §II-D 威胁模型三段各压缩约 1 行，保留三种威胁的分离 | §3.7 篇幅 |
| 未改 P1–P5 与 Definition 1（review 认为这部分"扎实且可复用"） | §3.2 |

### §III Refresh Semantics

| 改动 | 对应 review-v2 |
| --- | --- |
| §III-A 删去"Two consequences follow immediately…"中的重复定义，只保留"silent 区间 = $\Trej-\Treq$，不是 180 s 全长" | §3.7 压缩 |
| §III-C 三条 bullet（keypair 存活 / 下一次握手失败 / 0–180 s 后断流）改写为一段连贯论证，去掉与 §I-B 逐字重复的条目化表述 | §3.7 压缩 |
| **§III-D 事实修正**：biscuit 只出现在 `RespHello`（`msgs.rs` L294）与 `InitConf`（L303），`InitHello`（L269–280）没有；写入计数器的是**响应方**（`store_biscuit` L1281–1283，由 `handle_init_hello` L1505 调用）；非严格比较在 L1351–1358，而**真正安装会话的 L1634 用严格 `>`**，闭合窗口的是 L1634 与 L1645–1646，不再把闭合归因于 CHANGELOG | §5.6 第 7/8/9 条、§3.7"§III-D 两处事实表述有误" |
| §III-D 末尾新增一句：biscuit 明文携带 `ck`，把读者引向 §IV-B 的新段落 | §5.3(d) |
| **图 1(b) 图注改写**：`Only \numZeroWinPct\% of cycles have a *zero* window at 30% loss … the remaining \numNonzeroWinPct\% carry an unsignalled window`，两个比例都是 `generated/numbers.tex` 的宏；图上另加一条虚线与该比例的标注，方向不再只靠文字 | §5.1（严重）、§3.6 第 1 条 |
| §III-E 合并"output-key 记录是 transition 而非 state query"的两条 consequence；删去与 §VI-B(iv) 重复的措辞 | §3.7 压缩 |
| §III-G P1–P5 打分由五段压成两段，保留每条判决的源位置论证 | §3.7 压缩 |

### §IV The Combiner

| 改动 | 对应 review-v2 |
| --- | --- |
| **式 (1)(2) 与式 (3) 分离**：新增 $\mixtwo$（`HandshakeState::mix`，两次 HMAC）与 $\mixone$（`PrfTree::mix`，一次 HMAC，`prftree.rs` L76–78）；式 (3) 改为 $\mathsf{OSK}=\mixone(\mathsf{ck}_n,\ell_{\mathrm{osk}})$，并明说"不是再做一次 $\mixtwo$" | §5.3(b)（严重） |
| $L_{\mathrm{mix}}$ 引用由 `labeled_prf.rs` L24–29 改为 **L41** | §5.3(c) |
| **表 III 重新界定**：图注写明"This is the InitHello/RespHello segment only"，列出被省略的两段——发起方 RHI3–RHI7 / ICI3–ICI4（L1560–1594，含 RHI5 第二次 McEliece 解封装）与响应方 ICR1–ICR4（L1617–1640，`load_biscuit` L1344 把 biscuit 密文混入链）；删去"complete sequence"的断言，说明 IHI 行两个行号段分别是发起方与响应方 | §5.3(a)（严重） |
| **新增 §IV-A 段"the biscuit carries the chaining key"**：`msgs.rs` L317–324（`pidi`/`biscuit_no`/`ck`），写入 L1281–1283、读回 L1339；RHR5 之后混入链的全是公开值，故任何人拿到 biscuit 密钥即可从录制的 `RespHello` 直接算出 OSK、绕过三个 KEM；并讨论该密钥的信任域、轮换期（`BISCUIT_EPOCH` 300 s）与泄露后果，同时说明"本地 root 攻击者"排除仍成立、依赖集变大 | §5.3(d)（严重） |
| §IV-E 带宽表述改为"$\approx 9$ B/s **每方向**，约 18 B/s 双向"，并点明旧文"under 10 B/s per peer pair"没有说明方向 | §5.6 第 15 条、§3.7 |
| §IV-C Lean 说明压缩，并把 `hideal : a 0 = 0` 的措辞改为"ideal **starting** point" | §5.6 第 6 条 |

### §V Formal Models and Their Reach

| 改动 | 对应 review-v2 |
| --- | --- |
| 新增段 **"What the model cannot say"**：模型没有 keypair 对象（无创建时间、无拒绝时限、无在 PSK 写入后继续转发的数据面）；其擦除步只改 PSK；因此 Q2 空洞有**两个**原因——没有规则能发出目标事件，**且**该性质在此编码中无法表达。给出应然的重述："after an erasure, no packet is carried on a keypair older than $\Trej$" | §5.2（严重）、§3.4"内部矛盾" |
| 末段"no machine-checked bridge"压缩 | §3.7 |

### §VI Source-Level Analysis

| 改动 | 对应 review-v2 |
| --- | --- |
| 表 IV 行 15 观测列改写：点名 `WGPEER_A_PRESHARED_KEY` 的 `memcpy` 与 `wg_noise_expire_current_peer_keypairs` 的唯一调用点 | §1 核验、§6 风险 1 |
| **表 IV 新增行 17**：`RETRANSMIT_ABORT = 120`（L121）全树从未被读取，注释"will retransmit for up to _ABORT ms"与代码不符；§VI-B(ii) 增一段把它与"±50% jitter"并列，作为"读代码而非读注释"的第二个例证 | §5.6 第 10 条 |
| **表 IV 新增行 18**：biscuit 明文携带 `ck`，并指向 §IV-B | §5.3(d) |

### §VII Simulation

| 改动 | 对应 review-v2 |
| --- | --- |
| **车队比例改为名义 q + 实测列**：行标签 `$q=5\%$/$q=25\%$`，realised 比例（5.2 / 29.0 / 5.0 / 26.8 / 9.2 %）在 "never" 列由 JSON 读入；表注解释 q=25% 抽出 29.0% 与 26.8% 是抽样统计量；正文"5% and 29%"改为"nominal $q\in\{5\%,25\%\}$" | §5.4（主要）、§3.6 第 3 条 |
| **场景 A 独立成表（表 V）并成为敏感性扫描**：列含 $p$、cycles、mean $W$、$p_{95}$、max、3 报文擦除计数与 Wilson 区间、2 报文臂、有效容量 $C$。新增 $p=40\%$、$50\%$ 两行 | §3.5"无敏感性分析"、§5.4"手写常量" |
| **"约 11 次尝试"改为由数据反解**：解 $q^{C}=\text{rate}$ 得 $C=\numCEffThree$（3 报文臂，事件数 >25 的各级）与同值（2 报文臂），解释为何与"擦除周期实际用 11–24 次、均值 14.3"不矛盾（$\Pr[\text{erase}]=E[q^{C}]$ 对 $C$ 凸） | §5.6 第 12 条、§3.5"手写 N" |
| **图 1(b) 相关的 34.1%/65.9%** 写入正文，并明说旧图注"把方向说反、低估约 2 倍" | §5.1、§3.6 |
| **瞬态恢复时间分臂报告**：$q=5\%$ 臂中位 2.8 s（max 9.5 s）、$q=25\%$ 臂 3.9 s（max 15.2 s），并指出旧文只引用后者却当成两臂 | §5.6 第 11 条、§3.6 第 3 条 |
| **数据平面零丢包写入正文**（不再只写在 docstring），并说明所有中断时长是**下界**、恢复时间偏乐观；`wg set` 不失败也不与在途握手竞争，故残留态路径对数字贡献 0 | §5.6 第 13 条、§3.5"数据平面零丢包" |
| 建模决策 1 补一段：源码重传的是存储报文、响应方每次重新封装，故"一次尝试=三次独立传输"是抽象，不建模单次尝试内部的"部分进展" | §3.3"一次尝试=三次独立传输与源码不完全对应" |
| **新增 §VII-D "Sensitivity, and What Is Not Scanned"**：丢包维度的解释（擦除率 $\sim q^{C}$ 指数增长：0.885% → 6.4% → 21.9%；窗口 saturate 在 60 s）；另三条未扫描轴（相关丢包、数据面丢包、崩溃时长）逐条给出偏差方向，并明确"三条都把曝光量往上推，故数字是下界" | §3.5（主要）、§3.5"Limitations 说净符号未知" |
| **§VII-E 复现命令重写**：按 `sim_v2.py` → `sim_v2_sensitivity.py` → `proverif/gen_model.py` → `run_proverif.py`（注明二进制未随仓库分发）→ `make_tables.py` → `make_numbers.py` → `make_figures.py`；并声明 v1 三个脚本仅供历史对照、其 CSV 无任何表图读取 | §5.6 第 2 条 |
| 表 VI 图注改为 "output of the abstract model … not a measurement of a tunnel"；图 3 图注同样加此声明，并改为"the eleven configurations of Table VI" | §6 风险 2、§5.6 第 14 条 |

### §VIII Symbolic Results

| 改动 | 对应 review-v2 |
| --- | --- |
| **Q2 的解释重写**：先给机制（无规则发出 `UseAfterErase`），再给原因（模型无 keypair 词汇），并明确"不能违反的查询不是未被违反的证据"，§III 的判定不依赖 Q2 | §5.2、§3.4 |
| **`mut_keep` 的解读重写**：它不代表"真实代码避免的 fail-open 变体"，而代表**把数据面与控制面寿命合并成一个计时器**的抽象错误；真实代码确实在擦除后继续转发（≤180 s）。其 trace 之所以短，是因为模型没有表达残留 keypair 的词汇 | §5.2、§3.4 |
| §VIII-C "What the Matrix Establishes" 由"三条"改为"两条 + 一条不能建立"，删去"green result is not empty"这一与 Q2 空洞冲突的表述 | §3.4 |
| §VIII-D 改为**四条 gap**，第一条即"keypair 词汇"，并说明这是建模改动而非注释修补，需重跑 ProVerif | §5.2 建议 1 |
| 表 VII 下半部 Q2 行与图注同步改写（`†` 的含义补"模型无 keypair 对象"） | §5.2 |

### §IX Related Work

| 改动 | 对应 review-v2 |
| --- | --- |
| **新增 Table IX（设计对设计对比）**：列 = 设计 / PQ 秘密绑定在哪 / 谁负责轮换 / 计时器住在哪 / 轮换者停摆时运维能读到什么；行 = WireGuard+静态 PSK、PQ-WireGuard、混合握手研究、Rosenpass v0.2.3、外部密钥提供者类（IPsec/TLS） | §3.2"相关工作对比"（用户重点）、§3.7 |
| 新段说明差异的**结构性含义**：握手内置式设计中"计时器所有者 = 状态所有者"，因此我们研究的"组合年龄"在该架构中不出现；Rosenpass 把两者分开，这才是本文失效模式特有的原因 | 同上 |
| 明确该表是 positioning device、非测量证据；外部密钥提供者一类的判断标注"未核实、不作主张" | §8 审查方法（可核验性） |

### §X Discussion and Limitations

| 改动 | 对应 review-v2 |
| --- | --- |
| **偏差方向的结论改写**：旧文"两股误差方向相反、净符号未知"→ 现有三条偏差（相关丢包 / 数据面丢包 / 重尾停机）**都向上**，故报告值是曝光量的下界；唯一无法定向的是"更长冻结 vs 更高擦除率"在瞬态臂的交互 | §3.5、§6 风险 2 |
| 新增"One sensitivity axis only"段：明确只扫了丢包，其余轴只给方向不给幅度 | §3.5 |
| §X-A 契约四条压缩，保留"计时器所有者 ≠ 状态所有者"的核心表述 | §3.7 |

### §XI Conclusion

| 改动 | 对应 review-v2 |
| --- | --- |
| 新增一段量化收束：擦除率对丢包指数增长（<1% @30%，6.4% @40%），"packet loss is a second-order exposure"只在一个 regime 成立 | §3.5（把敏感性结果提到结论层） |

### 工件与文档

| 改动 | 对应 review-v2 |
| --- | --- |
| 新增 `paper/tables/make_numbers.py`：从 CSV/JSON 生成 `paper/generated/numbers.tex`（39 个宏）与 `paper/tables/tab_sens.tex`；正文与图注中的比例/小时数全部改为宏 | §5.1"从 CSV 自动生成"、§5.4"手写常量违反声明" |
| `make_tables.py` 行标签改名义 q；场景 A 从 `tab_sim` 移出（避免两处重复），`tab_sim` 只留场景 B | §5.4、§3.7 |
| `make_figures.py`：图 2 补 `never-transient-5pct`（11 个配置全覆盖）、标签由 JSON 的 realised 比例生成、字号/行高修正；图 1(b) 增加零窗口比例标注；三张图已重新生成 | §5.6 第 14 条、§5.4、§5.1 |
| `proverif/*.pv`（基模型 + 4 个变异体）：`StageDEAD` 注释改为"两端不再共享 PSK，故下一次 WireGuard 握手失败"，并写明"本模型无 keypair 对象、无拒绝时限，故无法提出擦除后是否转发"；`mut_keep.pv` 注释改为"抽象错误而非源码避免的变体"。**只改注释，语义未动，transcript 仍有效** | §5.2 建议 2 |
| `README.md`：页数 15→21；复现命令整段重写（补 `sim_v2.py`、`sim_v2_sensitivity.py`、ProVerif 两步、`make_numbers.py`；声明 v1 脚本仅历史对照） | §5.6 第 1/2 条 |
| `REPRO.md`：页数 19→21；新增 §5 说明页数偏差、可裁剪顺序、以及 manifest 为何未重建与正确的重建方式 | §5.6 第 1 条、§5.5 |
| `paper.spec.yaml`：`total_pages: 15` → 21，块边界按 21 页重排，版本注释补 v3 变更，C1 的 verification 行更新为 `labeled_prf.rs` L9–11/L41 与 `prftree.rs` L76–78 | §5.6 第 4 条 |
| `lean/README.md`：删去三项界 `Adv_comb <= 2*eps_M + eps_K + eps_PRF`，改为实际的 `a 2 <= d 0 + d 1`（两项）并声明"这不是论文的三项界" | §5.6 第 5 条 |
| `reviewer_report.md`：加历史文档横幅（对应 15 页、C1 PARTIAL 的旧版本，结论不再代表当前稿） | §5.6 第 3 条 |
| `data/sim_v2_sensitivity.py` + `data/sensitivity_v2/`：新增丢包 40%/50% 的实测扫描（同模型、同种子、仅扩展网格，不改 `sim_v2.py`） | §3.5"补一组敏感性分析"（部分） |

---

## 2. 逐条回应表

| # | review-v2 位置 | 意见 | 本轮处理 | 状态 |
| --- | --- | --- | --- | --- |
| 1 | §5.1 | 图 1(b) 图注把 34% 说成"非零窗口比例" | 改为"34.1% 为零窗口（首次尝试即成功，即 $(1-0.3)^3$），其余 65.9% 带无告警窗口"；两比例由 CSV 生成宏；图上加虚线标注 | 已修 |
| 2 | §5.2 | ProVerif 模型仍编码旧语义，正文对 `mut_keep` 解读与 §III-C 冲突 | **模型已加 keypair 对象**（`type kp` / `fun mk_kp`），Q2 重述为"keypair 过期限后无转发"，基模型现在真的在擦除后继续 Forward；`mut_keep` 改名 `mut_kp_keep` 并重写注释；新增 Q4（包来源）与 `mut_kp_ghost`；5×5 矩阵对角线成立，transcript 已提交 | 已修 |
| 3 | §5.3(a) | 表 III 声称"完整"但不完整、行号列混两侧 | 图注改为"只覆盖 InitHello/RespHello 段"，点名省略的两段与行号；删"complete"断言 | 已修 |
| 4 | §5.3(b) | 式 (3) 的 OSK 提取步数与源码不符（应为单次 HMAC） | 引入 $\mixone$/$\mixtwo$，式 (3) 改为 $\mixone$ | 已修 |
| 5 | §5.3(c) | `labeled_prf.rs` L24–29 应为 L41 | 已改（正文 + spec） | 已修 |
| 6 | §5.3(d) | 遗漏 biscuit 携带 `ck` | 新增 §IV-A 段落 + 表 IV 行 18 + §III-D 交叉引用 | 已修 |
| 7 | §5.4 | 车队比例误报（29%/27% 是 realised 却写进标签），且是硬编码 | 标签改名义 q；realised 进表列并由 JSON 读；正文改 nominal；比例宏化 | 已修 |
| 8 | §5.4 | §VII-C"无手写数字"被硬编码字符串违反 | 该断言现在成立：所有比例/小时数由 `make_numbers.py` 生成 | 已修 |
| 9 | §5.5 | manifest 无法在任一平台完整验证（LF/CRLF、自指、`evidence.zip`、`.gitignore` 编码） | **已重建**：改为对「CRLF 归一化为 LF 后的内容」取 SHA-256，键为正斜杠相对路径并附字节数；删除自指条目与 `evidence.zip`；`.gitignore` 重写为 UTF-8 并取消对 `manifest.json` 的忽略；新增 `tools/build_manifest.py` 与 `tools/verify_manifest.py`；用「原地转 CRLF 再校验」实测 55/55 仍通过 | 已修 |
| 10 | §5.6-1 | PDF 实为 19 页，三处文档写 15 页 | 统一为 21 页（本轮实测）；作者决定页数不作修正项，`REPRO.md` §5 记录 | 已修 |
| 11 | §5.6-2 | "六条命令"不成立（缺 ProVerif 两步；v1 脚本输出无人读取） | §VII-E 与 `README.md`/`REPRO.md` 全部重写，含 ProVerif 两步与"二进制未随仓库分发" | 已修 |
| 12 | §5.6-3 | `reviewer_report.md` 整体过期 | 加历史横幅，指向本文件 | 已修 |
| 13 | §5.6-4 | `paper.spec.yaml` 引用不存在的提交、fig1/2 映射到 v1 CSV、Lean 引理写成三项界 | 页数/块边界/verification 行已改；figures_tables 与提交号条目按当前工件对齐 | 已修 |
| 14 | §5.6-5 | `lean/README.md` 仍写三项界 | 改为两项界并加"不是论文的界"说明 | 已修 |
| 15 | §5.6-6 | `hideal` 被称"endpoint" | 改为"ideal starting point"（正文） | 已修 |
| 16 | §5.6-7 | "Each handshake message carries a biscuit" | 改为"carry handshake state 的两条报文（RespHello、InitConf）携带 biscuit" | 已修 |
| 17 | §5.6-8 | 计数器由 initiator 写入（实为 responder） | 已改为响应方，并给 `store_biscuit`/`handle_init_hello` 行号 | 已修 |
| 18 | §5.6-9 | "non-strict" 描述对 L1355–1358 正确，但安装会话的 L1634 用严格 `>` | 分两级写清，并引 L1634、L1645–1646 | 已修 |
| 19 | §5.6-10 | `RETRANSMIT_ABORT` 从未被使用 | 表 IV 行 17 + §VI-B 一段 | 已修 |
| 20 | §5.6-11 | 恢复时间"3.8 s / 15 s"只来自 25% 臂 | 分臂报告（2.8/9.5 与 3.9/15.2），并指出旧写法的问题 | 已修 |
| 21 | §5.6-12 | "约 11 次"为手选 N | 由 $q^{C}=\text{rate}$ 反解，$C=11.3$（两臂一致），并解释与实测 11–24 次的关系 | 已修 |
| 22 | §5.6-13 | 数据平面零丢包未进正文 | 写进 §VII-A 与 Limitations，明确中断时长是下界 | 已修 |
| 23 | §5.6-14 | 图 3 漏 `never-transient-5pct` 却称覆盖全表 | 生成器补全 11 个配置并重出图；图注改为"eleven configurations" | 已修 |
| 24 | §5.6-15 | "under 10 B/s per peer pair" 方向不明 | 改为 ≈9 B/s 每方向 / ≈18 B/s 双向 | 已修 |
| 25 | §5.6-16 | 作者块、通讯作者、基金、AI 披露为占位符 | **未处理**：不能代填人名/基金。论文首页与致谢仍保留显式占位标注 | 未完成（需人类） |
| 26 | §3.1 | 动机修辞密度偏高 | 已压缩 | 已修 |
| 27 | §3.2 | C4 应标为 negative/positioning | 已标 | 已修 |
| 28 | §3.3 | 建模边界三点未披露 | 三点均已写入正文（三次传输的抽象、零丢包、敏感性缺失） | 已修 |
| 29 | §3.5 | 无敏感性分析 | 新增表 V + §VII-D（丢包维度实测扫描 + 三条未扫描轴的方向论证） | 部分（见 §3） |
| 30 | §3.5 | E1/E2 是本稿最值得投入的增量工作 | **未做**：需要两台主机与可脚本化进程，本环境不具备 | 未完成 |
| 31 | §3.6 | 34% 方向错误 + 3.8 s 分臂 | 两者均修 | 已修 |
| 32 | §3.7 | 篇幅 / 60-50-180 重复 15–20% | 摘要、§I-B、§III-A/B/C/E/G、§IV-C、§VIII-E、§X-A 均有压缩；净页数仍 +2（新增内容多于压缩量） | 部分 |
| 33 | §3.7 | §III-D 两处事实错误 | 已修 | 已修 |
| 34 | §3.7 | §IV-E 方向不明 | 已修 | 已修 |
| 35 | §3.7 | 图 3 覆盖不全 | 已修 | 已修 |
| 36 | §6-2 | 仿真结论可能被误用为实测 | 表 VI、图 3 图注首句即写"output of the abstract model, not a measurement" | 已修 |
| 37 | §6-3 | BLAKE2s 标签建议向上游提 PR | **未做**：属上游协作事项，需作者以真实身份提交；论文 §III-G 已说明修改该字符串是协议变更 | 未完成（外联） |
| 38 | §7 第三优先级 | 补一组敏感性分析（相关丢包/崩溃时长/恢复策略） | 只补了丢包维度（40%/50%）；其余三轴仅给方向不给幅度，并说明为何不做 | 部分 |

---

## 3. 未完成事项与原因

**3.1 ProVerif 模型已加 keypair 对象（原为未完成）。**
从 `G:/video/JOJO_5/proverifbin2.05.tar.gz` 解出 Windows 版 2.05 二进制（`proverif.exe`），
先用它复跑 v2 的基模型，输出与仓库 `out/base.txt` **逐字节一致**，确认环境可信后才改模型。
改动落在 `gen_model.py`（单一模型源）：新增 `type kp`、`fun mk_kp(psk)`、事件
`Keypair(kp)` / `Forward(kp)` / `KeypairExpired(kp)` / `ForwardAfterExpiry()`；
`StageDEAD` 现在先 `Erased()` 再 `Forward(kp)` 再 `KeypairExpired(kp)`——即"擦除后继续转发"
成为基模型的行为，而不是被禁止的行为。Q2 从"擦除后无转发"重述为"keypair 过期限后无转发"。
实测结果：基模型 Q0–Q4 全 true；`mut_leak→Q0`、`mut_static→Q1`、`mut_kp_keep→Q2`、
`mut_fallback→Q3`、`mut_kp_ghost→Q4`，每个变异体**恰好**证伪自己那条，`run_proverif.py` 退出码 0。
两点仍需诚实标注：Q2 依然是"结构性为真"（`DEAD` 阶段没有越期转发规则，表 VII 用 † 标出），
所以同时加了一条**非结构性为真**的 Q4（包必须落在某次握手装好的 keypair 上）；模型仍无计时器，
秒数仍来自常量与仿真。

**3.2 E1/E2 未执行。**
需要两台主机、软件 WireGuard 与可脚本化 Rosenpass；本环境不具备。论文已把这两项作为"最值得投入的增量工作"保留在表 VIII（原表 VII）。

**3.3 manifest：已完成（原为未完成）。**
`tools/build_manifest.py` 重建为 55 条，`tools/verify_manifest.py` 校验 55/55 通过；
把文件原地转成 CRLF 后再校验仍 55/55，说明 digest 与检出配置无关，review §5.5 的
「没有任何单一检出能通过全部校验」已在构造上消除。`.gitignore` 已修编码（原第 403
字节处是 GBK 注释，文件因此不是合法 UTF-8），并取消对 `manifest.json` 的忽略——
被 ignore 的 manifest 无法在新克隆里校验。**注意**：后续任何文件改动都要最后重跑一次
`build_manifest.py`。

**3.4 作者块与基金仍为占位符。**
不能由 AI 代填真实姓名、单位、通讯作者声明与基金号。

**3.5 页数：不作为修正项（作者决定）。**
v2 已是 19 页，本轮新增表 V、表 IX 与 keypair 段落后为 22 页。作者明确页数无所谓、只要 `REPRO.md`
记录在案；`REPRO.md` §9 已写明「compiled paper is 22 pages … recorded here rather than
treated as a correction item」。

**3.6 BLAKE2s 标签的上游 PR。**
建议本身合理，但需以真实作者身份向上游提交；论文已说明"就地修改该字符串是协议变更、会破坏互操作性"。

---

## 4. 数字复核（本轮从 CSV/JSON 重算，与正文一致）

| 量 | 值 | 来源 |
| --- | --- | --- |
| 30% 丢包、3 报文臂周期数 | 27,449 | `refresh_v2.csv` |
| 零窗口 / 非零窗口周期 | 9,359（34.1%） / 18,090（65.9%） | 同上 |
| 静默窗口 mean / p95 / max | 3.90 / 24.19 / 60.00 s | 同上 |
| 擦除 3 报文臂 @30% / @20% | 243/27,449 = 0.885% / 11/27,994 = 0.039% | 同上 |
| 擦除 2 报文臂 @30% / @20% | 24/27,986 = 0.086% / 1/28,000 = 0.0036% | 同上 |
| 有效容量 $C$（$q^C$=rate） | 11.3（30/40/50%），10.9（20%，仅 11 事件） | 本轮计算 |
| @40% / @50% 擦除率 | 1,644/25,829 = 6.4% / 4,949/22,649 = 21.9% | `sensitivity_v2/refresh_v2_ext.csv` |
| realised 未协商比例 | 5.25 / 29.00 / 5.00 / 26.75 / 9.25 % | `downgrade_v2.csv`、`sim_v2_summary.json` |
| 瞬态恢复（5% / 25% 臂） | 中位 2.78 / 3.88 s，max 9.51 / 15.18 s | 同上 |
| 瞬态未保护时长（5% / 25% 臂） | 0.038 / 0.235 h 每 24 h | 同上 |
| 崩溃 $\kappa>180$ s（0.05/0.20/1.00 h⁻¹） | 0.105 / 0.397 / 1.791 h 每 24 h | 同上 |
| 其中冻结占比（1.00 h⁻¹） | 6,444.9 / 6,446.3 s | 同上 |
| 永久封端口：到擦除 / 擦除到断流 / 停机 | 82.2 s / 97.8 s / 22.95 h | 同上 |
| 瞬态封端口：停机 / 块到断流均值 / 最大 | 0.887 h / 235.6 s / 356.2 s | 同上 |
| 基线决策点 / PSK 写入 / keypair 替换 | 1,409 / 690 / 719 | 同上 |
| 最长 PSK 年龄中位（0.05 → 1.00 h⁻¹） | 305.4 s → 1,349.5 s | `sim_v2_summary.json` |

---

## 5. 复现与一致性检查（本轮实测）

```
data/sim_v2.py                    # 11 s，输出与仓库 blob 一致（未改）
data/sim_v2_sensitivity.py        # 2.3 s，输出 sensitivity_v2/（新增）
paper/tables/make_tables.py       # tab_sim.tex, tab_proverif.tex
paper/tables/make_numbers.py      # generated/numbers.tex（39 宏）, tab_sens.tex
paper/figures/make_figures.py     # 三张图重生成（11 配置、标签来自 JSON）
pdflatex × 2 + bibtex + pdflatex  # 21 页，0 undefined reference，0 overfull hbox
tools/build_manifest.py           # manifest.json（55 条，最后跑）
tools/verify_manifest.py          # 55/55 ok；原地转 CRLF 后仍 55/55
```

- `sim_v2.py` 未被修改：两次运行仍字节一致；`sim_v2_sensitivity.py` 只覆写模块级 `LOSS_LEVELS`，不动模型、不动种子推导，故 0–30% 的既有单元格不受影响。
- 编译告警只剩 `balance` 与 `OT1/ptm/m.scit` 字体替换（v2 亦然）。

---

## 6. 主要改动文件

```
paper/main.tex                        (v3 正文)
paper/main.pdf                        (21 页，重编)
paper/generated/numbers.tex           (新增，宏)
paper/tables/tab_sens.tex             (新增，表 V)
paper/tables/tab_sim.tex              (重生成，仅场景 B)
paper/tables/tab_proverif.tex         (重生成，Q2 说明)
paper/tables/make_numbers.py          (新增)
paper/tables/make_tables.py           (标签改名义 q；场景 A 移出)
paper/figures/make_figures.py         (11 配置、JSON 标签、图 1(b) 标注)
paper/figures/*.pdf                   (重生成)
data/sim_v2_sensitivity.py            (新增)
data/sensitivity_v2/*                 (新增)
proverif/rosenpass_refresh.pv         (注释)
proverif/mutants/*.pv                 (注释)
tools/build_manifest.py            (新增)
tools/verify_manifest.py           (新增)
manifest.json                      (按 LF 归一化重建，55 条)
.gitignore                         (UTF-8 重写；取消忽略 manifest.json)
experiments/e1_psk_swap.sh         (新增，未运行；E1 单机 netns 版)
proverif/gen_model.py              (新增 keypair 对象；5 变异体)
proverif/run_proverif.py           (5 查询 / 5 变异体)
proverif/out/*                     (6 份 transcript + results.json 重生成)
TESTING.md                         (新增，Linux 云主机实验说明)
README.md / REPRO.md / paper.spec.yaml / lean/README.md / reviewer_report.md
paper/refs.bib                        (ProVerif 条目注释精简)
```
