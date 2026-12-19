> **Superseded in part (v11, 2026-12-19).** This file records the v10 response
> to the earlier review and is kept as history. The independent review of v10
> corrected E7's regime framing and cluster interval, E9's monitor soundness
> and old-age figure, and the zero-cell 23.4× comparison; see README §1.1 and
> the v11 paper for current claims.

# REVISION-RESPONSE-v10

**评审对象**：`review-TDSC-v9.md`（对 v9 / `4530b38` 的外部审查，文件不在仓库内）
**本轮修订**：2026-12-18（2026-12-19 增补 M5-2），IEEE TDSC 双栏，**固定页数上限 16 页**（作者于 2026-12-19 同意由 15 页增至 16 页以容纳 M5-2 原型小节）；本稿 **16 页**（正文 + 参考文献）。补充材料 `supplement/main.pdf`（Tables S1–S4 + 补充附录 A：形式化产物说明）。
**采用的取舍**：M1 的 A、B 两条都做（给模型加 single-initiator 分支并重跑对照；把 E7 改成双向角色交替并用错峰启动避免同时发起，四实例**串行**各 80 min、记录 load/steal）；M2 补 E8（双端同时重启+RP 全阻断 480 s；单端重启 sessionless 存活端）；M3–M6 按评审意见逐条修正；**M5-2 选方案 C：补丁 (a) 与外部监控器 (b) 都做，新增 E9 演示并在正文 Discussion 增加短小节**；其余 M5 项全部落实。

## 逐条回应

### M1（阻断，方法）：E7 与模型同条件对照、cluster 区间、串行重跑
**评审正确；A、B 两条都实施。**

1. **模型 single-initiator 分支（A）。** `data/rp_model.py` 新增 `cfg["single_initiator"]`（仅 A 可发起；B 仍可应答、仍按 `T_reject` 擦除），`data/sim_v4.py` 的 `_build_cycles` 相应按发起方会话的 130 s 退休 / 180 s 死亡构造周期。`data/run_single_initiator_control.py` 在相同 RNG 基串下重跑 Source arm、burst p=30%、β=80 s、stationary 相位（500 runs）和 p=0（1,000 runs），输出 `data/single_initiator_{runs,cycles}.csv` 与 `single_initiator_summary.json`：
   - single-initiator：p=0 周期 131.0 s、退休偏移 129.5 s、死亡 179.5 s、重试窗口 50 s；burst 格 **1,873/11,944 = 15.68%**（run 级 cluster 95% CI 15.10–16.32%），每周期传输 12.38 次；
   - 原双向角色交替：p=0 周期 121.5 s、窗口 60 s；同一 burst 格 **1,820/12,728 = 14.30%**。
   正文 §V 明确给出两行并列，并说明 E7 改用双向配置后与之同条件。`test_semantics.py` 增加 single-initiator 回归用例（现 **60 checks**）。
2. **E7 改为双向配置并串行重跑（B）。** `experiments/e7_loss_relay.py` 默认改为双向（两端都有 endpoint），在首个共享 OSK 出现前由中继丢弃 B→A `InitHello`（startup stagger，不计入通道判定），使首个握手由 A 单独发起、随后 120/130 s 偏移按模型交替发起方；`--single-initiator` 保留旧模式。`e7_long_launch.sh` 改为**串行**逐个运行 4 个实例（默认 4800 s/实例，p=30%，β=80 s，stationary），每个实例每 5 s 记录 `/proc/loadavg` 与 `/proc/stat` steal ticks 到 `load.csv` 并写入 `meta.json`。
   - **clean**（3 runs）：首个握手 8 次传输（每类 2 次；0.25–0.5 s 重传定时器早于 1.0 s 中继 RTT），第二个握手 8–10 次（2 个 run 多一对重传，定时器与 ack 竞争）；两次完成间隔 121.60–121.62 s，第二个握手均由 B 发起，与双向模型 121.5 s/60 s 一致；§VI-E7 明确解释了 121.6 s 与模型 p=0 121.5 s 的对应关系（不再与 single-initiator 131.1 s 混淆）。
   - **targeted**（每类 5 runs，共 20）：20/20 恢复为每端 1 条 `Exchanged`（无第二次 OSK 写入）且最终 PSK 指纹一致；InitHello 丢后下一次 InitHello +0.27–0.83 s；RespHello 丢后下一次 RespHello +0.35–0.52 s，且均为对某次 InitHello 重传的应答（在 InitHello 后 0.50–0.51 s，非响应方自主定时器）；InitConf 丢后重传 +0.27–0.48 s；EmptyData 丢后重复 EmptyData +0.28–0.44 s、下一次 InitConf 重传 +0.51–0.77 s。
   - **long**（4 个串行 80 min 实例，独占 VM）：四个实例各 80.0 min（4800.0/4800.2/4800.0/4800.2 s，总 19,200.4 s），共 **145 个周期**（141 个闭合 + 4 个开放尾周期，开放尾中 0 个擦除），其中 **18 个擦除周期**（36 次擦除事件，每周期两端各一次），点估计 **12.41%**，实例级 cluster bootstrap 95% 区间 **9.46–15.49%**；各实例 3/33、6/36、4/41、5/35（9.09–16.67%）。与同参数双向模型 14.30%（1,820/12,728，区间覆盖模型值）一致；single-initiator 模型臂 15.68%（cluster CI 15.10–16.32，与 E7 区间仅在小段重叠），进一步支持“发起方配置不可互换”的结论。每周期平均传输 15.06 次（InitHello 9.11、RespHello 1.85、InitConf 2.04、EmptyData 2.06），对照双向模型 12.38（5.97/1.91/2.31/2.20）：三类非发起消息吻合，InitHello 偏多是因为真实双端在丢包下两端都会发起（模型单握手抽象压低了这一路），与 M2 指出的碰撞路径盲区一致。正文报 4 个实例各自的 erased/cycles、总点估计与 **实例级 cluster bootstrap 95% 区间**（不再用周期级 Wilson 作为主区间）、闭合周期与开放尾周期（含其中擦除数）、每周期平均传输数，以及最大 1-min load 与 steal ticks 变化；并明确这是“一个丢包模式下的机制/量级一致性检查”，不是部署速率验证。load：四个实例 1-min load 最大 1.13（均值最大 0.14），steal ticks 全程 0，load.csv 采样间隔最大 13.4 s、无挂起间隙。
   - 评审报告中的三处小数字已顺手校正并写入回应：零观测格上界与 naive 周期 Wilson 之比是 **23.4×**（不是 4.5×）；E7 attempts/cycle 的旧值包含基线包，剔除后与模型差约 +4%（不是 +8%）；旧 targeted 单次约 4 s（不是 2–3 min）；burst stationary 成功周期中 10,884/10,908 个退休点为 120 s，其余 24 个为分叉会话例外。
3. **统计口径。** `experiments/analyze_e7.py` 重写为解析 `clean/rep*`、`targeted/<Msg>/rep*`、`long/inst*` 三种目录，周期定义与 `scenario_a_cycles.csv` 一致（相邻完成事件之间的区间 + 末尾开放周期），区间用 `data/stats.py` 的 `cluster_bootstrap_ratio`（以实例为 cluster）。原始数据整体替换为双向重跑结果；旧 single-initiator E7 数据保留在 git 历史中。

### M2（重大，贡献与证据缺口）：sessionless 的直接观测 E8
**评审正确。** 新增 **E8**（`experiments/e8_restart_sessionless.py` + `analyze_e8.py`，原始输出在 `experiments/results/e8/`），复用 E7 的双向拓扑与中继，daemon 用默认 `Quiet`、无 `outfile`：
- **(a) 双端同时重启 + 控制面全阻断 480 s**：先建立共享 OSK，再同时 SIGKILL 并立即重启两端（新进程无 session，旧 OSK 仍在核内），中继丢弃全部 RP 报文 480 s。阻断期间两端进程均存活、隧道双向转发（221 次 ping 轮询）、两端 PSK 指纹保持为旧共享值、两端 daemon 日志 0 B；阻断结束时旧共享 OSK 年龄 > 480.2 s（远超 180 s）。期间两个 sessionless daemon 持续发送 InitHello（共 150 次被丢，双向各 75 次），因此放开后是真正的同时发起竞争：本次运行中最后一次 A→B 尝试在放开前 0.3 s 被丢，放开后第一个转发报文是 B 的 InitHello（+1.8 s），A 以 responder 应答，双方在放开后 **3.31 s** 内安装新的共享 OSK（首次 PSK 变化 3.04 s）。随后 300 s 内完成 3 次新共享 OSK 写入，按双向 121.6 s 周期交替为 B、A、B；仅出现正常的 split-write 瞬态（3 段、最长 1.34 s、合计 2.15 s），无持续不一致，两端存活、日志仍 0 B。正文同时说明：哪一方的 InitHello 赢得竞争、是否发生交叉握手取决于时序，单次运行不能给出上界，双向模型也不表示交叉握手。
- **(b) 单端重启、对端无 session**：双停后只重启 A，B 保持死亡；480 s 内 A 存活、隧道转发（225 次轮询）、两端 PSK 指纹保持旧共享值（年龄 > 480.6 s）、A 发送 74 次 InitHello、日志 0 B——sessionless 存活端不会在 `T_reject` 擦除。
- **模型与正文同步**：`simulation.tex` 说明模型在 `_crash_peer`/`_restart_peer` 清空 session，故已报的 κ>180 s 小时数包含重启恢复期（未单列），E8 直接在真实二进制上观测该状态；`semantics.tex` 把“旧 OSK 在重启时已老于 `T_rej`”改为“重启发生在刷新周期很晚、旧 OSK 已接近 `T_rej`（或此前刷新已停滞，可能含写延迟 D）时该 1–1.5 s 窗口可把 κ 推过 B2；真正无界的是重启后握手持续失败”；Limitations 单列 E8 的一次性观察与交叉握手未覆盖。摘要、贡献、Table I/III、Discussion 同步加入 E8。

### M3（中等，形式化与表述）：P2/P3/Table I/贡献 1
全部照改：
1. P2 处就地定义 `D ≥ 0` 为写入发出到生效的延迟上界；条件补“every write (including erasure writes) succeeds, is applied in issue order, and is applied within D of issue”。Table I 的 P2 行公式改为 `B_2 = T_reject + D = 180 s + D`。
2. Table I 的 P2 失败条件收窄为“both stop, after a restart before a new handshake completes, or when both writes of a refresh fail (or are reordered) leaving a matching old OSK”。
3. P3 的 domain 明确排除 operator manual reconfiguration；第二分句改为“until the next session erasure or manual write, every WG handshake that can succeed uses an RP-installed OSK”。
4. 贡献 1 补全“both daemons stay alive continuously and every write (including erasure writes) succeeds, is applied in issue order and within D”。

### M4（轻—中，分类与口径）
- E1 不再归为 composition experiment：摘要、贡献 3、§VI 与 Table III 统一为 **三个端到端 composition 实验（E2、E3、E6）+ 三个 isolating 实验（E1、E4、E5）+ 两个真实二进制实验（E7 丢包、E8 重启）+ E9 参考监控器/写结果补丁演示**。
- 全文统一 **erased cycles**（周期级）与 **erasure events**（事件级）：贡献 2、§V、§VI-E7、结论、Table III/IV、补充材料脚注均改为 “erased cycles / 0 erased cycles”，E7 同时给出 8 个 erased cycles 与 16 个 erasure events 的区分。
- 摘要不再使用 “measure”，改为 “probe interval order, retransmission, erasure and the unobserved restart window”；贡献 3 保留 “not a deployment measurement”。

### M5（中等，定位、相关工作与建设性）
- **文献**：`refs.bib` 新增 NIST SP 800-57 Part 1 Rev. 5（`nist2020sp80057`）与运行时监控/可审计性 3 条（Alpern–Schneider 1987、Schneider 2000、Leucker–Schallhart 2009）；Definition 1 与 Related Work 引用它们（现 29 条，全部被引用）。
- **Artifact availability**：Discussion 新增 “Artifact Availability” 小节（源码、模型、脚本、原始日志与汇总文件随稿提交，双盲期间匿名，接收后公开）。
- **复现文档**：`REPRO.md`、`TESTING.md`、`experiments/README.md` 中本机路径全部改为 `<VM_WRAPPER>`、`<REPO>` 占位符，修正 “wrapper the local VM wrapper” 病句，并说明 wrapper 只是本地重跑工具、从已提交产物复算任何数字都不需要它。
- **参考监控器/补丁原型（M5-2，按作者决定选 C：两者都做并写入正文）**：
  - **补丁 (a)**：`patches/rosenpass-v0.2.3-write-log.patch`（约 40 行 diff，改 `rosenpass/src/app_server.rs` 的 `output_key`）：当环境变量 `ROSENPASS_WRITE_LOG` 设置时，负责等待 `wg set` 子进程的线程在子进程退出后追加一行 JSON（时间戳、peer、reason `exchanged|stale`、device、`exit_code`）；变量未设置时行为与发布版 v0.2.3 完全一致。已在 VM 上用 Rust 1.100.1 + 系统 libsodium 从源码编译出 `rosenpass-patched`（`patches/build_patched_rosenpass.sh` 记录步骤；原 `rosenpass` 0.2.3 二进制保持不变）。
  - **监控器 (b)**：`experiments/refmon.py`（约 350 行，独立进程）每 0.5 s 轮询两侧 `wg show` 的 PSK 指纹与握手 epoch、`ip netns pids` 中的 daemon PID，维护最近共享 OSK 与 PID 代次，带宽限期地发出 `BOTH_STOPPED`（双端无 daemon ≥10 s 且已配置 PSK）、`SESSIONLESS`（某端重启后 ≥10 s 无新共享 PSK）、`PSK_MISMATCH`（两端 PSK 不同 ≥5 s）、`WRITE_FAILED`（补丁记录非零退出码）告警。
  - **E9 演示**（`experiments/e9_refmon_demo.py` + `analyze_e9.py`，原始数据在 `experiments/results/e9/`，默认 `Quiet`、无 outfile、双向配置，每场景一次）：基线三次运行补丁均在两侧各写 1 条 `exchanged`、exit 0 记录（共 6 条）。**双停**：杀死两端后 **10.3 s** 监控器发出 `BOTH_STOPPED`，210 s 观测内隧道转发 94/94 次 ping 轮询、旧共享 OSK 年龄达 **213.7 s**、daemon 日志 0 B，且补丁二进制在窗口内**没有写出任何记录**（无进程可写）；**单端重启**（B 保持死亡）：重启后 **10.6 s** 发出 `SESSIONLESS`，93/93 次轮询通过、旧 OSK 年龄 213.7 s、日志 0 B、A 发出 37 次 InitHello；**写失败注入**（重启 A 前删掉 nsA 的 `wg0`）：握手完成而 A 的 `wg set` 失败，补丁记录 `exit_code=1, reason=exchanged`，监控器在记录后 **0.33 s** 发出 `WRITE_FAILED`，B 的记录为 exit 0，A 默认日志只有 153 B 的 `wg` 错误行（无 peer、reason、退出码）。正文 §VI-E9 新增该小节，§VII 新增 “A Reference Monitor and a Write-Outcome Patch” 小节，明确监控器对静默态**可靠但不完备**：双端存活且写入成功时旧 OSK 对监控器不可见（P2 域），需要合约第 3 条接口或补丁记录携带共享 OSK 值；Table III 增加 E9 行；摘要、贡献 3、证据边界、结论、Limitations 同步（E9 每场景一次、0.5 s 轮询）。

### M6（轻，文字/事实错误）
1. `main.tex` 关键词重复 “key key” 已修；2. “All six” 改 “All nine”（加入 E9 后）；3. 摘要语法已重写；4. E7 段明确说明 clean 周期 121.6 s 与模型 p=0 的 121.5 s（双向）对应，以及 131.1 s 是旧 single-initiator 配置；5. 摘要压到约 250 词（含新增 E9 一句）；6. E7 段保留 “checks the shape and order of the fail-closed path on real daemons under one loss pattern, not a deployment rate” 的限定。

### 页数与结构（16 页固定上限）
主文 v10 原压到 15 页（含参考文献）；加入 M5-2 后作者同意上限增至 **16 页**，现稿 **16 页**（含参考文献）：新增 §VI-E9（约 0.6 页）、§VII-B 原型小节（约 0.45 页）、Table III 的 E9 行与摘要/贡献/结论/Limitations 的相应句子。原 Appendix A（ProVerif/Lean 说明与 combiner proof-gap note）仍在 `supplement/main.tex` 作为补充附录 A（Tables S1–S4 + 补充附录 A）。数字宏全部由 `make_numbers.py` 从已提交产物生成（现 386 宏），`make_tables.py` 重生成表格，`audit_v5.py` OK，`verify_manifest.py` 全部通过。

### 新增/变更的工件
- `data/run_single_initiator_control.py`、`data/single_initiator_{runs,cycles}.csv`、`data/single_initiator_summary.json`；
- `experiments/e7_loss_relay.py`（双向默认、startup stagger、load/steal 采样、block 模式）、`experiments/e7_long_launch.sh`（串行）、`experiments/analyze_e7.py`（rep* 目录、cluster 区间、load 汇总）；
- `experiments/e8_restart_sessionless.py`、`experiments/analyze_e8.py`、`experiments/results/e8/`；
- `patches/rosenpass-v0.2.3-write-log.patch`、`patches/build_patched_rosenpass.sh`；
- `experiments/refmon.py`、`experiments/e9_refmon_demo.py`、`experiments/analyze_e9.py`、`experiments/results/e9/{both_stop,sessionless,writefail}/` 与 `experiments/results/e9/summary.json`；
- `experiments/results/e7/` 全量替换为双向数据（clean/rep0..2、targeted/<Msg>/rep0..4、long/inst0..3）；
- 论文：`abstract/introduction/background/semantics/experiments/simulation/discussion/related/conclusion` 更新，`appendix.tex` 移入补充材料，`refs.bib` +4，`numbers.tex`/`tab_*.tex` 重生成，`main.pdf` 16 页。
