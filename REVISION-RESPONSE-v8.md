# REVISION-RESPONSE-v8

**评审对象**：`main` @ `551f8b2`（v4/v7，25 页，E1–E4，`review.md` 所审稿件）
**本轮目标**：按 `review.md` 逐项重构，改为 **IEEE Transactions on Dependable and Secure Computing (TDSC)** 双栏稿（IEEEtran journal）；页数上限 20，目标 16 内；本轮交付 18 页。
**依据**：`review.md`（下称"评审"）的 7 个主要问题 + 8 个次要问题。另参考了源码复核与最新相关文献，但**没有**采用任何前序修订稿（`_audit/`、远端 `d05a5fa`）的数字或结论。
**原则**：技术结论按证据改；模型与实验重做并重跑；不能做的写明边界，不用措辞掩盖。
**逐条核对表**：

| 评审项 | 状态 | 本轮落点 |
| --- | --- | --- |
| 1. RespHello 重传（阻断项） | **已重做** | §III-C + Table III；`data/rp_model.py`；`data/test_semantics.py`（57 项断言）；全部仿真重跑 |
| 2. 零观测→不可达 | **已改** | §VI-C；p≤10% 为 0/30,000（run 级上界 0.30%）；p=30% 实测 13/29,911（可达到但稀有） |
| 3. 只有 κ 无界 | **已改** | §II-B、§III-D、§VII；OSK 年龄与 κ 同为运行期有界/双端停止无界；P2、合约同步；E6 实测 |
| 4. `wg set` 异步 | **已改** | §III-B；E5（1,200 次）；模型加入写入延迟/失败/乱序；删除"唯一残留路径" |
| 5. E4 证据不足 | **已重做** | E4：2 方向 × 4 条件 × 5 重复 = 50 次；双端状态、探针、终检；机制叙述纠正 |
| 6. 统计与敏感性 | **已改** | run 级聚类 bootstrap；5–80 s 突发长度、初始相位、L=0–1 s、停机 σ=0/0.8/1.2；条件化小时数 |
| 7. P4/P5 评分 | **已改** | Table I 分 E/Q/M 三维；P4 总体 no；P5 总体 no（Q 部分可检测） |
| 8. 次要问题 1–8 | **已改** | 见 §8；版本漂移、工件注释、摘要日志、遥测、字节复现、附录、排版 |

测试命令与预期输出见 `REPRO.md`；VM 规则见 `TESTING.md`。所有数字由 `paper/generated/numbers.tex` 生成，正文不手写数字；本文件中的数字均取自同一批 artefact（`data/sim_v4_summary.json`、`experiments/results/summary.json`）。

---

## 1. 阻断项：RespHello 重传语义（评审 §III-1）

**核对结论**：评审正确。钉定源码 `512fe42` 中 `store_msg_for_retransmission` 只有两个调用点：

| 调用点 | 存的消息 | 行号 |
| --- | --- | --- |
| `CryptoServer::initiate_handshake` | `InitHello` | `protocol.rs` L740 |
| `handle_msg` 的 `RespHello` 分支 | `InitConf` | `protocol.rs` L811–812 |

`RespHello` 在 `handle_init_hello`（L793–799）生成后不存储；`EmptyData` 在 `InitConf` 分支（L820–826）生成后不存储。丢失的 `RespHello` 由下一次 `InitHello` 重传恢复；此时 `InitHello` 的退避索引继续累加，不重置；接受 `RespHello` 后存储 `InitConf` 时 `tx_count` 归零。源码 L767–768 的注释"ResponseHello 存入重传"与代码不符，这正是旧稿把三阶段都建成"各自独立重传"的来源。

**处置**：
- `data/rp_model.py` 重建为两阶段消息机：InitHello（存储、退避）→ RespHello（不存储、每次 InitHello 新生成）→ InitConf（存储、tx_count 重置）→ EmptyData（仅 ack；重复 InitConf 只重发 EmptyData，不重写 OSK）。
- `data/test_semantics.py`：57 项脚本化轨迹断言，覆盖全送达、InitHello#1 丢、RespHello#1 丢、RespHello 连续三次丢、InitConf#1 丢、InitConf 丢至握手死亡、EmptyData#1/#1–2 丢、混合丢包、握手死亡后的新握手、paired crash 共享停机。断言"RespHello 丢后发起方下一包是 InitHello、退避索引继续""响应端不自主重传 RespHello""InitConf 索引归零""重复 InitConf 只重发 EmptyData 且每端只写一次 OSK"。全部通过（`57 checks, 0 failed`）。
- 全部数据重跑；摘要、结论、图表、Table III--VIII 均按新模型改写。

**结论变化（重要）**：修正后**不是**零。独立丢包 30% 时：13/29,911 周期擦除（0.0435%），13/1,000 次运行至少一次擦除；40% 时 189/29,146（0.648%）；50% 时 1,088/27,901（3.90%）。旧 v3 的"30% 零擦除"是 RespHello 重传错误与零延迟共同造成的假象。新的三段对照（正文）：

| p | 源码语义（src） | 旧 v3 分阶段（perstage） | 粗粒度 epoch |
| --- | --- | --- | --- |
| 30% | 13/29,911（0.0435%） | 0/30,000 | 191/29,592（0.645%） |
| 50% | 1,088/27,901（3.90%） | 32/29,511（0.108%） | 4,878/23,948（20.37%） |

即：旧稿的"分阶段"读数**低估**（50% 处约 36 倍，且 ≤40% 报零），epoch 读数**高估**（30% 处约 15 倍，50% 处约 5 倍），源码读数在两者之间。旧稿"粗模型高估 1–3 个数量级"的说法不能沿用；§VI-F 已重写。

**残留边界**：模型仍假设同一时刻至多一个在途握手（源码允许双端同时发起，存在碰撞路径）；轨迹测试检验的是 Python 编码，不是 Rust refinement。两者都在 §VII 限制中写明。

---

## 2. 零观测被写成"不可达"（评审 §III-2）

**处置**：
- 全文删除 "unreachable / cannot reach / structural rather than numerical" 等表述（`paper/sections/*.tex` 已 grep 核对；仅保留"not as unreachability"这类否定句）。
- 零观测只出现在 p=0/5/10%：每个档位 0/30,000 周期、0/1,000 次运行；报告精确单侧 95% run 级上界 0.30%（0.2991%），并注明朴素的周期级 Wilson 双侧上界 0.013% 会低估约 23 倍（仅在表注中作对照）。p=30% 已观测到 13 次擦除；不再有"30% 零观测"的表述。
- 结论保留定性结构陈述：有限重传下"全部丢包"的概率为正；`RespHello` 丢后由下一次 `InitHello` 恢复（而非 `RespHello` 定时器）。不再声称任何解析概率为零。

**落点**：§VI-C 正文、`tab_sens` 表注、§VII"Zero observations are not impossibility"。

---

## 3. "只有 κ 无界"与冻结场景矛盾（评审 §III-3）

**核对结论**：评审正确。双端 daemon 停止后，最后一个共享 OSK 仍在两端配置里，因此 per-peer OSK 年龄与 κ 同时无界；旧稿"只有 κ 无界"不成立。单端停止时，停止端的 OSK 年龄也会增长，但存活端在 Trej 内擦除，κ 失去定义，数据面在再一个 keypair 寿命内中断——两种条件必须分开说。

**处置**：
- §II-B 明确三个年龄：keypair 可用年龄（≤180 s，无条件有界）；per-peer OSK 年龄；组合年龄 κ（仅在两值一致时有定义）。双端运行时（写入成功且按序）κ≤180 s（+写延迟 D）；双端停止时 OSK 年龄与 κ 无界；单端停止时存活端擦除→κ 不再有定义→≤2 个 keypair 寿命内中断。
- P2 改为安全性不变式并写明条件：不带进程假设时 **fail**；"双端运行 + 写入成功按序"时成立；写入失败/乱序是第二条失败路径。P2 判定表与 §III-F 一致。
- 合约第 2 条改为"**both**，且需有序成功写入"：双端运行 κ≤180 s；单端运行→中断；双端停止→无界；写入失败/乱序→即使双端运行也可能无界。
- 新 E6：双端 `SIGKILL` 后观察 480.4 s，201/201 次健康轮询通过、两端 PSK 相同且不变、两端 `latest-handshakes` 继续推进（同一 OSK 下 4 次重握手）、结束时 OSK 年龄 483.5 s（483.5–485.6 s）、daemon 日志 0 字节；并说明"隧道保持 up"依赖流量/keepalive（E6 每 1–2 s ping），空闲隧道会在 180 s 被拒绝、下一次流量重新握手成功。
- 另修：双端停止时的"kernel keeps rekeying"改为"有流量/keepalive 时"；`wg` 的 180 s 是拒绝而非销毁，材料在 540 s 清零；响应端 keypair 在响应创建时生成、首个数据包只做 next→current 提升（因此不再用"响应端晚装 keypair"解释 E1 的 >180 s）。

**落点**：§II-B、§III-D、§III-F、§VI-D（Scenario B）、§VII、Table I；E2/E3/E6。

---

## 4. `wg set` 异步性与写入语义（评审 §III-4）

**源码事实**（`app_server.rs` L589–657）：`output_key` 先写 outfile 记录（L606–625，格式 `output-key peer <id> key-file "<Debug path>" <exchanged|stale>`，路径带引号、原因不带），再 `Command::new("wg")` spawn（L629–638）、把 base64 key 写入 stdin（L639）、在 detached thread 等待退出（L641–653）；非零退出 `error!`（L648），不重试、不回滚；spawn/stdin 错误 `?` 经 `event_loop` → CLI → `main` `exit(1)`。没有锁、队列或序号；内核按 netlink 到达顺序在 `device_update_lock` 下串行应用。`output-key` 记录在写入之前，可能记录一次接口最终没有发生的转换。

**处置**：
- 删除"唯一残留路径"排他句，改写为三条路径：(i) `wg` 非零退出（旧值保留，error! 记录，不重试）；(ii) 两次写入重叠、后到的旧值覆盖新值（E5）；(iii) 写入与在途 WG 握手竞态（E4）。
- **E5（新）**：1 个 netns、1 个 peer，两次背靠背 `wg set ... preshared-key /dev/stdin`，读回终值；每变体 4×100 次：
  - plain：旧值胜 194/400 = 48.5%，Wilson 95% [43.64%, 53.39%]；分块 41/50/55/48（每块 100）。0 次写错误。
  - 第一个子进程延迟 50 ms：旧值胜 400/400 = 100% [99.05%, 100%]；200 ms 同样 400/400。
  - 说明：请求顺序不决定安装值；这是内核微基准，不是部署中旧值残留频率；plain 既不是下界也不是"最大重叠"。
- **模型**：`rp_model.py` 加入写入管线：延迟 `D`（均匀/强制）、失败概率 `f`、按完成时间应用（可乱序）、写入错误与重排计数。Table VIII 扫描基线（f=0.01、D=0.5 s）与单端崩溃 0.20/h（(D,f)=(0,0),(0,0.01),(0.5,0.01)）及强制重排臂；说明两次失败写入可留下共享旧 OSK 使 κ 在双端运行下无界（P2 第二失败路径），延迟把条件界变为 180 s+D。
- P3 明确限定在"写入成功"的域内；失败/延迟/乱序写入作为故障处理，不再声称是唯一残留路径。

**落点**：§III-B、§III-F、§VI-E、Table VIII；E4/E5。

---

## 5. E4 证据不足（评审 §III-5）

**处置**：E4 重写为 `experiments/e4_psk_race.sh`（2 方向 × {baseline 10, pre 5, inflight 5, post 5} = 50 次，顺序打乱）：
- 每次试验强制新握手（移除并重加发起方 peer），在相对 T0 的 `pre +0.2 s`、`inflight +0.9 s`、`post +2.3 s`（名义值；调度可能更晚，但每次 post 写入都在握手完成后）写入**两端相同的**新 PSK；记录发起方与响应方 `latest-handshakes`、两端 PSK 指纹、两方向 3-ping、预检与恢复、最终隧道检查。
- 结果：50/50 完成，0 超时，0 次握手纪元差 >2 s，0 次 PSK 不一致；baseline 中位 1.422 s；inflight 中位 6.73 s（A 6.726、B 6.729；范围 6.50–6.97），10/10 出现额外重传（阈值 baseline+2 s）；pre 中位 1.42 s（0/10 额外重传）；post 中位 1.42 s（0/10）。机制：响应端在创建响应时混合旧 PSK、发起方在消费响应时混合新 PSK → 响应被拒；重试是 `REKEY_TIMEOUT` 后的一次**全新 initiation**，不是存储报文重发。
- 探针失败如实报告：50 次中 13 次在立即 3-ping 窗口内有失败探针，包括 6/20 次 baseline；多数为单向、部分经预检恢复；**每个探针失败试验**两端握手纪元差 ≤2 s、PSK 一致；最终检查通过。E4 的虚拟机存在调度抖动（受控诊断中 `sleep 2.3` 有 5/12 次超时 0.6–2.6 s；post 写入实际到达 3.2–6.8 s，而 pre/inflight 写入都落在各自窗口内）。因此论文不再声称"没有半开状态/没有静默 AEAD 失败"；只报告观察到的事实：无持久半开、无纪元不一致、结束时双端新握手且转发正常。
- E1/E2/E3/E6 用 `-W 3` 健康 ping 与"连续两次失败"规则，避免单次调度停顿被算作中断；遥测逐次/逐秒记录，原始日志提交。

**落点**：§V-E、§V-H、Table IV；`experiments/results/e4/`。

### 5.1 E1–E3、E6 实测（本轮重跑）

| 实验 | 次数 | 实测（区间为逐次 min–max；宏来自 `summary.json`） |
| --- | --- | --- |
| E1 单边 PSK 写入 | 3 | 从写入起断流 179.2–180.0 s（均值 179.6）；首次失败探针时双端 `latest-handshake` 已 180.7–181.2 s（180 s + 0.7–1.2 s 探针延迟），双端 epoch 相同；写入发生在该握手后 1.1–1.5 s；仅恢复 A 的共享 PSK 后 2.9–13.9 s 恢复（取决于 5 s 重试相位与轮询粒度） |
| E2 单端 SIGKILL | 2 | 存活端 174.2–174.4 s 后擦除（均值 174.3）；A 内核仍持旧 PSK；再转发 120.7–122.9 s（均值 121.8）；kill 后 295.0–297.3 s 中断（均值 296.1）；最后一次握手到中断 181.1–183.6 s（180 s 截止 + 轮询；其中一次 VM 停顿 5.1 s 延迟了失败探针；双端 epoch 相同）；两端 daemon 日志均 0 B |
| E3 ingress 丢包 | 2 | block 后 172.5–172.8 s 擦除（均值 172.6）；两端各写随机值、互不相同；再转发 122.0–122.2 s（均值 122.1）；block 后 294.5–295.0 s 中断（均值 294.7）；最后一次握手到中断 180.6–180.8 s（deadline + 轮询），且最后一次握手发生在 block 之后；解除后 2.0–5.6 s 恢复（一次握手内）；两端 daemon 日志均 0 B |
| E6 双端停止 | 1 | 一次正常刷新（基线后 130.5 s）后双端 SIGKILL，观察 480.4 s；201/201 次健康轮询全部通过；两端 PSK 相同且不变；WG 在同一 OSK 下重握手 4 次（A/B 各 4）；结束时 OSK 年龄 483.5 s（真值区间 483.5–485.6 s）；两端 daemon 日志 0 B |

E1 的实测把"写入不使 keypair 失效、中断落在 180 s 截止"从源码推断变成直接观测；E2 复现了"单端停止 → 存活端擦除 → 待中断窗口 → 数据面中断"的完整序列，并说明中断发生在握手后约 180 s，而不是擦除瞬间。

---

## 6. 统计区间与敏感性设计（评审 §III-6）

**处置**：
- **run 级聚类**：`data/stats.py` 实现 run 级 percentile bootstrap（2,000 次重采样；确定性种子）；所有率/均值区间来自 run 级；零计数用精确单侧上界（1−0.05^(1/R)）与 run 级 any-erasure 比例，周期级 Wilson 只作对照并标明其低估（§VI-A、`tab_sens` 表注）。
- **突发长度**：β ∈ {5,10,20,40,80} s，p ∈ {10,20,30}%，500 runs/cell，stationary 初始化。30% 时擦除率 0.014%（β=5）→ 0.455%（10）→ 2.82%（20）→ 8.96%（40）→ 14.30%（80）；独立 30% 的 0.0435% 接近 β=5。结论改为"陡峭单调依赖"，不再称"near-step function"或"每几秒突发一次"；30% 下平均 DOWN 10 s、UP 23.3 s、周期 33.3 s 在正文写明。
- **初始相位**：stationary vs 从 UP 开始：β=10 p=30 为 66/14,509 vs 65/14,500；β=80 为 1,820/12,728 vs 1,758/12,698；相位效应小，方向不变（正文）。
- **延迟敏感性**：L ∈ {0,0.25,0.5,1.0} s（独立与 β=10 突发，p=30，500 runs/cell）；正文报告 L 越小窗口下限与每周期发送数越小、擦除率变化不大；L=0.5 的"洁净握手仍有 ~9 次发送"由 0.25–0.5 s 首次重传早于 1 s RTT 解释。
- **停机分布**：σ ∈ {0,0.8,1.2}（中位 300 s），crash 1.00/h 的独立/成对臂，400 runs；Table VIII。双端停止用**共享**停机抽样（旧实现两边独立抽样，会低估冻结时长；旧 paired 还把 crash 数重复计为 2 倍）；paired `frozen == one_stopped`；独立臂的 both-stopped 重叠项单独报告。
- **情景 B 条件化**：表注与正文明确 crash 率、log-normal 停机、初始相位、never 比例是输入；小时数是"该模型在该输入下的 24 h 条件结果"，不是部署预期。never 按 pair 级随机抽样并报告 realised 比例（5%→4.5%、25%→25.0%）；成对/独立 crash 率分别定义（每 peer/h vs 每 pair/h），报告观测 crash 数（受停机无时钟影响，低于名义 2×24=48）。
- **零/非零与文本**：p=30 的 `\numThirtyRunUpperPct` 是 13/1,000 runs 的单侧 CP 上界（2.18%）；零档位用 `numZero*`（0.30%、0.013%、23.4×）。

**落点**：§VI-A/C/D/E/F、Tables VII–XI、Fig. 2、`data/stats.py`、`notes/stats-audit.md`。

---

## 7. P4/P5 评分与三个维度（评审 §III-7）

**处置**：Table I 的 P4/P5 行分别列出 E（内置事件记录）/ Q（外部状态查询）/ M（持续监控）与总体判定：
- P4：总体 **no**。E 仅在 `outfile` 配置下存在 `output-key` 记录（且打印在 `wg` spawn 之前，是转换而非状态），或 `Verbose` + `RUST_LOG≥info` 时的 `info!`；两者都不报告 κ；Q 无（无接口给出 OSK 年龄/来源）；M 无。E 在 φ_old（κ>180）成立时失效：交叉点没有记录，冻结态没有 daemon 可发。
- P5：总体 **no**。E 无（never-negotiated 不触发转换）；Q 部分（`wg show preshared-keys` 返回 PSK 字节，可检测默认配置下的全零 PSK；`latest-handshakes` 只给出 keypair 年龄）；M 无。
- P3 域限定为"写完成为成功"；P1(a) 修正为"会话到 retire 且无在途握手时请求；在途握手最多推迟 180 s"；P2 条件化。
- 默认 verbosity `Quiet` + 无 `outfile` 下，E2/E3/E6 的 daemon 日志为 0 字节；`info!` 需要 `Verbose` 且 `RUST_LOG≥info`（`env_logger` 无过滤时默认 Error），`output-key` 不受 verbosity 过滤但依赖 `outfile`，`error!` 在 `wg` 失败时仍可见。

**落点**：Table I、§III-E/F、§V-E；E2/E3/E6。

---

## 8. 次要问题（评审 §IV 1–8）

1. **版本漂移**：`main.tex` 的"two experiments"、E4"open"、`REPRO.md` 的"No testbed / E3/E4 未运行"、`TESTING.md` 的旧标题与状态全部重写；`README.md`、`paper.spec.yaml`、`claim_evidence.csv` 同步到 v8。现已 grep 核对无 `unreachable / only κ / four experiments / No testbed / E3/E4` 等旧句。
2. **claim_evidence**：重写为 C1–C6 + M1；C1 为 NARROWED（proof-gap，不是结果）；C2/C3/C5/C6 对应新模型与 E1–E6；C2 不再出现"E3/E4 未执行"的 gap。
3. **形式化注释**：`lean/Combiner.lean` 头部、`lean/README.md`、`proverif/gen_model.py`、`proverif/rosenpass_refresh.pv` 与 mutants 的注释已与正文一致（C1 已撤回；Lean 是计数算术；ProVerif 是 query-sensitivity check，不是 refinement）。ProVerif 六个模型重跑，矩阵不变（`out/results.*` 未变）。
4. **摘要日志表述**：摘要不再说"四个实验都无日志"；改为"E2/E3/E6 默认 verbosity、无 outfile 的 daemon 日志 0 字节；E1/E4/E5 没有 daemon"。
5. **原始材料**：每个实验新增逐秒/逐次 CSV 遥测、环境头（日期、内核、wg、Rosenpass、loadavg）、原始日志；`experiments/analyze_results.py` 解析为 `summary.json`；分析脚本/原始 CSV 提交。
6. **字节复现**：明确 CSV 两次运行字节一致；`sim_v4_summary.json` 含 `elapsed_s`，故 JSON 非字节一致，其余字段一致；bootstrap 固定种子，数字/表/图一致。
7. **结构**：`main.tex` 重组为 IEEE TDSC 双栏 18 页；组合器/ProVerif/Lean 细节收进 Appendix A；证据边界压到 §I-D；正文去掉修订往返叙述；主要篇幅给生命周期、实验、仿真与契约。
8. **排版**：重编译后无 unresolved references、无 overfull；仅余 1 处 `OT1/ptm/m/scit` 字体替换警告（caption 中 `\OSK` 处于斜体上下文），以及窄表格列带来的若干 underfull（无害）；旧稿的 25 页降到 18 页（8 表 + 1 图 + 27 条参考文献，Appendix A 在内）。

---

## 9. 本轮额外改动

- **Related Work**：补 key rotation / updatable encryption / PCS（Lehmann–Tackmann EUROCRYPT'18）、IKEv2/IPsec SAD（RFC 4301/7296/8784、SP 800-77）、HKDF、crypto-agility（Acar 2010）、KEM binding（Cremers 等）与 PQ-WireGuard 重设计；修正 X-Wing 的 dual-PRF 误引（X-Wing 用 PRF 假设；dual-PRF 来自 Aviram et al. 2022）；最终 27 条 bib 均经一手来源核对，正文引用与 bib 一一对应（bibtex 无未引用条目）。
- **E5/E6 新增**：E5 对应写入顺序；E6 对应双端停止的冻结态。
- **模型修正**（评审未逐条列、但属同一问题域）：paired crash 共享停机（旧实现两端独立抽样）；paired crash 只计一次；双端停止的 `frozen_s` 只统计"两端都停"（旧 `dead_any` 把单端停机也算入）；`mismatch_forwarding_s` 拆分为 stuck（擦除/写失败导致的 pending outage）与 split-write 瞬态（每次刷新约 0.5 s，约 0.10 h/24 h，计入 healthy）；基线 decision points 由 1438 改为 2139（1420 次 PSK 写入 = 2 次/刷新 + 719 次 keypair 替换）。
- **paired 残余（新发现）**：若成对崩溃落在"发起方已写新 OSK、响应方尚未写"的约 0.5 s split-write 窗口内，停机期间两端内核 PSK 不同。1.00/h 时 36/8,738 次 pair crash（0.41%）落入该窗口，造成 0.007 h/24 h down、0.003 h stuck；0.05/0.20/h 时 0.63%/0.26%。所以成对崩溃不是严格"零中断"，正文改为"几乎无 stuck mismatch 与很小的残余中断"，不再写"no outage in any run"。
- **延迟取 0.5 s（RTT 1 s）**：使报文在时间上分离，burst 臂不再退化；同时暴露"RTT 大于首次重传延迟"这一源码行为（洁净握手 ~9 次发送）。L=0/0.25/1.0 敏感性见正文。

## 10. 未做与残余边界

- 未做多主机/真实丢包/部署测量；未做 host reboot（只停 daemon）；未建模双端同时发起的碰撞路径（单在途握手）；WG 重放假设有 rekey 流量；biscuit 重放与内核 WG 内部未建模。
- E2/E3/E6 用单发起端配置；E4 窗口由 netem 制造；E5 是内核微基准，不是部署频率；E4 的 13/50 探针失败来自 VM 调度停顿（`jitter_diagnostic.sh` 受控诊断：`sleep 2.3` 超时 >0.6 s 在顺序 12 次中 1 次、10 个并发子进程中 4 次，最大 2.93 s；所有探针失败试验两端握手纪元一致、PSK 相同），已如实报告。E6 只跑 1 次（480 s 观察），E1 3 次、E2/E3 各 2 次；这些不足以估计部署分布。
- E1 的 >180 s 余量来自 1 s ping 超时 + 1 s 轮询 + 写前最后一次握手的时间差；不再用"响应端晚装 keypair"解释（源码里响应端 keypair 更早创建）。
- 未做形式化 refinement；ProVerif 是 query-sensitivity check，Lean 是计数算术，组合器只给 proof-gap 注记。
- 旧版 v1–v3 仿真与 2026-12-13 实验日志已删除（git 历史保留），不再被任何表/宏读取。

## 11. 文件与提交

- 新增/重写：`paper/sections/*.tex`（10 个文件）、`paper/tables/tab_sources.tex`、`data/rp_model.py`、`data/sim_v4.py`、`data/test_semantics.py`、`data/stats.py`、`data/{scenario_a_{runs,cycles},scenario_b_runs,sensitivity_v4_{runs,latency}}.csv`、`data/sim_v4_summary.json`、`experiments/e1..e6`、`experiments/analyze_results.py`、`experiments/results/summary.json`、`paper/tables/make_numbers.py`、`make_tables.py`、`paper/tables/audit_v5.py`、`paper/figures/make_figures.py`、`paper/generated/numbers.tex`、`paper/refs.bib`、`README.md`、`REPRO.md`、`TESTING.md`、`claim_evidence.csv`、`paper.spec.yaml`、`experiments/README.md`、`experiments/.gitignore`、`experiments/jitter_diagnostic.sh`、本文件。
- 删除：旧 `sim_v2/sim_v3` 及 CSV/JSON、`sim_refresh/sim_downgrade/sim_sensitivity`、`refresh_v2/v3.csv`、`downgrade_v2/v3.csv`、`sensitivity_v2/v3`、旧 `experiments/results/*.log`（2026-12-13 日志归档到 `experiments/results/legacy/`，不作为证据）、旧 `paper/tables/tab_proverif.tex`（由新生成器替换）、`paper/figures/combiner.pdf`、旧 `data/alt/` 试验目录、旧 `reviewer_report.md` 与 `REVISION-RESPONSE-v3/v4.md`。
- 提交与推送：见 git log 的 `v8` 提交；远端 `main` 先归档旧 tip（`v9-archive` 分支），再以 v4 为基线提交本轮 v8 并推送。

## 12. 一句话

review.md 的阻断项（RespHello 重传）已按源码重建并经 57 项轨迹断言验证；修正后"30% 独立丢包零擦除"的旧结论被推翻（13/29,911）；"只有 κ 无界"、E4 单点、`wg set` 异步、run 级统计、P4/P5 三维评分与全部版本漂移均已处理；未做部署测量、双发起端碰撞、host reboot 与形式化 refinement，边界在正文与本文第 10 节保留。
