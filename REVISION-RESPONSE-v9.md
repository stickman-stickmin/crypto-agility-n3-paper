# REVISION-RESPONSE-v9

**评审对象**：`review-TDSC-v8.md`（对 v8 / `6e22fb9` 的外部审查，文件不在仓库内）
**本轮修订**：2026-12-15，目标 IEEE TDSC 双栏，硬上限 20 页、目标 ≤16 页；本稿 **16 页**（正文 + 参考文献），补充材料 `supplement/main.pdf`（Tables S1–S4）。
**采用的取舍**：M1 正文修正 + 脚注；M2 补真实二进制丢包实验 E7；M5 按回退改写表述（不重跑 E1–E3 重复）；M6 方案 B（压缩到 ≤16 页并保留精简附录）。

## 逐条回应

### M1（阻断，技术）：sessionless 状态
**评审正确。** 源码核实：session/handshake 只在进程内存（`protocol.rs` L211–212）；`output_key` 全树仅两处调用（`app_server.rs` L540 `DeleteKey`→随机擦除、L580 `Exchanged`→写 OSK），启动不写 PSK；无 session 时 `PeerPtr::poll` 立即请求发起（L1069–1094），而 `DeleteKey` 只由 session 的 `die_at` 触发，故重启后握手未完成前没有任何擦除定时器。

**处置**：
- `semantics.tex` §III-D 新增 *The sessionless state*：重启 → 无 session/无 `die_at` 定时器/旧共享 OSK 留在内核；正常 RTT 下持续一个握手（约 1–1.5 s），若重启后握手失败（端口封锁/分区/丢包覆盖 180 s）则无限持续；单端停机的存活方若无 session 也不会擦除。
- `background.tex` P2 改为"自最近一次成功、有序安装当前共享 OSK 起，两端 daemon 持续存活且写入成功有序"的区间上界；明确不跨重启/写故障声明。摘要、贡献 1、合约第 2 条、Table I P2 行同步；P2 的“仅 both-stopped 才静默无界”改为“among daemon-stop states”，并指出现有两条额外路线（sessionless、write fault）。
- `simulation.tex` Scenario B 加说明：模型 `_crash_peer`/`_restart_peer` 已清空 session，因此已报告脚本的 κ>180 s 数值已包含重启恢复期；未单独列项，且不改变数值。
- Background 威胁模型补充“fault 包含 daemon 重启（新进程内存 session 为空）”；宿主重启仍明确排除。

### M2（阻断，方法）：真实二进制丢包验证（E7）
**评审正确。** 原稿定量速率全部来自 `data/rp_model.py`，`test_semantics.py` 只验证 Python 编码。v9 在 VM 上新增 **E7**（`experiments/e7_loss_relay.py` + `e7_long_launch.sh` + `analyze_e7.py`，原始输出在 `experiments/results/e7/`）。

**做法**：三个网络命名空间；WireGuard 走直连 veth；Rosenpass UDP/9999 走第三命名空间内的用户态中继，按明文消息类型字节（0x81–0x84）分类，可配置固定 0.5 s 单向延迟、定向丢首包、独立丢包、up/down 突发（指数时长，平均 down `beta`、平均 up `beta(1-p)/p`）；记录 `packets.csv`、`psk.csv`、`events.csv`（daemon Verbose `output_key` 事件）、`relay.log`、`meta.json`。配置为 single-initiator（与 E2/E3/E6 一致；双端会触发模型未覆盖的同时发起），daemon 以 `Verbose`+`RUST_LOG=info` 仅作时间戳仪测。

**结果**（`experiments/results/e7/summary.json`）：
- **clean**：无丢包两个握手各 8 次传输（InitHello/RespHello/InitConf/EmptyData 各 2），两次完成间隔 131.1 s（模型 p=0 均值 8.93/周期，一致）。
- **targeted**（每种消息首个丢包）：每种情形都恢复为每端 1 条 `Exchanged` 记录（无第二次 OSK 写入），最终 PSK 指纹一致；InitHello 丢后下一次 InitHello +0.47 s；RespHello 丢后发起方下一传输为 InitHello +0.60 s（响应方没有自主 RespHello 定时器）；InitConf 丢后重传 +0.38 s；EmptyData 丢后重复 EmptyData +0.32 s，下一次 InitConf 重传 +0.73 s。
- **long burst**（4 并行实例，p=30%，β=80 s，stationary initial phase，固定 0.5 s 延迟，每个约 36.3 min）：共 55 个周期，8 个周期至少含一次擦除（16 次擦除事件），**14.55%**（Wilson 95% CI 7.56–26.16%）；同参数模型预测 **14.30%**（1,820/12,728）。点估计与模型 14.30% 接近（8/55 对 1,820/12,728），且每次擦除周期两端各写一次随机 PSK（16 次事件 = 8 个周期），真实二进制的 fail-closed 擦除路径确实被突发丢包触发；但 55 个周期、4 个并行实例的样本仍小，Wilson 区间宽，不能据此断言部署速率，只能说明同参数下模型量级未被真实二进制反驳。
- **边界**：用户态中继（非内核 netem）、single-initiator、固定延迟、单宿主机、有限周期；E7 验证两阶段重传顺序、定向丢包语义与 fail-closed 擦除路径，不估计部署擦除率。摘要在内的绝对速率仍明确标为模型结果（相对比较为主），新增 E7 段落说明模型与真实二进制已对照的部分与未对照部分。

### M3（主要，概念）：P3 命名
**评审正确。** 将 P3 改名为 **P3 (no fallback on a successful write)**；正文、Table I、§III-F、结论、摘要贡献同步。明确写为 fault-model 下“成功写入后无 classic 回退路径”的 fail-closed 属性，不是主动降级对手下的 downgrade resistance：从一开始阻断协商属于 P5 的 never-negotiated 状态；失败/延迟/被超越写入在域外；并明确与附录 combiner 安全声明分离。

### M4（主要，框架）：可观测性定义
**评审正确。** Definition 1 重写：(E) 要求覆盖所有进入 φ 状态的转换（含定时器触发、无消息到达），带同一时钟域时间戳、peer、cause 与所宣告写入的结果，且 φ(t) 可由时间戳 ≤t 的记录前缀重建；并说明满足这些条件的事件溯源日志本身可实现 (Q) 查询，E 与 Q 并非天然互斥。保留 (Q)/(M) 的精确判据。重写后指出本实现 `output-key` 记录无时间戳、写前打印、无写结果，且在 both-stopped/sessionless 状态无任何进程发记录，故 E 不成立；同时没有 Q/M 面报告 κ。合约与 P4/P5 段落同步。

### M5（主要，实验）：样本量、E4 主次结局、六实验混称
**评审正确；按回退方案改写（不新增重复实验）**：
- E1（n=3）、E2/E3（n=2）删除均值，改报范围并明确“n≤3 只报范围、均值无统计意义”；E1 时间算式对齐为“write 在 last handshake 后 1.1–1.5 s；首个失败探针在 write 后 179.2–180.0 s，此时 last handshake age 180.7–181.2 s（超出 180 s 的部分为 0.7–1.2 s 探针/轮询延迟）”。
- E4 明确 primary outcomes = 握手完成、两端 handshake epoch 在 2 s 内一致、PSK 一致（50/50 全部满足）；三连 ping 失败（13/50，含 baseline 6/20）降为 secondary harness noise 观察并注明虚拟化调度停顿。
- E6 明确为 one-run / single-run demonstration（reachability），非速率估计。
- 贡献 3 区分四个 composition experiments（E1–E3、E6）与两个 isolating micro-experiments（E4、E5），并加入 E7；表格 caption 同步。

### M6（主要，形式化与页数）：16 页、精简附录、补充材料
**按方案 B 实施**：
- 主文从 18 页压到 **16 页**：Table III（14 行源证据表）移至补充材料 Table S1，正文保留一段三点摘要并引用 S1；Scenario A 独立/突发扫描表与敏感性表移至补充材料 Tables S2–S4；删除重复免责声明；`tab_delta.tex` 孤儿工件从生成器移除；附录 A 压缩为一段式 ProVerif/Lean 说明 + 5×5 矩阵 + 精简 combiner proof-gap note。
- `supplement/main.tex`/`main.pdf` 纳入仓库并可一键编译；供应链/论文映射同步。
- ProVerif/Lean 仍明确“不支撑任何定量结论”；不再用 18 页+大附录呈现。

### M7（主要，定位与写作）
- 摘要重写并缩短，改为 问题—对象—三点纠正—模型/实验—边界—结论 顺序；绝对速率限定为模型结果并指向 E7。
- 定位明确为单版本（v0.2.3, `512fe42`）案例审计；讨论加入 portability 段区分 Rosenpass 特有（外部 `wg set`、120/180 常数、无写确认、无 session 持久化）与通用问题（外部密钥守护进程/数据面 SAD）。
- 去掉引言与相关工作对两篇非同行评审 2026 评论的引用，并从 `refs.bib` 删除对应条目（现 25 条，均有与条目对应的 `% verified:` 主来源注释）。
- 减少重复防御式声明；保留 Limitations 集中说明。

### 次要事实错误与文档问题（逐条）
1. **`wg show preshared-keys`**：已改为“未设置或全零 PSK 打印 `(none)`，否则 32-byte base64 值”；给出 `ipc-linux.h` L339–344 与 `show.c` L78–83；Table I P5 行写 `(none)` 并说明只能识别从未配置非零 PSK 的对端，不能给 provenance/age。
2. **摘要/P2 条件性矛盾**：摘要改为 “fails composition-boundedness once daemons can stop or restart or writes can fail”，与 P2 条件一致。
3. **Table I P4 行**：改为默认配置下无记录；`output-key` 仅配置 `outfile` 时有，且在写前打印；`info!` 仅 `Verbose` 且 `RUST_LOG≥info`；两者均无 κ。
4. **手写派生数字**：`$36\times$`/`$15\times$`/`$5\times$`、`2.25`、`nine`、`33.3`、`23.3` 全部换成 `make_numbers.py` 生成的宏（`numPerstageFactorFifty`、`numEpochFactorThirty/Fifty`、`numPZeroAttPerMsg`、`numPZeroAttMean`、`numBurstTenUpS/CycleS`）；`main.tex` 头声明改为“measured/derived numbers 均为宏，源协议常数除外”；表 caption 中的 60.0/23.3/33.3 也改为宏。
5. **README 引用数**：44 vs 27 已清理；当前 25 条（删 2 篇非同行评审评论后），全文一致。
6. **`refs.bib` 注释错位**：全部重写为每条目对应其自身 DOI/URL 的 `% verified:` 注释；删除孤儿注释（usenix25/lafourcade、kernel netlink、CRYPTO2017 DOI、CSF2016 DOI、rfc2104 等），并保留条目内 note 解释。
7. **缺失 `notes/`**：删除 README/REPRO/TESTING/claim_evidence/paper.spec/experiments README/代码注释中对 `notes/*.md` 的引用（仓库不发布私有笔记）；所有证据路径改为实际提交文件。`review.md` 引用改为“外部 v8 审查（不随仓库发布）”。
8. **本机绝对路径**：README/REPRO/TESTING 中 `E:\vmware\说明.md` 改为“本地 lab VM wrapper（仅为本地实验工具，不是工件校验所需）”。
9. **孤儿工件**：`tab_delta.tex` 从 `make_tables.py` 输出中删除并删除文件；`downgrade_paths.pdf` 保留为 artifact 并在 doc 中标注不进正文；补充材料单独列出 Tables S1–S4。
10. **贡献 3/摘要“六实验”**：改为四 composition + 两 micro + E7，并区分。
11. **Intro “only both-stopped”**：改为 among daemon-stop states only both-stopped；列出 write fault 与 sessionless 路线。
12. **术语统一**：source-faithful → source-derived（全文/图表 caption/文档/代码注释）；per-stage/perstage 仅在指旧模型 arm 时保留；统一 `(none)`、sessionless、session。
13. **E1 算式**：按 `summary.json` 原始值重写并对齐（见 M5 第一条）。
14. **Table I P5 的 Q partial**：与第 1 条同步；正文说明检测的是“从未配置非零 PSK”，非完整 P5 覆盖率。

### 其他
- `REVISION-RESPONSE-v8.md` 保留为历史记录。
- 证据边界仍明确：单主机、单版本、单实现；宿主重启、第二状态对端、两发起端碰撞路径未建模。

## 验证命令与结果
- `python data/test_semantics.py` → 57 checks, 0 failed.
- `python data/stats.py --self-test` → 9/9.
- `python paper/tables/audit_v5.py` → OK (0 failures).
- `python experiments/analyze_e7.py` → `experiments/results/e7/summary.json`.
- `python paper/tables/make_numbers.py` → 296 macros, no warnings.
- `python paper/tables/make_tables.py` → `tab_*.tex` regenerated; `tab_delta.tex` no longer generated.
- `pdflatex×2 + bibtex` → `paper/main.pdf` **16 页**, 25 references, no unresolved references; `supplement/main.pdf` 3 页 Tables S1–S4.
- `python tools/build_manifest.py && python tools/verify_manifest.py` → 0 failed.
