# 数据契约（protocol）

**唯一权威是 `scripts/state.py` 的校验逻辑。** 本文档是它的可读说明；两者不一致时，以脚本行为为准，并应修本文档。

所有产出都是纯文本（`.json` / `.md` / `.jsonl`），无数据库、无外部依赖。

---

## 会话目录

每个问题（每次对话）一个会话，互不覆盖：

```
<cwd>/.inquiry/
├── active                    # 一行：当前会话名
└── sessions/
    └── <YYYYMMDD-HHMM>-<slug>/
        ├── frame.json
        ├── log.jsonl
        ├── solution.json
        ├── solution.md       # 由 render 生成，不手改
        └── evidence/
            └── <id>.json     # 一条证据一个文件
```

`--dir` 指工作目录；脚本总在 `<dir>/.inquiry/sessions/<会话>/` 下操作。

会话解析优先级：`--session <名或唯一前缀>` > `active` 指针 > 名字排序最新 >
报错（不猜）。`init` 不覆盖已有会话；同分钟同名自动加 `-2`、`-3`。

---

## frame.json

```json
{
  "schema": 2,
  "version": 1,
  "question": "原始问题",
  "state": "framing | freeze_pending | frozen",
  "triage": {
    "verdict": "discover | construct",
    "arbiter": "谁/什么东西能判定对错；construct 时为 null",
    "reason": "为什么这么判",
    "at": "ISO8601"
  },
  "elements": [
    {
      "id": "E1",
      "label": "given | verify | questionable",
      "claim": "这个元素断言什么（一句话，可被检验）",
      "basis": "为什么它在框里（结构性说明，不是论证）",
      "sources": [{"ref": "evidence/e1-a.json", "at": "2026-01-01", "trust": "high"}],
      "counterexamples": ["已知反例"],
      "note": "执行器/设计器的备注"
    }
  ],
  "relations": [
    {
      "from": "E1", "to": "E2",
      "type": "supports | contradicts | supersedes | requires",
      "note": "",
      "source": "来源标识",
      "trust": "high | medium | low",
      "at": "ISO8601"
    }
  ],
  "freezes": [
    {
      "id": "F1",
      "round": 1,
      "minor": false,
      "rationale": "为什么这时冻结",
      "axes": {"round": 1, "events_since_freeze": 0,
               "attacks_total": 9, "hits_total": 1, "hit_rate": 0.111,
               "hits_last_audit": 1},
      "window_events": 8,
      "window_note": "约 2 轮",
      "signal": "具体到什么算失败信号出现",
      "unfreeze_action": "信号出现后做什么",
      "proposal_seq": 7,
      "proposed_at": "ISO8601",
      "approved_at": "ISO8601 | null",
      "approved_by": "auditor | null",
      "audit_ref": 123,
      "unfrozen_at": "ISO8601 | null",
      "unfrozen_by": "auditor | null",
      "invalidated_at": "ISO8601 | null",
      "invalidated_by_audit": 130,
      "amendments": [
        {"at": "ISO8601", "by": "designer",
         "fields": {"signal": "新信号"}, "before": {"signal": "旧信号"}, "note": "…"}
      ]
    }
  ],
  "delivered_at": "ISO8601 | null",
  "delivered_note": "",
  "delivered_sha256": "交付那一刻 solution.json 的指纹 | null"
}
```

**`schema` 的意义**：缺省视为 1。schema 1 的旧会话只出**警告**（W），不判失败——
因为旧契约里那些字段本来就不存在，事后判错等于把历史产物全废。新会话一律
`schema: 2`，全部硬判。

### 硬约束

| 编号 | 约束 | 为什么 |
|---|---|---|
| I1 | `triage.verdict` ∈ {discover, construct}；discover 必须写 `arbiter` | 分诊判错会让整层空转 |
| I2 | 每个元素 `label` 必填且合法；`claim` 非空；`id` 唯一；关系两端必须存在 | 三档标签决定走哪个环，缺了环就乱 |
| I3 | `state` ∈ 三态 | — |
| I4 | `freeze_pending` / `frozen` 时，当前冻结必须齐 `rationale`、`axes`、`window_events`、`signal`、`unfreeze_action` | 缺 `signal` 的冻结＝没有退出机制 |
| I5 | `frozen` 必须 `approved_by = "auditor"`，且 `audit_ref` 指向存在的日志条目，该条目 `result = pass` 且无 `hit` | 冻结不能被设计者自证；**minor 不再豁免** |
| I6 | `construct` + `frozen` 时，审计必须跑满 9 条攻击 | 构造式的独立性靠「换方法」，不跑清单就没有方法 |
| I7 | （`--final`）每条断言要有 `elements` 锚定与非空 `sources`；必须有 `boundary`；`sources[].ref` 必须是真实存在的文件 | 断言级锚定与边界是交付的必要件；文件名写错＝追溯链断在第一环 |
| I8 | 全日志哈希链连续、seq 递增 | 追加写靠结构，不靠自律 |
| I9 | 证据 `supports` 必须指向存在的元素；每个 `given`/`verify` 元素必须有 ≥1 份证据声明支持；证据必须带 `ts` 与 `cmd` | 证据锚点悬空时，「支持」只是修辞 |
| I10 | `axes` 里的 `attacks_total`/`hits_total`/`hit_rate` 必须等于按日志（`proposal_seq` 之前）重算的结果 | 自报数字是第一个可伪造点 |
| I11 | `freeze_pending` 下，`proposal_seq` 之后的事件数 ≤ `window_events` | 「观察窗」不可核时它只是措辞 |
| I12 | 每个 `measure` 事件的 `sha256` 必须与文件当前指纹一致；声明了 `supports` 的证据必须有 `measure` 事件 | 证据被改过，追溯链就断了 |
| I13 | （`--final`）`sufficiency.refutation` 必须是 `{seq_from, seq_to, attacks, hits}`，且数字与日志重算一致 | 「我构造了 N 次推翻尝试」必须能被别人数出来 |
| I14 | （`--final`）必须已 `deliver` | 「跑完」和「交付」必须可区分 |
| I15 | 审计判 `fail` 时，已生效的冻结必须**立刻**转为 `freeze_pending` 并清空 `approved_by`/`audit_ref`，记 `invalidated` 事件 | 命中之后还挂着「已批准」，等于命中不产生后果 |
| I16 | 会话图出边必须可拉取：`depends` 走传递闭包（≤3 层），任一条 `dangling`/`broken`/`too_deep` 判错；`reference` 不传递，只警告；`pending` 在 framing 下警告、终检时判错；`kind` 必须存在于注册表 | 「依赖子框」如果没人核，就只是措辞——和 `refutability` 是同一类病 |

---

## log.jsonl

一行一条，只追加。每条：

```json
{"seq": 1, "ts": "ISO8601", "actor": "main|designer|executor|auditor",
 "op": "init|triage|freeze_proposed|amend|measure|audit|freeze_approved|invalidated|unfrozen|link_added|link_revoked|delivered|note",
 "payload": {}, "prev": "上一行的 hash | null", "hash": "sha256(canonical(entry 去掉 hash))"}
```

- `canonical` = `json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",",":"))`
- `prev` 串成链；任一行的内容被改，`check` 会在该行报「哈希不匹配」，后续行报「prev 不匹配」
- 结论：**事后改写预测是不可能的**，所以「可重放」不是承诺，是可验证的

这条是「分权靠结构不靠自律」的落地。

---

## solution.json

```json
{
  "version": 1,
  "question": "…",
  "answer": "一段话的结论（可选，但交付时建议有）",
  "claims": [
    {
      "id": "C1",
      "text": "可辩护的最小断言",
      "elements": ["E1", "E2"],
      "sources": [{"ref": "evidence/e1-a.json", "at": "2026-01-01", "trust": "high"}],
      "counterexamples": ["已知反例"]
    }
  ],
  "boundary": ["这条结论在什么条件下成立"],
  "known_counterexamples": ["目前最接近推翻它的东西"],
  "sufficiency": {
    "marginal_gain": "框内边际收益是否趋零",
    "refutability": "我构造过哪些推翻尝试（人读的描述）",
    "transferable": "第三方拿同样材料能否独立得出同一结论",
    "refutation": {"seq_from": 4, "seq_to": 21, "attacks": 27, "hits": 3}
  }
}
```

### 为什么 `refutability` 旁边还要 `refutation`

`refutability` 是给人读的话（「我搜了 3 条反例，0 命中」），**无法核**：
写过 4 轮 6 次，日志里是 5 轮 7 次，两者可以差一整轮而没人发现。

`refutation` 是给机器核的数：seq 区间 + 攻击数 + 命中数。`check --final` 按这个
区间去日志里重数，对不上就报 I13。**形容词换成数字，可辩护性才落地。**

### 断言链的含义

`claims[].text` 是给人看的；`claims[].elements` 是给机器验的。

- 每条断言指向 ≥1 个框元素 → 证据有落点
- 每个元素挂着来源 → 落点可追溯

**少了 `elements`，答案和证据就只是并列的两个东西**，评估时无法验证「这句话凭什么」。这是本技能存在的核心理由之一。

---

## 会话图（跨会话的边）

`frame.json` 只有一层元素，会话之间**没有嵌套**。层级不在框里，而在会话之间的
边上——每个会话仍是扁平的框 + 唯一的冻结链，审查单位始终等于冻结单位。

### 边是日志事件，不是字段

边存进 `log.jsonl`，不存 `frame.json`，也不另立 `links.json` 文件：

```json
{"op": "link_added",  "payload": {"link": "L1", "kind": "depends",
  "to_session": "20261104-1347-xxx", "to_claim": "C2",
  "from_element": "E3", "note": "这条边支撑 E3"}}
{"op": "link_revoked", "payload": {"link": "L1", "reason": "该依赖不再必要"}}
```

为什么是事件而不是字段：**「可随时修改」必须同时是「可追溯修改」**。就地改一个
`links` 数组会绕过哈希链，于是「这张图的现状」变成不可验证的。改成追加一条
`link_revoked`，现状＝按顺序折叠得到的视图，历史仍逐条可查。

链接 id（`L1`、`L2`…）**撤销后不复用**——复用一个 id 会让「这条边当初是什么」
失去唯一指称。

### kind 注册表（两格契约）

| kind | transitive | severity | 含义 |
|---|---|---|---|
| `depends` | ✓ | error | 我这条结论成立的必要条件；跟着闭包，破了就红 |
| `reference` | ✗ | warn | 我去看过、供参考；不跟闭包，破了只提示 |

新增 kind 必须**当场声明这两格**，否则 `link` 直接拒收。这不是格式要求：不声明
「要不要跟闭包」「破了算不算红」，这个 kind 就没法被脚本核——又回到了「核不了
的档位等于措辞」。

### 拉取校验（读，不写）

`check` / `links` / `verify` 都**去目标会话里读**当前状态，不信任加边那一刻的快照：

| 结果 | 判据 | `depends` | `reference` |
|---|---|---|---|
| `satisfied` | 目标已 `delivered`、`state=frozen`、`solution.json` 指纹与 `delivered_sha256` 一致、（若指定）断言存在 | 通过 | 通过 |
| `pending` | 目标存在但未交付 | framing 下警告，终检判错 | 警告 |
| `dangling` | 目标会话 / 断言不存在 | 判错 | 警告 |
| `broken` | 已交付但事后被解冻、或 `solution.json` 被改动 | 判错 | 警告 |
| `too_deep` | 闭包超过 3 层 | 判错 | —（不传递） |

**为什么 `broken` 要分「被解冻」和「被改动」两种**：交付是快照。子框交付后如果
又 `unfreeze` 改框，它原来的结论就不再成立；如果 `solution.json` 被直接改写，
指纹立刻对不上。两种都得算断链，否则「交付」只是「某个时刻看起来交付了」。

**为什么 `pending` 要区分阶段**：framing 时先挂依赖、再让子框交付，是正常节奏；
但如果一路带着 `pending` 走到 `deliver`，那就是拿没验证的东西当已验证。所以同一
个状态在 framing 下警告、在终检时判错。

### 环与深度

- `link add` 时在 `depends` 子图上做 DFS 环检测，成环直接拒收——不把递归爆栈留给
  `check`。`reference` 不参与环检测（它不进闭包，A→B、B→A 同时存在也不构成环）。
- 闭包深度上限 `DEPTH_CAP = 3`。理由是**成本乘法**不是性能：每层都要读目标目录、
  算指纹，3 层已经是 8 倍量级的读，再深就该拆成显式会话而不是更长的链。

### `verify`：交付之后谁来看

`deliver` 之后没有任何东西会主动重跑校验。`verify` 是**只读**的重放：

```
python3 <skill>/scripts/state.py verify --dir . --session 20261104-1347-xxx
```

它按当前磁盘状态重算所有 `depends`（含闭包），有断链则退出码 1，且**不写任何
东西**（不动日志、不改状态）。这让「已交付结论是否仍成立」变成一个可以随时问的
问题，而不是靠人记得回头看。

它的局限要写明白：**没人跑就等于没做。** 没有定时任务、没有守护进程，`verify`
只在你调用时生效。

---

## 状态转移

| 从 | 到 | 触发 | 谁 |
|---|---|---|---|
| — | `framing` | `init` | 主 agent |
| `framing` | `freeze_pending` | `freeze` | 设计器 |
| `freeze_pending` | `frozen` | `approve`（要求：最近一轮 audit pass 且 0 命中；观察窗未用尽） | 审查者 |
| `frozen` → `freeze_pending` | 审计判 `fail` | **自动撤销批准**（`approved_by`/`audit_ref` 清空，记 `invalidated`） | 审查者 |
| `freeze_pending` | `framing` | `unfreeze` | 审查者 |
| `frozen` | `frozen` | `amend`（只改 rationale/signal/unfreeze_action/窗口，记 before/after） | 设计器 |
| `frozen` | `framing` | `unfreeze` | 审查者（改框的唯一入口） |
| `frozen` | `frozen` | `deliver`（终检通过后） | 主 agent |

非法转移一律报错退出，不写日志、不改状态。

**两条关键方向**：

- `frozen` 下**再提一个新冻结是非法**的。旧的 `--minor` 允许设计器自批一个新
  冻结顶掉旧的，等于「用一张新纸盖住旧账」；现在只有 `amend` 改元数据，要动框
  只能 `unfreeze`。
- 审计 `fail` **反向撤销**已生效的批准。以前 fail 只是记一笔，冻结照旧生效——
  审查者的否决权形同虚设。

---

## 权力表

| 动作 | 设计器 | 执行器 | 审查者 | 主 agent |
|---|---|---|---|---|
| 建框 / 改元素 | ✅ | ❌ | ❌ | ❌ |
| 提议冻结 | ✅ | ❌ | ❌ | ❌ |
| 冻结后改元数据（amend） | ✅ | ❌ | ❌ | ❌ |
| 确认冻结 | ❌ | ❌ | ✅ | ❌ |
| 解冻 | 提议 | ❌ | ✅ | ❌ |
| 重构框 | ✅（解冻后） | ❌ | ❌ | ❌ |
| 记录证据指纹（measure） | ❌ | ✅ | ❌ | ❌ |
| 逐元素证据 | ❌ | ✅ | ❌ | ❌ |
| 审计（含撤销批准） | ❌ | ❌ | ✅ | ❌ |
| 交付（deliver） | ❌ | ❌ | ❌ | ✅（机械装配） |
| 写最终交付 | ❌ | ❌ | ❌ | ✅（机械装配） |
| 追加日志 | ✅ | ✅ | ✅ | ✅ |

`approve` / `unfreeze` 在脚本里接受任意 `actor` 值（脚本无从鉴别身份）。**这是已知的弱项**：身份靠流程约束，不靠脚本。真要加强，需要外部 agent 隔离（见 SKILL.md 的委派三条）。

---

## 充分性三问的适用层

| 判据 | 含义 | 用在哪一层 |
|---|---|---|
| 边际收益趋零 | 再加一块碎片不改变答案 | **仅框内**。它在框层失效——见下 |
| 可反驳 | 我构造过推翻尝试且失败 | 框层 + 框内 |
| 可移交 | 第三方能否独立得出同结论 | 交付前 |

**为什么边际收益在框层失效**：边际收益的估计本身是框的函数。框错时，你估出的是「错框下的收益」，而且往往很高——因为你在给一个错框疯狂填细节，看起来非常充实。这是构造式的反向信号。所以框层用**反例命中率**（`a3`）代替，不用边际收益。
