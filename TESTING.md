# 测试说明：E1–E5 已全部执行

本文件是实验方案（protocol）：说明每个实验要做什么、怎么做、必须产出什么，以及什么情况下
必须停下来而不是猜。

**当前状态（v9）**：E1–E5 均已执行。E1–E4 在单机 netns 上运行，结果写进论文的实验一节与实验表，
日志留档在 `experiments/results/`；E5 是内核写入序的探针（不需要 peer、不需要 Rosenpass），
结果写进 §III-C，日志在 `experiments/results/e5/`。正文数字由 `paper/tables/make_numbers.py`
从日志解析，不手抄。
E4 只做了每个偏移一次、只看单侧的试验，所以论文只报告那一次试验的耗时，不再声称"无半开状态／
无静默 AEAD 失败"；要支持更强的话，按 §4.4 补测。

仿真侧另有一个**自动断言**（不需要这台机器之外的任何东西）：`data/test_semantics.py`
用脚本化信道逐丢失位置检查消息机的发送序列，退出码 0 才算通过。它检验的是"脚本实现了
源码的两处 `store_msg_for_retransmission`"，不是 Rust 的 refinement；论文里描述该测试的仿真一节与“模型效度”一小节都这样写。

总原则：**报告实际输出，不修饰结论**。任何一项如果结果与预期不符，照原样记录——
论文的实验一节与局限一节已经为“假设被证伪”留了位置。不要为了让数字好看而重跑、筛选或改写。

---

## 0. 环境与前置检查

**先跑一条命令**，再决定是否值得占用这台机器：

```bash
sudo ./experiments/precheck.sh
```

它逐项检查内核 WireGuard、root/netns/veth、`ip`/`wg`/`iptables`、Rosenpass 二进制、
内存与外网，并对 E1–E5 各给一条"能跑/不能跑"的判定；不运行任何实验，只在临时 namespace
里建一对 veth 然后删掉。有阻断项就先解决，别带着问题开工。

推荐 Ubuntu 22.04/24.04（内核 5.15/6.8，WireGuard 在树内），root 或免密 sudo。

```bash
uname -srm                 # 期望 Linux ... x86_64
id -u                      # 期望 0；不是 0 则每条命令前加 sudo
python3 --version          # 期望 >= 3.10
git --version
which wg ip ping awk       # 四项都要有；缺 wg 见下
sudo modprobe wireguard && lsmod | grep -c wireguard   # 期望 >= 1
sudo ip netns add test-ns && sudo ip netns del test-ns  # 期望无输出
```

缺少 `wg`：`sudo apt-get update && sudo apt-get install -y wireguard-tools`。
内核无 `wireguard` 模块（部分容器/云镜像）：

```bash
sudo apt-get install -y wireguard-go
# 然后把 e1 脚本里的 `ip -n "$NS" link add wg0 type wireguard`
# 换成先在每个 netns 内启动 wireguard-go wg0（用户态实现）的写法
```

若 `ip netns add` 失败（多为受限容器，`CLONE_NEWNET` 被禁），**停止并报告**，
不要在没有命名空间隔离的宿主上直接改 PSK：那会影响你正在使用的网络。

---

## 1. 任务 A：验证 manifest 在两种行尾配置下都通过

**为什么**：review v2 §5.5 记录旧 manifest 在任何单一检出上都无法通过（37 条按 LF blob
取哈希、5 条按 CRLF 渲染取哈希、1 条自指、1 条指向不存在的 `evidence.zip`）。
v3 改为对"CRLF 归一化为 LF 后的内容"取 SHA-256，声称与检出配置无关。这一条要在
Linux 上被独立复核，而不是只在作者的 Windows 机器上宣称。

```bash
cd <repo>
python3 tools/verify_manifest.py            # 期望：exit 0，最后一行 "0 failed"
echo "exit=$?"

# 模拟 Windows 检出（core.autocrlf=true）：把全部文本文件转成 CRLF 后再校验
python3 - <<'EOF'
import pathlib
root = pathlib.Path(".")
n = 0
for p in root.rglob("*"):
    if not p.is_file() or ".git" in p.parts:
        continue
    b = p.read_bytes()
    if b"\x00" in b:            # 跳过二进制（pdf/csv 之外的少量二进制）
        continue
    if b"\r\n" not in b:
        p.write_bytes(b.replace(b"\n", b"\r\n"))
        n += 1
print("converted to CRLF:", n)
EOF

python3 tools/verify_manifest.py            # 期望：仍然 exit 0，"0 failed"
git checkout -- .                           # 还原工作区（若已有未提交改动，改用 git stash）
```

**必须产出**（写进 `RESULTS.md`）：两次 `verify_manifest.py` 的完整输出、转换的文件数、
以及 `git status --porcelain` 在还原后是否为空。

**判定**：两次都 `0 failed` → 通过。若 CRLF 之后出现失败，说明归一化没有生效，
把失败的条目原样贴出来，这是需要修的缺陷，不要修改 manifest 去迁就。

---

## 2. 任务 B：E1 —— PSK 写入是否使已安装的 keypair 失效（**已执行**）

**结果**：写入后 **178.7 s** 断流；断流时握手已 3 min 1 s（keypair 在写入前约 2 s 安装），
故落点是 keypair 自身的 180 s 期限而非写入时刻；恢复共享 PSK 后隧道立即恢复。
日志 `experiments/results/e1_20261213T121548.log`，判定行 `VERDICT: b`。

### 2.1 执行时修掉的四个脚本 bug（已改在 `e1_psk_swap.sh` 里）

1. `listen-port` 必须写在 `peer` 之前——`peer` 之后的参数全按 peer 解析；
2. `wg set` 不装路由（只有 `wg-quick` 才装），必须自己 `ip route add`；
3. 路由要在接口 `up` 之后加，否则 `Device for nexthop is not up`；
4. 首次 initiation 常丢，不能 `sleep 2` 就判定，须轮询 `latest-handshakes`。

**为什么**：这是论文最承重的假设（证据边界 §I-D、仿真假设、局限一节都点名它）。E1 只用一台机器：
两个 network namespace、一个 veth、两侧 WireGuard，**不需要 Rosenpass，也不需要第二台主机**。
脚本已备：`experiments/e1_psk_swap.sh`。

```bash
sudo ./experiments/e1_psk_swap.sh ./e1-out
echo "exit=$?"        # 期望 0（判定为 b）
```

脚本做的事：建立带共享 PSK 的隧道 → 只给 A 侧写入 B 侧不知道的 PSK → 逐秒 ping 计时 →
按 Δt 出结论 → 恢复共享 PSK 并确认隧道回来。日志落在 `e1-out/e1_<时间戳>.log`。

**判定**（脚本会打印 `VERDICT:` 一行）：

| VERDICT 前缀 | 含义 | 对论文的影响 |
| --- | --- | --- |
| `a:` Δt < 1 s | PSK 写入立刻使 keypair 失效 | 假设被证伪，§III 的时序结论要整体回退 180 s |
| `b:` 0 < Δt ≤ 185 s | 断流发生在 keypair 自己的 180 s 期限 | 假设成立，论文的派生结论升级为实测 |
| `c:` Δt > 185 s | 超期仍未断流 | 计时模型有误，需检查是否根本没触发重握手 |

**必须产出**：日志全文；`RESULTS.md` 中记录 Δt（保留一位小数）、`wg show wg0` 在断流时的
输出、以及恢复是否成功。若判定不是 `b`，明确写"E1 证伪了论文的假设"，并停在那里。

**注意**：脚本用 `persistent-keepalive 5` 保证有流量；不要为了"更快看到结果"把
REKEY/REJECT 常量改小——那会改变被测对象。

---

## 3. 任务 C：E2 —— 杀掉 Rosenpass 进程后数据面是否仍然转发（**已执行**）

**结果**：SIGKILL 后存活端 **170.2 s** 擦除并写入不再匹配的值；隧道又转发 **120.3 s**
（两端值已不同），总计 **290.4 s** 后断流；两端 daemon 在默认 verbosity 下日志共 **0 字节**。
结论：单端崩溃**确实会**造成中断（推翻旧模型"可用性不受影响"），且不可归因。
日志 `experiments/results/e2_20261213T124309.log`。

### 3.4 执行时的两个坑

1. 未清场的残留 netns / daemon 会让后续每次运行都以 `File exists` 失败——脚本现在先 `pkill` 再删 namespace；
2. **两端都配 `endpoint` 会各发起一次握手**，两个会话竞争，两端可能装到不同 OSK，PSK 永不相等。
   只让一端主动发起（B 的 `[[peers]]` 不写 `endpoint`），这也正是源码角色不对称的用法。

### 3.5 仍未做

无。E5（两次连续写入的保序性）已完成，见 §5；E4 的加强版（多偏移、双向、重复试验、
双端 keypair 状态与 AEAD 计数）仍属"更强的证据"，论文按现有证据收窄了表述。

**为什么**：E2 检验"冻结"状态：控制面死掉后内核继续按自己的时钟重握手，隧道保持可用，
而组合年龄 κ 无界增长且无人上报。E2 需要 Rosenpass 二进制；仓库不分发二进制。

### C.1 取得 v0.2.3 的 Rosenpass

发行页有 x86-64 的预编译包，优先用它；**不要为了绕过网络问题换 tag**。

```bash
# 预编译（4.6 MB）
curl -L --fail -o rp023.tar \
  https://github.com/rosenpass/rosenpass/releases/download/v0.2.3/rosenpass-x86_64-linux-0.2.3.tar
sha256sum rp023.tar   # 53158a8c339e3be1a9520b91c33a9e83eab05ea49af346cdb7e6eec522f2318b
rm -rf rpx && mkdir rpx && tar -xf rp023.tar -C rpx    # -> rpx/bin/{rosenpass,rp}
sudo install -m755 rpx/bin/rosenpass /usr/local/bin/rosenpass
sudo install -m755 rpx/bin/rp /usr/local/bin/rp
rosenpass --version   # 期望 0.2.3
```

**跑实验的机器不能出网时**，只在"能出网的机器上下载"这一步换地方，其余完全一样：下载同一个
URL、核对上面的 sha256、把 4.6 MB 的文件送进去（scp / 共享目录 / U 盘都行），再解包安装。

```bash
# 在能出网的机器上
curl -L --fail -o rp023.tar <同一个 URL> && sha256sum rp023.tar
scp rp023.tar lab@<host>:/tmp/
# 在实验机上
mkdir -p ~/dist && mv /tmp/rp023.tar ~/dist/ && ls -l ~/dist/
```

注意 `rp` 没有 `--version`（它只认 `genkey|pubkey|exchange`）；判断版本用 `rosenpass --version`。

从源码构建仍然可行（需要网络与 Rust，产物是 `target/release/rosenpass`）：

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
. "$HOME/.cargo/env"
git clone https://github.com/rosenpass/rosenpass.git
cd rosenpass && git checkout 512fe426be9281366d92a910d391fe8ddd72bd10
cargo build --release
```

**版本钉定很重要**：论文的所有行号引用都相对 `512fe42`。若只能用别的版本，
在 `RESULTS.md` 里写明实际 commit，并声明结论只在该 commit 上可比。

### C.2 搭两命名空间与隧道

沿用 E1 的拓扑（A: 10.99.1.1/32，B: 10.99.1.2/32，各一个 `wg0`，两侧共享同一个 PSK 文件），
但**两侧都启动 Rosenpass**，让它按 120 s 周期把 OSK 写进 `wg set ... preshared-key`：

```bash
# 每个 netns 内各跑一个进程；-v 用默认（Quiet），以复现"默认不可观测"
ip netns exec wg-e2-a rosenpass exchange <配置> &
ip netns exec wg-e2-b rosenpass exchange <配置> &
sleep 300                     # 让它完成至少两轮刷新
ip netns exec wg-e2-a wg show wg0 preshared-keys   # 记录：PSK 非全零且在变
```

### C.3 记录基线，然后 SIGKILL

```bash
# 基线：连续记录 10 分钟，每 10 s 一次
for i in $(seq 1 60); do
  date -u +%H:%M:%S
  ip netns exec wg-e2-a wg show wg0 latest-handshakes
  ip netns exec wg-e2-a wg show wg0 preshared-keys
  ip netns exec wg-e2-a ping -c 1 -W 1 10.99.1.2 >/dev/null && echo up || echo DOWN
  sleep 10
done | tee baseline.log

sudo pkill -9 -f rosenpass        # 只杀 A 侧；B 侧保留，观察不对称
date -u +%H:%M:%S > kill.time

# 观察 30 分钟（论文声称 24 h 内隧道不掉；30 分钟足以证伪，不足以证实）
for i in $(seq 1 180); do ... done | tee after-kill.log
```

**判定**：

| 观察 | 结论 |
| --- | --- |
| 隧道全程 up，`latest-handshakes` 继续前进，PSK 不再变化 | 与论文一致：冻结态存在，κ 在增长而无人上报 |
| 隧道在 180 s 内 DOWN | 与论文矛盾（可能是别的路径在擦除 PSK），记录并停下来分析 |
| 有任何日志行报告了"刷新失败" | 与"默认静默"矛盾，记录该行原文 |

**必须产出**：`baseline.log`、`after-kill.log`、`kill.time`、两侧 `wg show` 的完整快照、
以及 `RESULTS.md` 中的三句话结论（隧道是否保持、PSK 是否停止变化、有无上报）。
**不要**声称观察了 24 h；把实际观察时长写清楚，并注明论文的 24 h 数字来自仿真而非本实验。

---

## 4. 任务 D：E3 —— 封住 Rosenpass 的 UDP 端口（**已执行**）

**结果**：两端 PSK 匹配后，**在接收侧**丢弃 UDP/9999，两端会话都在 **170.9 s** 后退役并各自写入
随机值（两端值**不同**）；隧道继续转发 **119.7 s**，**290.5 s** 后断流；断流点是**最后一次成功
握手后 180.8 s**（keypair 自身期限，不是封端口时刻）；解封后 **5.1 s** 恢复；两端日志 0 字节。
日志 `experiments/results/e3_20261213T132206.log`。

### 4.1 触发方式必须只在接收侧

第一次运行用 `iptables -I OUTPUT -p udp --dport 9999 -j DROP`（连**出向**一起打掉），结果 initiator
在 `T_stale`≈120 s 就以 `Operation not permitted (os error 1)` 退出。原因已单独验证：在本内核上，
本地生成的 UDP 包被 DROP 时 `sendto(2)` 返回 **EPERM**，而 Rosenpass 0.2.3 让发送错误直接冒泡出
事件循环。于是 initiator 根本走不到自己的擦除，解封后也没人再发起握手。

所以：**封端口 = 收不到，不是发不出**。正式运行只在 `INPUT --dport 9999` 上丢弃，`sendto` 全部成功。
被弃用的那次运行留在 `experiments/results/negative/` 并附说明——两者的差别是"daemon 还在不在"。

### 4.2 为什么断流比封端口晚 290 s 而不是 180 s

封端口只挡住 RP 的 UDP/9999，**WireGuard 自己的握手仍能成功**：在擦除发生之前两端 PSK 依旧匹配，
WG 会按 `REKEY_AFTER_TIME` 正常重钥匙。实测"最后一次成功握手"就落在封端口之后约 110 s，
断流因此在 `最后一次握手 + 180 s`。这也是论文 Table IX 的 E3 预测写成"相对最后一次握手"而非
"相对封端口"的原因。

### 4.3 E4（**已执行**）：窗口拉宽、两端同写、按偏移取对照

**结果**：`tc netem delay 700ms` 两侧把在途窗口从亚毫秒拉到约 1.4 s；同一个强制握手，在不写、
+0.6 s 写、+1.0 s 写、握手后再写四种情形下分别耗时 **1.41 / 1.44 / 6.50 / 1.41 s**。
窗口内写入多花的 **5.09 s** 恰好是一个重传间隔（`REKEY_TIMEOUT`），之后自愈，无半开状态、
无静默 AEAD 失败；实验结束后隧道正常转发。日志 `experiments/results/e4_20261213T134244.log`。

**两个必须做对的地方**：

1. **两端同写同一个值**。只写一端等于制造 PSK 不一致，此后每次握手都失败，隧道一直不通——
   那是"不一致"，不是"竞态"。我们的第一版探针就犯了这个错，结论全部作废。
2. **强制握手会带走 A 的 keypair**（只能靠删/加 peer 触发），所以跨组比较的量是
   "从强制 initiation 到下一次完成握手"的时间，而不是隧道在线时长。

## 5. 任务 E（可选，但强烈建议）：复核可复现性

```bash
# 仿真：两次运行应字节一致（约 11 s）
cd data && python3 sim_v2.py --out-dir /tmp/run1 && python3 sim_v2.py --out-dir /tmp/run2
sha256sum /tmp/run1/*.csv /tmp/run2/*.csv | sort | awk '{print $1}' | uniq -c
# 期望：每个哈希出现两次

python3 sim_v2_sensitivity.py            # 扩展丢包网格（p=40%/50%），约 3 s

# 表格与图（图需要 matplotlib）
cd ../paper && python3 tables/make_tables.py && python3 tables/make_numbers.py
python3 figures/make_figures.py
pdflatex -interaction=nonstopmode main.tex && bibtex main && pdflatex -interaction=nonstopmode main.tex
pdftotext main.pdf - | grep -c $'\f'      # 期望 22
```

**必须产出**：CSV 哈希对比结果、`git status --porcelain`（应当只有 `main.pdf` 与
生成的 `*.tex`，若完全一致则应为空）、PDF 页数。

---

## 6. 交付物清单（缺一不可）

1. `RESULTS.md`（新建，仓库根目录），包含：
   - 环境段：发行版、内核、`wg --version`、Python 版本、是否 root；
   - 任务 A/B/C/D 各一节：命令、原始输出、判定、以及"是否与论文一致"；
   - 一段"偏差清单"：任何与论文预期不符的观察，逐条列出，不解释原因。
2. `e1-out/e1_*.log`、`e2/baseline.log`、`e2/after-kill.log`、`e2/kill.time`。
3. 若产生了新文件，重跑 `python3 tools/build_manifest.py` 并 `python3 tools/verify_manifest.py`，
   两者输出贴进 `RESULTS.md`。
4. 一次 commit，消息格式：`experiments: E1/E2 results from <host> on <date>`。

## 7. 禁止事项

- 不要修改论文正文里的任何数字或结论去迎合实验结果；实验与论文不一致时，改论文是作者的决定。
- 不要把 E1/E2 之外的推断写进 `RESULTS.md`（比如"因此部署是安全的"）。
- 不要为了得到 `b:` 而反复重跑直到出现期望值；一次运行，如实记录。
- 不要在非隔离网络环境（宿主默认命名空间）上做 PSK 改写实验。

---

## 5. E5（**已执行**）：两次连续写入是否保序

论文 §III-C 列了三条可能让接口停留在旧值的路径：(i) `wg set` 非零退出（有日志、不重试）、
(ii) 两次写入重叠、代码里没有串行化保证、(iii) 成功记录在子进程退出后才写，日志顺序不等于写入顺序。
(i) 与 (iii) 可从源码读出；(ii) 不能——它取决于内核与调度。

```bash
sudo ./experiments/e5_wgset_order.sh 200      # 200 次/变体，约 1 分钟
```

- **做法**：同一 namespace 内，按 Rosenpass 的方式（把 base64 键管道到 `/dev/stdin`）背靠背写 A、B 两个值，
  再读回 `wg show wg0 preshared-keys`。若最终值是 A，则较旧的写入获胜，路径 (ii) 成立。
  变体 2 在第一次写入的子进程前加 50 ms 延迟，人为拉宽重叠。
- **判定**：两个变体都 0 次越序 → 只能说"本次 N 次试验未观察到"，上界约 1/(2N)；
  出现越序 → 论文必须带上这个数字，并把 §III-C 的"没有可依赖的串行化"升级为"实测会越序"。
- **禁止**：为了让结论好看而调大/调小延迟重跑；把"未观察到"写成"不存在"。

**结果（2026-12-14，lab VM：Ubuntu 24.04 / 内核 6.8.0-155 / wg-tools 1.0.20210914）**：

| 变体 | 旧值获胜 | 说明 |
|---|---|---|
| 1 背靠背（无人工延迟） | 77/200、84/200（合计 161/400 = 40.25%） | 两次写入同时启动，谁后应用由 fork/调度决定 |
| 2 首个写入延迟 50 ms | 200/200、200/200 | 方向对照：后**应用**的写入获胜，与请求顺序无关 |

两次干净运行的日志是 `experiments/results/e5/e5_run2_20261214T080601.log` 与
`e5_run3_20261214T080643.log`；`make_numbers.py` 把 `e5/*.log` 全部汇总（分子分母分别相加），
所以再跑一次会提高样本量，而不是悄悄替换已写进论文的数字。

**脚本自身踩过的两个坑（已修，重装环境时不要退回旧版）**：

1. `ip -n <ns> wg set ...` 不是合法命令——`ip` 没有 `wg` 对象，必须
   `ip netns exec <ns> wg set ...`，否则第一条配置命令就退出。
2. peer 的公钥不能等于本机 wg0 自己的公钥：`wg` 会以退出码 0 **静默丢弃**这条 peer，
   于是 `wg show ... preshared-keys` 永远为空，表现成"写入没落地"。脚本现在生成两对独立密钥。

**怎么读这个数**：变体 1 是代码相关的那个——两次写入背靠背、没有任何东西给它们排序；
变体 2 只是方向对照。设备每 120 s 才写一次，真实重叠需要一个慢子进程，所以窗口窄；
但窗口是"无保护"而不是"有界"：日志里两次写入都返回成功，运维看不出接口最终留的是哪个值。

## 6. 仿真侧的自动断言

```bash
python data/test_semantics.py        # 退出码 0 = 5 条不变量在 7 个脚本上全部成立
```

- 它驱动 `sim_v3.simulate_pair` 的**同一条代码路径**，只把信道换成脚本科目的投递序列。
- 7 个脚本覆盖：无丢失、首个 InitHello 丢失、首个/连续 RespHello 丢失、首个/连续 InitConf 丢失、
  首个相位吃掉大半个窗口、以及混合。
- 负对照：同一组脚本用 `semantics="perstage"` 再跑一遍，必须在 5 条不变量里至少违反 1 条
  （当前是 3 个脚本各违反 A1、A2）。若负对照全过，说明测试没有分辨力，脚本退出码非 0。
- 判据是源码的两处调用点（`protocol.rs` L740、L811–812）与 `protocol.rs` L767 那条**与代码不符**的注释；
  不是运行 Rust。
