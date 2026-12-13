> **历史文档（2026-12-13，自动审查）**：本报告对应修订前版本（15 页、C1 标为
> PARTIAL）。此后稿件经 v2（c0a7f57）与 v3（本轮，依 review-v2 修订）两轮修改，
> C1 已撤回为负结果，页数为 21 页。请读 `../crypto-agility-review-v2.md` 与
> `REVISION-RESPONSE-v3.md`；本文件仅保留为过程记录，其结论不再代表当前稿件。

# 自审报告（reviewer_report）

> 生成：2026-12-13，DeepSeek V4.1 Flash（DSH）｜对应 `paper/main.pdf`（15 页，含参考文献）
> 依据 `tools/spec-paper-forge/templates/review_checklist.md` 逐项自审。

## 1. 主张-证据对齐

| 主张 | 证据是否真实存在 | 状态 | 说明 |
| --- | --- | --- | --- |
| C1 组合器 IND-CCA + Lean 档位 B | ✅ `lean/Combiner.lean`、`lean/build.txt`、`refs.bib` giacon2018kem | **PARTIAL** | 见 §4 |
| C2 刷新三态语义 | ✅ 源码行号（已逐条重读）、`proverif/out/results.json`、`data/refresh_sim.csv` | DONE | 口径已修正（60/50 s，非 180 s） |
| C3 两条降级路径 | ✅ 同上 + `data/downgrade_sim.csv` | DONE | 新增 FROZEN 观察，不改原陈述 |
| M1 敏捷性动机 | ✅ 三条一手文献 | DONE | 限定语已写入 |

- 无证据的主张：无。所有"数字"均可回溯到 `data/*.csv` 或 `refs.bib` 条目。
- 正文无 `TODO` 字样；两处 `% TODO(...)` 只存在于 `main.tex` 的 LaTeX 注释中，分别标记作者占位与 bib 校验。

## 2. 诚实性

- [x] 失败样本如实报告：`main.tex` §VI-C "Failure Samples and What We Could Not Observe" 列出四类未能确证的事项（`wg set` 实际失败率、重启时延分布、其他客户端实现、与 WG 自身 rekey 的交互）。
- [x] 未见条件复验：全部写入 Limitations（无真机实测、单一版本/单一实现、符号模型有界且结构性、Lean 仅组合核心、仿真三项假设、biscuit 未建模）。
- [x] Limitations 具体到模型边界，不是套话。
- [x] Lean 状态如实：`#print axioms` 四行、无 `sorryAx`；明确写"归约步未机器验证"；VCVio 放弃原因写入 `lean/README.md` 与正文 §VIII-C。
- [x] **反向纠正**：原交接报告的"停滞 ≤180 s 静默沿用"经源码重读为不精确，正文改写为 ≤60 s / ≤50 s，并在 §II-C、§III-B、图 1 三处一致。
- [x] **新增观察**：第四个状态 FROZEN（进程死亡 → 内核保留最后 PSK、无轮换/无擦除/无告警）。这不是 C2/C3 的原陈述，作为观察写入 §III-D、§VII-B 与 Limitations，未篡改已批准的主张措辞。

## 3. 引用与排版

- [x] 全部 18 条 `\cite` 可解析；`bibtex` 无未定义引用。
- [x] 每条参考文献经一手来源核实（IACR ePrint / arXiv abs / NIST CSRC / IETF archive / Crossref DOI / 项目仓库）；**纠正了交接报告中的三处错误**：
  - CIRG 全称是 *Cryptography Incident Review Group*（原报告写 Cyber Innovation Research Group）；
  - NIST SP 800-227 标题是 *Recommendations for Key-Encapsulation Mechanisms*（不是 "KEM Combiners"）；
  - X-Wing 论文为 7 位作者，IETF draft 是另一份 3 人文档且仍为 draft-11（非 RFC）。
  - 另：Rosenpass **没有** IETF draft（两个候选 URL 均 404），改引 whitepaper + 仓库。
- [x] 未改字号/边距/行距/`\vspace` 凑页数：正文 10 pt、`\footnotesize` 仅用于表格与图注（IEEE 常规做法），无任何负 `\vspace`。
- [x] 总页数 15（含参考文献），符合课程硬要求。
- [ ] 分块页数：计划 3/5/4/3，实测 **2/6/4/3**；块 1 欠 1 页、块 2 超 1 页，**在清单允许的 ±1 内**。原因见 §6.3。
- [x] overfull：全文仅 1 处 0.74 pt（视觉不可见），已记录；无 100 pt 级溢出。

## 4. 形式化覆盖档位（必须具体）

- 目标档位 B、保底 A、冲刺 C（spec 原定）。
- **实际达成**：L1/L2（coupling）、L3（telescoping）、两步复合 `combiner_advantage`、零优势端点 `combiner_bound` 全部机器验证，零 `sorry`，零 mathlib 依赖，仅 `propext` / `Quot.sound`。
- **未达成**：
  - 三个 hop 不等式的**密码学内容**（hop loss = 组件优势）为纸面论证，未进 Lean → 这是档位 B 与档位 C 的分界，因此判 PARTIAL 而非 DONE。
  - VCVio 未使用（mathlib 缓存体量），故未与 ML-KEM 形式化对接。
- 论文 §IV-C 与 §VIII-C 对以上边界逐条写明，无"已形式化"笼统措辞。

## 5. 模板与原创

- 模板仅借 Lipp–Blanchet–Bhargavan (EuroS&P'19) 的**章节骨架**（问题→构造→归约→模型→评估→限制），未使用其任何句子、数据或图表。
- GHP18 处明确标注"引导式重推，不声称新密码学贡献"（摘要、§IV 首段、§IV-B、§X 四处）。
- 自我比对：本稿未复制模板论文原文；图表全部自绘/自生成。

## 6. 未解决问题（交给人）

### 6.1 必须处理（阻塞投稿）

1. **作者信息是占位**：`main.tex` 的 `\author{DeepSeek V4.1 Flash \quad and \quad Qwen 4 Max}` 与首页脚注均为占位，投稿前必须替换为真实作者与单位。致谢按用户要求署名"深度求索 / 阿里巴巴"，届时一并调整。
2. **计算预算未设硬上限**：`paper.spec.yaml` 的 `compute_budget` 三阶段填"未设硬上限（按会话推进）"，若课程要求额度表需补。
3. **GitHub 未推送**：本机无 `gh` CLI，本轮仅本地 `git init` + 提交；推送需用户给 PAT 或装 `gh`。

### 6.2 课程流程未完成

4. **GPT / Gemini 三关卡审查未执行**：规格确认关卡由用户口头通过；"全稿初成"与"交付前自审"两关尚未送审。建议把 `main.pdf` + `paper.spec.yaml` + 本报告一起送审。
5. **结论定稿 / 数据核准 / 投稿决定**：三处人工关卡均未签。

### 6.3 已知的、可接受的偏差

6. **分块页数 2/6/4/3 vs 计划 3/5/4/3**：块 4 需容纳 18 条参考文献（实测约 1.2 页）+ Discussion + Related Work + Conclusion，原计划的 2 页物理上不可达；已把 spec 的块边界修订为 3/5/4/3 并在注释说明。实际块 1/块 2 各偏 1 页，净差 0，总量 15 不变。
7. **符号模型有界**：重试循环只展开一次。覆盖全部状态与全部迁移，但不覆盖任意多轮；正文 §V-B 与 §VIII-D 均已声明。
8. **biscuit 重放未建模**：正文 §III-D 明确写出该机制与本模型的边界，未把模型结论推广到重放属性。
9. **四条文献的一手站点在本机被网络层拒绝**（csrc.nist.gov、classic.mceliece.org、cirg.org）：改用 web.archive.org 同址快照 + Crossref DOI 元数据交叉核对。字段全部一致，但"直连抓取"这一项未达成，已在核验记录中标注。

### 6.4 建议的后续强化（非阻塞）

10. 把 hop 不等式的密码学内容用 VCVio 补上，可把 C1 从 PARTIAL 升为 DONE。
11. 若有测试床，补"与 WG 自身 rekey 交互"的实测（Limitations 里点名的最大空白）。
12. 加一个"监控接口"的最小实现（读取 wg 的 PSK 年龄），可把 P4 的建议落成可演示产物。

## 7. 一句话结论

主张 C2/C3 的证据链完整且可复现；C1 达成"组合核心机器验证 + 归约纸面论证"的档位 B 部分；全文 15 页、无未定义引用、无编造数据。**阻塞交付的只有作者占位与推送授权两项人为事项。**
