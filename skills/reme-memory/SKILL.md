---
name: reme-memory
description: Query QwenPaw agents' accumulated experience and memory, and write agent memory notes into ReMe vaults. Use when the task needs historical decisions, lessons learned, domain notes, or personal preferences recorded by any QwenPaw agent (e.g. a travel assistant, developer, QA helper), or when you want to persist a durable note into an agent's workspace memory. First locate the right agent with scripts/qwenpaw_agents.py, then search its memory with scripts/reme_search.py --agent <id> "<query>". Writes go through scripts/reme_write.py, which uses a writable ReMe instance so frontmatter/atomic-write/indexing match QwenPaw's own memory writer.
---

# QwenPaw Agent Memory Query & Write

You bridge into **QwenPaw** (the local open-source agent framework) to consult or update the experience stored by its agents. Each QwenPaw agent keeps an isolated memory: `MEMORY.md`, daily notes under `memory/YYYY-MM-DD*.md`, topic notes under `memory/YYYY-MM-DD/<topic>.md`, plus a ReMe index (`mem_metadata/`) built by QwenPaw itself.

Memory is **per-agent**. Always resolve which target you mean before searching or writing.

## 记忆区分原则（2026-11-01 用户明确）

**默认记忆区包含所有记忆。**

- **默认记忆区** = agent 工作区的 `memory/` + `digest/`（QwenPaw 内置 `memory_search` 的检索范围）。**所有记忆都在这里**：agent 自身长期记忆、用户偏好、一般性项目知识。
- **检索决策顺序**：
  1. `memory_search` —— 默认记忆区，覆盖所有记忆，永远第一优先；
  2. 默认记忆区无果，才用 `reme_search.py --agent <id>` 跨 agent 外求其他智能体的经验。
- **写入同理**：个人观察写自己工作区（`--agent`）。

## When to use

- **Search**: a task needs historical decisions, lessons learned, domain knowledge, or user preferences that may have been recorded by a QwenPaw agent.
- **Write**: the user explicitly asks to record a durable note ("记下来/更新记忆/保存这个结论"), or a project task produces a canonical fact worth persisting to the agent's workspace memory.

## Workflow — Search

1. **Locate the agent** (if not already known):
   ```bash
   python3 scripts/qwenpaw_agents.py            # list all agents + memory size
   python3 scripts/qwenpaw_agents.py <keyword>  # find by id/name/description
   ```
   Choose the agent whose domain matches the query. If several match, prefer the one with larger memory, or ask the user.

2. **Search that agent's memory**:
   ```bash
   python3 scripts/reme_search.py --agent <agent_id> "<query>"
   ```
   Examples:
   ```bash
   python3 scripts/reme_search.py --agent travel-assistant "签证材料清单"
   python3 scripts/reme_search.py --agent small_reactor "标准规范检索"
   ```

3. **Interpret the result**. Output is ReMe's own retrieval (BM25 keyword + vector RRF fusion — identical logic to QwenPaw's `memory_search`), with entries like:
   ```
   ========== memory/2026-10-09/qwenpaw-workbuddy-interop.md:14-90 [score=5.2706] ==========
   ```
   The path and line range let you open the source file for full context if needed.

## Workflow — Write

Use **scripts/reme_write.py** to persist a note with ReMe-quality writing (frontmatter + atomic write + ingest + reindex). The target is an agent's workspace memory:

```bash
# Write into an agent's workspace memory
python3 scripts/reme_write.py --agent <agent_id> \
    --name <frontmatter name> --description <summary> \
    --content "<markdown body>" [--path memory/notes/<topic>.md]
```

- `--path` defaults to `memory/notes/note.md`; the write workflow does **not** create daily notes or the `memory/YYYY-MM-DD.md` index page (that's `daily_write`'s job; we use plain `write`). Use theme files under `memory/notes/<topic>.md` (or any vault-relative path) instead.
- The script writes, ingests the new file, and reindexes automatically (BM25 + vector if embedding is configured). Use `--no-index` to skip ingest/reindex for pure recording.

## Scripts

| Script | Purpose |
|---|---|
| `scripts/qwenpaw_agents.py` | List/find QwenPaw agents (id, name, description, memory size). `--json` for machine-readable output, `--root` to override workspaces root. |
| `scripts/reme_search.py` | Search a ReMe memory index. `--agent <id>` (required); `--root` overrides workspaces root; `--limit N` caps results. Read-only. |
| `scripts/reme_write.py` | Write a note into an agent workspace (`--agent`). Writable ReMe instance: frontmatter, atomic write, ingest, reindex. `--no-index` skips indexing. |

## Constraints & notes

- **Read is zero-write**: `reme_search.py` opens the ReMe index read-only and never starts the `index_update_loop` background job — safe to run while QwenPaw is active. It only uses the `reme` Python package (no `qwenpaw` import), so cold start is ~1–2s.
- **Write is explicit**: `reme_write.py` constructs a writable ReMe instance but still has no background write jobs — it writes, ingests, reindexes, then exits. Use it deliberately, not in a loop.
- **Python environment**: the scripts need the QwenPaw runtime's Python (where `reme-ai` is installed), e.g. `/data/apps/miniforge3/envs/py312/bin/python`. Use that interpreter or a venv containing `reme-ai`.
- **Index freshness**: search results come from the persisted ReMe index. Writes you just made are indexed immediately; QwenPaw's own background index may lag on other files — acceptable for experience/advice queries.
- **Agent id vs workspace dir**: `--agent` accepts the agent id (e.g. `travel-assistant`) or the workspace directory name. The script resolves it under the workspaces root.
- **Privacy**: output may include personal notes. Do not paste memory contents into channels that should not see them.
