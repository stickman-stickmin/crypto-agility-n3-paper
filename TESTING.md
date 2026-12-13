# 测试说明：在一台 Linux 云主机上完成尚未完成的实验

本文件面向**拿到整个仓库的自动化代理**（人或 AI），说明要做什么、怎么做、必须产出什么、
以及什么情况下必须停下来而不是猜。

三条命令的总原则：**报告实际输出，不修饰结论**。任何一项如果结果与论文预期不符，
照原样记录（论文的 §VI-C 与 Limitations 已经为"假设被证伪"留了位置），不要为了
让数字好看而重跑、筛选或改写。

---

## 0. 环境与前置检查

推荐 Ubuntu 22.04/24.04，root 或免密 sudo，能 `modprobe wireguard`。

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

## 2. 任务 B：E1 —— PSK 写入是否使已安装的 keypair 失效

**为什么**：这是论文最承重的假设（§I-D、§VI-C、§VIII 都点名它）。E1 只用一台机器：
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

## 3. 任务 C：E2 —— 杀掉 Rosenpass 进程后数据面是否仍然转发

**为什么**：E2 检验"冻结"状态：控制面死掉后内核继续按自己的时钟重握手，隧道保持可用，
而组合年龄 κ 无界增长且无人上报。E2 需要 Rosenpass 二进制；仓库不分发二进制。

### C.1 取得 v0.2.3 的 Rosenpass

```bash
# 方式一：预编译（若发行页提供对应架构的二进制，优先）
#   下载后核对版本： ./rosenpass --version   期望包含 0.2.3 或能从 tag 对应

# 方式二：从源码构建（需要网络与 Rust）
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
. "$HOME/.cargo/env"
git clone https://github.com/rosenpass/rosenpass.git
cd rosenpass && git checkout 512fe426be9281366d92a910d391fe8ddd72bd10
cargo build --release
# 产物：target/release/rosenpass，以及 wg 集成所需的 exchange 配置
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

## 4. 任务 D（可选，但强烈建议）：复核可复现性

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

## 5. 交付物清单（缺一不可）

1. `RESULTS.md`（新建，仓库根目录），包含：
   - 环境段：发行版、内核、`wg --version`、Python 版本、是否 root；
   - 任务 A/B/C/D 各一节：命令、原始输出、判定、以及"是否与论文一致"；
   - 一段"偏差清单"：任何与论文预期不符的观察，逐条列出，不解释原因。
2. `e1-out/e1_*.log`、`e2/baseline.log`、`e2/after-kill.log`、`e2/kill.time`。
3. 若产生了新文件，重跑 `python3 tools/build_manifest.py` 并 `python3 tools/verify_manifest.py`，
   两者输出贴进 `RESULTS.md`。
4. 一次 commit，消息格式：`experiments: E1/E2 results from <host> on <date>`。

## 6. 禁止事项

- 不要修改论文正文里的任何数字或结论去迎合实验结果；实验与论文不一致时，改论文是作者的决定。
- 不要把 E1/E2 之外的推断写进 `RESULTS.md`（比如"因此部署是安全的"）。
- 不要为了得到 `b:` 而反复重跑直到出现期望值；一次运行，如实记录。
- 不要在非隔离网络环境（宿主默认命名空间）上做 PSK 改写实验。
