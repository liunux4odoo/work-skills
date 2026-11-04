#!/usr/bin/env python3
"""inquiry 状态机守卫。

只做三件事：建工作区、校验不变量、追加写日志。
不做判断 —— 判断属于 skill 里的三个角色（设计器 / 执行器 / 审查者）。

用法见 SKILL.md，数据契约见 references/protocol.md。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = ".inquiry"
SESSIONS = "sessions"
ACTIVE = "active"
SESSION = None  # 由 main() 按 --session 设置；None 表示「自动解析」

LABELS = ("given", "verify", "questionable")
STATES = ("framing", "freeze_pending", "frozen")
VERDICTS = ("discover", "construct")
REL_TYPES = ("supports", "contradicts", "supersedes", "requires")
SCHEMA = 2
FREEZE_KEYS = ("id", "round", "rationale", "window_events", "signal", "unfreeze_action")
FREEZE_KEYS_V1 = ("id", "round", "rationale", "window", "signal", "unfreeze_action")
AXES_KEYS = ("round", "events_since_freeze", "attacks_total", "hits_total",
             "hit_rate", "hits_last_audit")
AXES_KEYS_V1 = ("round", "budget_used", "counterexample_hit_rate")
AMEND_KEYS = ("rationale", "signal", "unfreeze_action", "window_events", "window_note")
EVIDENCE_META = ("ts", "cmd")

# 会话图的边类型注册表：每个 kind 必须声明这两格，否则不知道它该不该核
KIND_POLICY = {
    "depends": {"transitive": True, "severity": "error",
                "desc": "父框某元素/断言成立的必要条件；跟着闭包，破了就红"},
    "reference": {"transitive": False, "severity": "warn",
                  "desc": "我去看过，供参考；不跟着闭包，只提示悬空"},
}
DEPTH_CAP = 3
ATTACK_IDS = (
    "a1_misplacement",
    "a2_absurd_premise",
    "a3_counterexample",
    "a4_boundary",
    "a5_alternative_frame",
    "a6_circularity",
    "a7_coverage",
    "a8_staleness",
    "a9_trigger_health",
)
ATTACK_RESULTS = ("hit", "miss", "skipped")


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def die(msg: str, code: int = 2):
    print("ERROR: " + msg, file=sys.stderr)
    raise SystemExit(code)


def _root(d) -> Path:
    return Path(d).resolve() / ROOT


def _sessions_dir(d) -> Path:
    return _root(d) / SESSIONS


def _resolve(d, session=None) -> Path:
    """把「工作目录」解析成某个会话目录。

    优先级：显式 --session（支持唯一前缀）> active 指针 > 按名字排序的最新会话。
    """
    sd = _sessions_dir(d)
    if session:
        p = sd / session
        if p.is_dir():
            return p
        if sd.is_dir():
            cands = sorted(x for x in sd.iterdir() if x.is_dir() and x.name.startswith(session))
            if len(cands) == 1:
                return cands[0]
            if len(cands) > 1:
                die("会话名有歧义: " + session + "（候选: " + ", ".join(x.name for x in cands) + "）")
        die(f"找不到会话: {session}（用 list 查看）")
    ap = _root(d) / ACTIVE
    if ap.exists():
        name = ap.read_text(encoding="utf-8").strip()
        if name and (sd / name).is_dir():
            return sd / name
    if sd.is_dir():
        cands = sorted(x for x in sd.iterdir() if x.is_dir())
        if cands:
            return cands[-1]
    die("没有会话：先跑 init")


def paths(d: str):
    sdir = _resolve(d, SESSION)
    return sdir, sdir / "frame.json", sdir / "log.jsonl", sdir / "solution.json"


def slugify(text: str, limit: int = 24) -> str:
    out: list = []
    for ch in str(text).strip():
        if ch.isalnum() or ch in "-_":
            out.append(ch)
        elif out and out[-1] != "-":
            out.append("-")
    s = "".join(out).strip("-_")
    if len(s) <= limit:
        return s or "session"
    cut = s[:limit]
    i = max(cut.rfind("-"), cut.rfind("_"))
    if i > 0 and i >= limit // 2:
        cut = cut[:i]
    return cut.strip("-_") or "session"



def load_json(p: Path, hint: str = ""):
    if not p.exists():
        die(f"缺少 {p}" + (f"（{hint}）" if hint else ""))
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        die(f"{p} 不是合法 JSON: {e}")


def save_json(p: Path, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_frame(d: str):
    _, fp, _, _ = paths(d)
    return load_json(fp, "先跑 init")


def current_freeze(frame):
    fr = frame.get("freezes") or []
    return fr[-1] if fr else None


def schema_of(obj) -> int:
    return int(obj.get("schema") or 1) if isinstance(obj, dict) else 1


# ---------------------------------------------------------------- 派生量（不许手填）


def audit_stats(sdir: Path, freeze_id: str = None, before_seq: int = None) -> dict:
    """从日志机械计算攻击统计；任何 freeze 自报的数字都必须与它一致。

    before_seq 给定时只统计该 seq 之前的审计（用于「提议时刻」快照）。
    """
    attacks = hits = last_hits = 0
    hit_ids: set = set()
    last_ids: set = set()
    rounds = 0
    for e in _read_log_at(sdir):
        if before_seq is not None and (e.get("seq") or 0) >= before_seq:
            continue
        if e.get("op") != "audit":
            continue
        p = e.get("payload") or {}
        if freeze_id and p.get("freeze") != freeze_id:
            continue
        rows = p.get("attacks") or []
        rounds += 1
        attacks += len(rows)
        h = sum(1 for x in rows if x.get("result") == "hit")
        hits += h
        last_hits = h
        last_ids = {x.get("id") for x in rows}
        hit_ids |= {x.get("id") for x in rows if x.get("result") == "hit"}
    return {"rounds": rounds, "attacks": attacks, "hits": hits,
            "hit_rate": (hits / attacks) if attacks else 0.0,
            "hits_last_audit": last_hits, "hit_ids": sorted(hit_ids),
            "last_ids": sorted(last_ids)}


def events_count(sdir: Path, after_seq: int = 0) -> int:
    return sum(1 for e in _read_log_at(sdir) if (e.get("seq") or 0) > after_seq)


def evidence_paths(sdir: Path) -> list:
    ed = sdir / "evidence"
    if not ed.is_dir():
        return []
    return sorted(p for p in ed.iterdir() if p.is_file())


# ---------------------------------------------------------------- 会话图（外置账本）


def current_links(sdir: Path) -> list:
    """折叠日志里的 link_added / link_revoked，得到当前生效的出边。

    边不落 frame.json，也不落独立的 links 文件——它们就是日志事件。
    这样哈希链自动覆盖账本，「随时可改」＝追加一条撤销，而不是就地改写。
    """
    live = {}
    for e in _read_log_at(sdir):
        op, p = e.get("op"), (e.get("payload") or {})
        lid = p.get("link")
        if not lid:
            continue
        if op == "link_added":
            live[lid] = dict(p, seq=e.get("seq"), ts=e.get("ts"))
        elif op == "link_revoked":
            live.pop(lid, None)
    return [live[k] for k in sorted(live)]


def _session_dir(sdir: Path, name: str) -> Path:
    return sdir.parent / name


def _target_state(sdir: Path, lk: dict) -> tuple:
    """拉式读取目标会话，回答「这条边今天还成立吗」。不写任何目标目录。"""
    t = _session_dir(sdir, lk.get("to_session") or "")
    if not t.is_dir():
        return "dangling", f"目标会话不存在: {lk.get('to_session')}"
    tf = t / "frame.json"
    if not tf.exists():
        return "dangling", "目标会话缺 frame.json"
    try:
        tfm = json.loads(tf.read_text(encoding="utf-8"))
    except Exception:
        return "dangling", "目标 frame.json 读不出来"
    if not tfm.get("delivered_at"):
        return "pending", "目标会话尚未交付"
    if tfm.get("state") != "frozen":
        return "broken", f"目标 state={tfm.get('state')}（交付后被解冻或撤销批准）"
    sp = t / "solution.json"
    if not sp.exists():
        return "broken", "目标会话缺 solution.json"
    want = tfm.get("delivered_sha256")
    if want:
        got = hashlib.sha256(sp.read_bytes()).hexdigest()
        if got != want:
            return "broken", "目标 solution.json 在交付后被改动（指纹不符）"
    claim = lk.get("to_claim")
    if claim:
        try:
            sol = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            return "dangling", "目标 solution.json 读不出来"
        if claim not in [c.get("id") for c in (sol.get("claims") or [])]:
            return "dangling", f"目标断言 {claim} 在交付内容里不存在"
    return "satisfied", ""


def _reaches(sdir: Path, name: str, seen=None) -> bool:
    """沿 depends 边 DFS，判断能否走到 name（用于加边时的环检测）。"""
    if sdir.name == name:
        return True
    seen = seen or set()
    if sdir.name in seen:
        return False
    seen.add(sdir.name)
    for lk in current_links(sdir):
        if lk.get("kind") != "depends":
            continue
        t = _session_dir(sdir, lk.get("to_session") or "")
        if t.is_dir() and _reaches(t, name, seen):
            return True
    return False


def evaluate_links(sdir: Path, depth: int = 0, seen=None, via: str = "") -> list:
    """拉式校验：本会话所有出边 + depends 的传递闭包（depth ≤ DEPTH_CAP）。

    reference 不跟随——它是阅读痕迹，不是义务。
    """
    seen = set(seen or ()) 
    out = []
    for lk in current_links(sdir):
        kind = lk.get("kind")
        st, detail = _target_state(sdir, lk)
        out.append({"link": lk.get("link"), "kind": kind, "to": lk.get("to_session"),
                    "claim": lk.get("to_claim"), "src": lk.get("from_element"),
                    "state": st, "detail": detail, "depth": depth, "via": via})
        if not KIND_POLICY.get(kind, {}).get("transitive"):
            continue
        target = _session_dir(sdir, lk.get("to_session") or "")
        if not target.is_dir() or target.name in seen:
            continue
        if depth + 1 > DEPTH_CAP:
            out.append({"link": lk.get("link"), "kind": kind, "to": lk.get("to_session"),
                        "claim": lk.get("to_claim"), "src": lk.get("from_element"),
                        "state": "too_deep",
                        "detail": f"依赖链已超 {DEPTH_CAP} 层（{via}{lk.get('link')}）",
                        "depth": depth + 1, "via": via})
            continue
        out += evaluate_links(target, depth + 1, seen | {sdir.name},
                              via=(via + "→" if via else "") + (lk.get("to_session") or ""))
    return out


def _supports_of(p: Path) -> list:
    if p.suffix.lower() != ".json":
        return []
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw = []
    if isinstance(d, dict):
        v = d.get("supports")
        if isinstance(v, str):
            raw = [x.strip() for x in v.replace("，", ",").split(",") if x.strip()]
        elif isinstance(v, list):
            raw = [str(x).strip() for x in v]
        for it in (d.get("citations") or []) if isinstance(d.get("citations"), list) else []:
            if isinstance(it, dict) and it.get("supports"):
                v2 = it["supports"]
                if isinstance(v2, str):
                    raw += [x.strip() for x in v2.replace("，", ",").split(",") if x.strip()]
    return [x for x in raw if x]


def evidence_anchor_report(sdir: Path, ids: list) -> tuple:
    """返回 (errors, warnings)：evidence → 框元素的锚点是否双向自洽。"""
    errs, warns = [], []
    idset = set(ids)
    supported: set = set()
    for p in evidence_paths(sdir):
        sup = _supports_of(p)
        dangling = sorted({x for x in sup if x not in idset})
        if dangling:
            errs.append(f"I9 证据 {p.name} 声明支持不存在的框元素: " + ", ".join(dangling))
        supported |= {x for x in sup if x in idset}
    return errs, warns, supported


# ---------------------------------------------------------------- 日志哈希链


def _read_log_at(sdir: Path):
    lp = sdir / "log.jsonl"
    if not lp.exists():
        return []
    out = []
    for i, line in enumerate(lp.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as e:
            die(f"log.jsonl 第 {i} 行不是合法 JSON: {e}")
    return out


def _append_log_at(sdir: Path, actor: str, op: str, payload):
    lp = sdir / "log.jsonl"
    entries = _read_log_at(sdir)
    prev = entries[-1]["hash"] if entries else None
    seq = (entries[-1]["seq"] + 1) if entries else 1
    entry = {"seq": seq, "ts": now(), "actor": actor, "op": op,
             "payload": payload, "prev": prev}
    entry["hash"] = hashlib.sha256(canon(entry).encode()).hexdigest()
    with lp.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_log(d: str):
    return _read_log_at(_resolve(d, SESSION))


def append_log(d: str, actor: str, op: str, payload):
    return _append_log_at(_resolve(d, SESSION), actor, op, payload)


def _check_chain_at(sdir: Path) -> list[str]:
    errs = []
    prev = None
    expect = 1
    for e in _read_log_at(sdir):
        seq = e.get("seq")
        if seq != expect:
            errs.append(f"I8 seq 断裂：期望 {expect}，实际 {seq}")
        if e.get("prev") != prev:
            errs.append(f"I8 seq {seq} 的 prev 不匹配（历史被改写）")
        body = {k: v for k, v in e.items() if k != "hash"}
        if hashlib.sha256(canon(body).encode()).hexdigest() != e.get("hash"):
            errs.append(f"I8 seq {seq} 哈希不匹配（内容被改写）")
        prev = e.get("hash")
        expect = (seq or 0) + 1
    return errs


def check_chain(d: str) -> list[str]:
    return _check_chain_at(_resolve(d, SESSION))


# ---------------------------------------------------------------- 不变量校验


def check_frame(d: str, frame, final: bool = False) -> tuple:
    """返回 (errors, warnings)。errors 让 check 失败；warnings 只提示。"""
    errs, warns = [], []
    sdir = paths(d)[0]
    sch = schema_of(frame)
    tri = frame.get("triage") or {}
    if tri.get("verdict") not in VERDICTS:
        errs.append("I1 未分诊：triage.verdict 必须是 discover/construct（先跑 triage）")
    elif tri["verdict"] == "discover" and not str(tri.get("arbiter") or "").strip():
        errs.append("I1 discover 必须写明 triage.arbiter（谁裁决）；写不出就说明其实没有")

    els = frame.get("elements") or []
    if not els and frame.get("state") != "framing":
        errs.append("I2 框里没有任何元素，不能冻结")

    ids = []
    for e in els:
        eid = e.get("id")
        if not eid:
            errs.append("I2 有元素缺 id")
            continue
        if eid in ids:
            errs.append(f"I2 元素 id 重复: {eid}")
        ids.append(eid)
        if e.get("label") not in LABELS:
            errs.append(f"I2 元素 {eid} 的 label 非法: {e.get('label')}（必须 given/verify/questionable）")
        if not str(e.get("claim") or "").strip():
            errs.append(f"I2 元素 {eid} 的 claim 为空")
        if not str(e.get("basis") or "").strip():
            errs.append(f"I2 元素 {eid} 缺 basis（为什么它在框里）")

    for i, r in enumerate(frame.get("relations") or [], 1):
        for k in ("from", "to"):
            if r.get(k) not in ids:
                errs.append(f"I2 关系 #{i} 的 {k} 指向不存在的元素: {r.get(k)}")
        if r.get("type") not in REL_TYPES:
            errs.append(f"I2 关系 #{i} 的 type 非法: {r.get('type')}")

    st = frame.get("state")
    if st not in STATES:
        errs.append(f"I3 state 非法: {st}")

    cur = current_freeze(frame)
    logs = read_log(d)
    if st in ("freeze_pending", "frozen"):
        if cur is None:
            errs.append(f"I4 没有冻结记录却处于 {st}")
        else:
            fkeys = FREEZE_KEYS if sch >= 2 else FREEZE_KEYS_V1
            akeys = AXES_KEYS if sch >= 2 else AXES_KEYS_V1
            for k in fkeys:
                if cur.get(k) in (None, "", []):
                    errs.append(f"I4 冻结 {cur.get('id')} 缺 {k}")
            ax = cur.get("axes") or {}
            for k in akeys:
                if ax.get(k) is None:
                    errs.append(f"I4 冻结 {cur.get('id')} 缺 axes.{k}")

            # ---- I11：观察窗（提议后最多允许多少条事件）
            if sch >= 2 and st == "freeze_pending":
                used = events_count(sdir, cur.get("proposal_seq") or 0)
                win = cur.get("window_events")
                if win is not None and used > int(win):
                    errs.append(f"I11 观察窗用尽：{cid} 提议后已过 {used} 条事件 > window_events={win}"
                                "（必须先解冻或重新提议，不许硬批）")

    pl = {}
    if st == "frozen" and cur is not None:
        # minor 冻结不再豁免审计：任何冻结都必须有 auditor 的 pass 审计
        bad = []
        if cur.get("approved_by") != "auditor":
            bad.append("I5 frozen 必须由 auditor 批准（设计器不能自证）")
        ref = cur.get("audit_ref")
        rows = [e for e in logs if e.get("seq") == ref]
        if not rows:
            bad.append("I5 audit_ref 为空或指向不存在的日志条目")
        else:
            pl = rows[0].get("payload") or {}
            if rows[0].get("op") != "audit":
                bad.append("I5 audit_ref 指向的条目不是审计")
            if pl.get("result") != "pass":
                bad.append("I5 审计结果不是 pass")
            if any(x.get("result") == "hit" for x in (pl.get("attacks") or [])):
                bad.append("I5 审计有攻击命中却仍被批准")
        if tri.get("verdict") == "construct":
            present = {x.get("id") for x in (pl.get("attacks") or [])}
            missing = [a for a in ATTACK_IDS if a not in present]
            if missing:
                bad.append("I6 构造式审计未跑满攻击清单，缺: " + ", ".join(missing))
        if sch >= 2:
            errs += bad
        else:
            warns += ["W " + x + "（旧 schema，无法强制）" for x in bad]

    if st == "freeze_pending" and cur is not None and cur.get("approved_by"):
        errs.append("I5 状态是 freeze_pending 却已有 approved_by")

    # ---- I10：每一条冻结记录的自报派生量都要与日志一致（不许手填）
    for fr in frame.get("freezes") or []:
        fid = fr.get("id")
        ax = fr.get("axes") or {}
        stats = audit_stats(sdir, fid, before_seq=fr.get("proposal_seq"))
        bad = []
        for key, real in (("attacks_total", stats["attacks"]),
                          ("hits_total", stats["hits"]),
                          ("hits_last_audit", stats["hits_last_audit"])):
            if ax.get(key) is not None and ax[key] != real:
                bad.append(f"I10 冻结 {fid} 自报 {key}={ax[key]}，日志实际 {real}")
        if ax.get("hit_rate") is not None and abs(float(ax["hit_rate"]) - stats["hit_rate"]) > 1e-6:
            bad.append(f"I10 冻结 {fid} 自报 hit_rate={ax['hit_rate']:.3f}，"
                       f"日志实际 {stats['hit_rate']:.3f}")
        legacy = ax.get("counterexample_hit_rate")
        if legacy is not None and abs(float(legacy) - stats["hit_rate"]) > 1e-6:
            bad.append(f"I10 冻结 {fid} 自报 counterexample_hit_rate={legacy}，"
                       f"日志实际 {stats['hit_rate']:.3f}")
        if sch >= 2:
            errs += bad
        else:
            warns += ["W " + x + "（旧 schema，无法强制）" for x in bad]

    # ---- I9：证据锚点双向自洽 + 证据元数据 + measure 指纹
    ids = [e.get("id") for e in els if e.get("id")]
    aerrs, _, supported = evidence_anchor_report(sdir, ids)
    if sch >= 2:
        errs += aerrs
        need = [e.get("id") for e in els if e.get("label") in ("given", "verify")]
        missing = [x for x in need if x not in supported]
        if missing:
            errs.append("I9 这些 given/verify 元素没有任何证据声明支持: " + ", ".join(missing))
        for p in evidence_paths(sdir):
            if p.suffix.lower() != ".json":
                continue
            try:
                d2 = json.loads(p.read_text(encoding="utf-8"))
            except Exception as ex:
                errs.append(f"I9 证据 {p.name} 不是合法 JSON: {ex}")
                continue
            for k in EVIDENCE_META:
                if not str(d2.get(k) or "").strip():
                    errs.append(f"I9 证据 {p.name} 缺元数据 {k}（必须记下何时、用什么命令产出）")
    else:
        warns += aerrs

    measured = {}
    for e in logs:
        if e.get("op") != "measure":
            continue
        p = e.get("payload") or {}
        ref = p.get("evidence")
        if not ref or not p.get("sha256"):
            errs.append(f"I12 measure 事件 seq={e.get('seq')} 缺 evidence 或 sha256")
            continue
        measured[Path(ref).name] = p.get("sha256")
        fp = sdir / ref if (sdir / ref).exists() else sdir / "evidence" / Path(ref).name
        if not fp.is_file():
            (errs if sch >= 2 else warns).append(f"I12 measure 引用的证据不存在: {ref}")
        else:
            now_sum = hashlib.sha256(fp.read_bytes()).hexdigest()
            if now_sum != p["sha256"]:
                (errs if sch >= 2 else warns).append(
                    f"I12 证据 {ref} 在 measure 之后被改动（指纹不符，追溯链断）")
    if sch >= 2:
        for p in evidence_paths(sdir):
            if p.suffix.lower() == ".json" and _supports_of(p) and p.name not in measured:
                errs.append(f"I12 证据 {p.name} 声明了 supports 却没有 measure 事件（不知道何时由谁产出）")

    errs += check_chain(d)

    # ---- I16：会话图的拉式校验（depends 走闭包算红，reference 只提示）
    try:
        rows = evaluate_links(sdir)
    except SystemExit:
        raise
    for r in rows:
        kp = KIND_POLICY.get(r["kind"] or "")
        tgt = (r["to"] or "") + (("#" + r["claim"]) if r.get("claim") else "")
        tag = f"I16 {r['link']}({r['kind']} → {tgt})"
        if r["depth"]:
            tag += f"[{r['depth']} 层, 经 {r['via']}]"
        if not kp:
            errs.append(tag + f": 未知 kind {r['kind']!r}（必须在 KIND_POLICY 里声明 transitive/severity）")
            continue
        if r["state"] == "satisfied":
            continue
        if kp["severity"] == "error":
            if r["state"] == "pending" and not final:
                warns.append(f"W {tag}: {r['detail']}（交付时会变成错误）")
            else:
                errs.append(f"{tag}: {r['detail']}")
        else:
            warns.append(f"W {tag}: {r['detail']}（reference 不影响交付）")

    return errs, warns


def check_final(d: str, frame, require_delivered: bool = True) -> tuple:
    errs, warns = [], []
    sdir, _, _, sp = paths(d)
    sch = schema_of(frame)
    sol = load_json(sp, "先写 solution.json")
    els = [e.get("id") for e in (frame.get("elements") or [])]
    claims = sol.get("claims") or []
    if not claims:
        errs.append("I7 solution.json 没有任何断言")
    for c in claims:
        cid = c.get("id") or "?"
        if not str(c.get("text") or "").strip():
            errs.append(f"I7 断言 {cid} 没有正文")
        refs = c.get("elements") or []
        if not refs:
            errs.append(f"I7 断言 {cid} 没有锚定到任何框元素（不是断言级锚定）")
        for r in refs:
            if r not in els:
                errs.append(f"I7 断言 {cid} 引用了不存在的框元素 {r}")
        srcs = c.get("sources") or []
        if not srcs:
            errs.append(f"I7 断言 {cid} 没有来源")
        for s in srcs:
            ref = s.get("ref") if isinstance(s, dict) else str(s)
            if ref and not (sdir / ref).exists():
                (errs if sch >= 2 else warns).append(
                    f"I7 断言 {cid} 的来源文件不存在: {ref}（追溯链在文件名处就断了）")
    if not (sol.get("boundary") or []):
        errs.append("I7 缺适用边界 boundary")
    suf = sol.get("sufficiency") or {}
    if not str(suf.get("refutability") or "").strip():
        errs.append("I7 sufficiency.refutability 为空（必须写明构造过哪些推翻尝试）")

    # ---- I13：推翻尝试必须用日志可核的数字，不是自评形容词
    rf = suf.get("refutation")
    if sch >= 2:
        if not isinstance(rf, dict):
            errs.append("I13 sufficiency.refutation 缺失：必须写 {seq_from, seq_to, attacks, hits}，"
                        "数字由 check 按日志重算比对")
        else:
            logs = _read_log_at(sdir)
            lo, hi = rf.get("seq_from"), rf.get("seq_to")
            rows = [e for e in logs if isinstance(lo, int) and isinstance(hi, int)
                    and lo <= (e.get("seq") or 0) <= hi]
            atk = sum(len((e.get("payload") or {}).get("attacks") or [])
                      for e in rows if e.get("op") == "audit")
            hit = sum(1 for e in rows if e.get("op") == "audit"
                      for x in ((e.get("payload") or {}).get("attacks") or [])
                      if x.get("result") == "hit")
            if atk == 0:
                errs.append("I13 refutation 声明的 seq 区间里没有任何审计记录")
            if rf.get("attacks") != atk:
                errs.append(f"I13 自报 attacks={rf.get('attacks')}，日志实际 {atk}")
            if rf.get("hits") != hit:
                errs.append(f"I13 自报 hits={rf.get('hits')}，日志实际 {hit}")
    elif isinstance(rf, dict):
        pass
    else:
        warns.append("W 缺 sufficiency.refutation（旧 schema 无法机械核对「推翻了几次」）")

    if sch >= 2 and require_delivered and not frame.get("delivered_at"):
        errs.append("I14 尚未交付：先跑 deliver 记录交付时刻（否则「跑完」和「交付」分不清）")
    return errs, warns


# ---------------------------------------------------------------- 命令实现


def cmd_init(a):
    """新建一个会话（每个问题一个会话，互不覆盖）。"""
    sd = _sessions_dir(a.dir)
    sd.mkdir(parents=True, exist_ok=True)
    if a.session:
        base = a.session
        if (sd / base).exists():
            die(f"会话已存在: {base}")
        name = base
    else:
        base = f"{datetime.now().strftime('%Y%m%d-%H%M')}-{slugify(a.question)}"
        name = base
        i = 2
        while (sd / name).exists():
            name = f"{base}-{i}"
            i += 1
    sdir = sd / name
    sdir.mkdir(parents=True)
    (sdir / "evidence").mkdir()
    frame = {"schema": SCHEMA, "version": 1, "question": a.question, "state": "framing",
             "triage": {"verdict": None, "arbiter": None, "reason": None, "at": None},
             "elements": [], "relations": [], "freezes": []}
    save_json(sdir / "frame.json", frame)
    save_json(sdir / "solution.json", {
        "schema": SCHEMA, "version": 1, "question": a.question, "answer": "",
        "claims": [], "boundary": [], "known_counterexamples": [],
        "sufficiency": {"marginal_gain": "", "refutability": "", "transferable": ""}})
    (_root(a.dir) / ACTIVE).write_text(name + "\n", encoding="utf-8")
    _append_log_at(sdir, "main", "init", {"question": a.question, "session": name})
    print(f"已建会话 {sdir}")
    print(f"active 指向 {name}")
    print("下一步：triage，然后由设计器写 frame.json 的 elements/relations")


def cmd_list(a):
    sd = _sessions_dir(a.dir)
    if not sd.is_dir():
        die("还没有任何会话（先跑 init）")
    ap = _root(a.dir) / ACTIVE
    active = ap.read_text(encoding="utf-8").strip() if ap.exists() else ""
    rows = []
    for p in sorted(x for x in sd.iterdir() if x.is_dir()):
        try:
            f = json.loads((p / "frame.json").read_text(encoding="utf-8"))
            st = f.get("state")
            q = f.get("question")
        except Exception:
            st, q = "?", "?"
        logs = _read_log_at(p)
        rows.append((p.name, st, len(logs), q))
    print(f"工作区: {sd}")
    print(f"active: {active or '（无）'}\n")
    print("| 会话 | 状态 | 日志 | 问题 |")
    print("|---|---|---|---|")
    for name, st, n, q in rows:
        mark = "* " if name == active else "  "
        print(f"| {mark}`{name}` | {st} | {n} | {q} |")



def cmd_triage(a):
    if a.verdict not in VERDICTS:
        die("--verdict 必须是 discover 或 construct")
    if a.verdict == "discover" and not str(a.arbiter or "").strip():
        die("判 discover 必须给 --arbiter（谁/什么能判定对错）。写不出就判 construct")
    f = load_frame(a.dir)
    f["triage"] = {"verdict": a.verdict, "arbiter": a.arbiter or None,
                   "reason": a.reason, "at": now()}
    save_json(paths(a.dir)[1], f)
    append_log(a.dir, "main", "triage", f["triage"])
    print(f"分诊已记录: {a.verdict}")
    if a.verdict == "discover":
        print("提醒：有裁决者的问题不必用本技能，真裁决者本身就是审查者")


def cmd_freeze(a):
    """提议冻结。axes 全部由日志计算，不接受手填。"""
    f = load_frame(a.dir)
    st = f.get("state")
    if st not in ("framing", "freeze_pending"):
        die(f"当前 {st} 不能提议冻结（frozen 下只能 amend 元数据，实质改动先 unfreeze）")
    if (f.get("triage") or {}).get("verdict") not in VERDICTS:
        die("先跑 triage")
    sdir = paths(a.dir)[0]
    if int(a.window_events) <= 0:
        die("--window-events 必须是正整数")
    prev = current_freeze(f) or {}
    prev_seq = prev.get("proposal_seq") or 0
    stats = audit_stats(sdir)
    n = len(f.get("freezes") or []) + 1
    fid = a.id or f"F{n}"
    fr = {"id": fid, "round": n, "minor": False,
          "rationale": a.rationale,
          "axes": {"round": n,
                   "events_since_freeze": events_count(sdir, prev_seq),
                   "attacks_total": stats["attacks"],
                   "hits_total": stats["hits"],
                   "hit_rate": round(stats["hit_rate"], 6),
                   "hits_last_audit": stats["hits_last_audit"]},
          "window_events": int(a.window_events),
          "window_note": a.window_note or "",
          "signal": a.signal, "unfreeze_action": a.unfreeze_action,
          "proposed_at": now(), "approved_at": None, "approved_by": None,
          "audit_ref": None}
    e = append_log(a.dir, "designer", "freeze_proposed",
                   {"freeze": fid, "window_events": int(a.window_events),
                    "signal": a.signal})
    fr["proposal_seq"] = e["seq"]
    f.setdefault("freezes", []).append(fr)
    f["state"] = "freeze_pending"
    save_json(paths(a.dir)[1], f)
    ax = fr["axes"]
    print(f"{fid} 已提议冻结；state=freeze_pending")
    print(f"  派生 axes（来自日志，不可手填）: round={ax['round']} "
          f"事件={ax['events_since_freeze']} 攻击={ax['attacks_total']} "
          f"命中={ax['hits_total']} 命中率={ax['hit_rate']:.3f} 上轮命中={ax['hits_last_audit']}")
    print(f"  观察窗: {ax['events_since_freeze']} 条已用 / {fr['window_events']} 条上限")
    if ax["hits_total"] and ax["hit_rate"] > 0:
        print(f"  提醒：命中率 {ax['hit_rate']:.3f} 不为零。构造式要趋零才收工，"
              "approve 会被拦到最近一轮全 miss 为止")
    print("下一步：审查者跑 audit（9 条攻击全报），全 miss 才能 approve")


def cmd_amend(a):
    """frozen 下只改元数据（rationale/signal/unfreeze_action/窗口），不新增冻结。"""
    f = load_frame(a.dir)
    if f.get("state") != "frozen":
        die(f"amend 只能在 frozen 下用（当前 {f.get('state')}）；实质改动请先 unfreeze")
    cur = current_freeze(f)
    if cur.get("approved_by") != "auditor":
        die(f"{cur.get('id')} 未被 auditor 批准，不能 amend")
    logs = [e for e in read_log(a.dir) if e.get("op") == "audit"
            and (e.get("payload") or {}).get("freeze") == cur["id"]]
    if not logs or (logs[-1].get("payload") or {}).get("result") != "pass":
        die("最近一次审计不是 pass，不能 amend（命中未清）")
    fields = {}
    for k in AMEND_KEYS:
        v = getattr(a, k, None)
        if v is not None:
            fields[k] = int(v) if k == "window_events" else v
    if not fields:
        die("没给要改的字段（可改: " + ", ".join(AMEND_KEYS) + "）")
    forbidden = {"elements", "relations", "claims", "round", "axes"}
    bad = [k for k in fields if k in forbidden]
    if bad:
        die("amend 不允许改: " + ", ".join(bad) + "（这些是实质改动，必须走 unfreeze）")
    before = {k: cur.get(k) for k in fields}
    cur.update(fields)
    cur.setdefault("amendments", []).append(
        {"at": now(), "by": "designer", "fields": fields,
         "before": before, "note": a.note or ""})
    save_json(paths(a.dir)[1], f)
    append_log(a.dir, "designer", "amended",
               {"freeze": cur["id"], "fields": list(fields), "note": a.note or ""})
    print(f"{cur['id']} 元数据已改: " + ", ".join(fields) + "（未新增冻结，审计仍有效）")


def parse_attacks(raw) -> list:
    out = []
    for item in raw or []:
        parts = item.split(":", 2)
        if len(parts) < 2:
            die(f"--attack 格式应为 id:result[:note]，收到: {item}")
        aid, res = parts[0].strip(), parts[1].strip()
        note = parts[2].strip() if len(parts) > 2 else ""
        if aid not in ATTACK_IDS:
            die(f"未知攻击 id: {aid}；合法值: " + ", ".join(ATTACK_IDS))
        if res not in ATTACK_RESULTS:
            die(f"攻击 {aid} 的 result 非法: {res}（必须 hit/miss/skipped）")
        if res == "skipped" and not note:
            die(f"攻击 {aid} 标 skipped 必须写 note（否则等于漏跑）")
        out.append({"id": aid, "result": res, "note": note})
    return out


def cmd_audit(a):
    f = load_frame(a.dir)
    cur = current_freeze(f)
    if cur is None:
        die("没有冻结记录可审")
    attacks = parse_attacks(a.attack)
    if not attacks:
        die("至少给一条 --attack（不许空手 pass）")
    sdir = paths(a.dir)[0]
    ids = [x["id"] for x in attacks]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if dups:
        die("同一攻击项报了多次: " + ", ".join(dups))
    hits = [x["id"] for x in attacks if x["result"] == "hit"]
    if a.result == "pass" and hits:
        die("有攻击命中，不能判 pass： " + ", ".join(hits))
    missing = [x for x in ATTACK_IDS if x not in ids]
    if missing:
        die(f"9 条攻击必须全报（result={a.result} 也一样，不许挑容易的跑）：缺 "
            + ", ".join(missing))
    e = append_log(a.dir, "auditor", "audit",
                   {"freeze": cur["id"], "result": a.result, "attacks": attacks})
    print(f"审计已记录 seq={e['seq']} result={a.result} attacks={len(attacks)}")
    if hits:
        print("命中项（需设计器处理或发起解冻）: " + ", ".join(hits))
    # I15：审计判 fail 时，已生效的冻结立刻失效
    if a.result == "fail" and f.get("state") == "frozen":
        cur["approved_at"] = None
        cur["approved_by"] = None
        cur["audit_ref"] = None
        cur["invalidated_at"] = now()
        cur["invalidated_by_audit"] = e["seq"]
        f["state"] = "freeze_pending"
        save_json(paths(a.dir)[1], f)
        append_log(a.dir, "auditor", "invalidated",
                   {"freeze": cur["id"], "audit_seq": e["seq"], "hits": hits})
        print(f"⚠ {cur['id']} 的批准已被撤销：state=freeze_pending。"
              "命中未清不许再 approve；要改框请先 unfreeze")


def cmd_approve(a):
    f = load_frame(a.dir)
    if f.get("state") != "freeze_pending":
        die(f"只有 freeze_pending 能 approve（当前 {f.get('state')}）")
    cur = current_freeze(f)
    logs = [e for e in read_log(a.dir) if e.get("op") == "audit"
            and (e.get("payload") or {}).get("freeze") == cur["id"]]
    if not logs:
        die("没有针对本次冻结的审计记录")
    last = logs[-1]
    pl = last.get("payload") or {}
    if pl.get("result") != "pass":
        die("最近一次审计不是 pass，不能 approve")
    if f["triage"]["verdict"] == "construct":
        present = {x.get("id") for x in (pl.get("attacks") or [])}
        missing = [x for x in ATTACK_IDS if x not in present]
        if missing:
            die("构造式审计未跑满攻击清单，缺: " + ", ".join(missing))
    # I11：观察窗用尽就别批了
    stats = audit_stats(paths(a.dir)[0], cur["id"])
    if stats["hits_last_audit"]:
        die("最近一轮审计有命中，不能 approve")
    used = events_count(paths(a.dir)[0], cur.get("proposal_seq") or 0)
    win = cur.get("window_events")
    if win is not None and used > int(win):
        die(f"观察窗用尽：提议后已过 {used} 条事件 > window_events={win}；先 unfreeze 重新提议")
    cur["approved_at"] = now()
    cur["approved_by"] = "auditor"
    cur["audit_ref"] = last["seq"]
    f["state"] = "frozen"
    save_json(paths(a.dir)[1], f)
    append_log(a.dir, "auditor", "freeze_approved",
               {"freeze": cur["id"], "audit_ref": last["seq"]})
    print(f"{cur['id']} 已冻结。执行器可以开始跑内环")


def cmd_unfreeze(a):
    f = load_frame(a.dir)
    if f.get("state") not in ("frozen", "freeze_pending"):
        die(f"当前 {f.get('state')} 无需解冻")
    cur = current_freeze(f)
    cur["unfrozen_at"] = now()
    cur["unfrozen_by"] = "auditor"
    f["state"] = "framing"
    save_json(paths(a.dir)[1], f)
    append_log(a.dir, "auditor", "unfrozen", {"freeze": cur["id"], "reason": a.reason})
    print(f"{cur['id']} 已解冻，回到 framing（设计器重画框）")


def cmd_log(a):
    payload = {}
    if a.payload:
        try:
            payload = json.loads(a.payload)
        except json.JSONDecodeError as e:
            die(f"--payload 不是合法 JSON: {e}")
    e = append_log(a.dir, a.actor, a.op, payload)
    print(f"已追加 seq={e['seq']}")


def cmd_measure(a):
    """记录「这条证据何时、由谁、用什么命令产出」，并把文件指纹写进哈希链。"""
    f = load_frame(a.dir)
    sdir = paths(a.dir)[0]
    cands = [sdir / a.evidence, sdir / "evidence" / Path(a.evidence).name, Path(a.evidence)]
    p = next((x for x in cands if x.is_file()), None)
    if p is None:
        die(f"证据文件不存在: {a.evidence}")
    rel = str(p.relative_to(sdir)) if str(p).startswith(str(sdir)) else str(p)
    data = p.read_bytes()
    e = append_log(a.dir, "executor", "measure",
                   {"evidence": rel, "sha256": hashlib.sha256(data).hexdigest(),
                    "size": len(data), "cmd": a.cmd, "env": a.env or "",
                    "note": a.note or ""})
    print(f"已记录 measure seq={e['seq']}  {rel}  {len(data)}B  sha256={hashlib.sha256(data).hexdigest()[:12]}…")
    print(f"命令: {a.cmd}")


def cmd_deliver(a):
    """交付：终检通过后落一个交付时刻，「跑完」和「交付」从此可区分。"""
    f = load_frame(a.dir)
    if f.get("state") != "frozen":
        die(f"只有 frozen 能交付（当前 {f.get('state')}）")
    if f.get("delivered_at"):
        die(f"已交付过（{f['delivered_at']}）")
    errs, warns = check_frame(a.dir, f, final=True)
    e2, w2 = check_final(a.dir, f, require_delivered=False)
    errs += e2
    warns += w2
    if errs:
        print(f"交付前终检未过（{len(errs)} 项）:")
        for x in errs:
            print("  - " + x)
        die("先修掉上面这些再交付")
    for w in warns:
        print(w)
    sp = paths(a.dir)[3]
    f["delivered_at"] = now()
    f["delivered_note"] = a.note or ""
    f["delivered_sha256"] = hashlib.sha256(sp.read_bytes()).hexdigest()
    save_json(paths(a.dir)[1], f)
    append_log(a.dir, "main", "delivered",
               {"note": a.note or "", "sha256": f["delivered_sha256"]})
    print(f"已交付 {f['delivered_at']}（终检 0 错，solution sha={f['delivered_sha256'][:12]}…）")


def cmd_link(a):
    """挂一条出边。边是日志事件，不是 frame 字段。"""
    f = load_frame(a.dir)
    sdir = paths(a.dir)[0]
    if a.kind not in KIND_POLICY:
        die("kind 必须是: " + " / ".join(KIND_POLICY))
    if not a.to:
        die("--to 必填，形如 <session> 或 <session>#C1")
    to, _, claim = a.to.partition("#")
    t = _session_dir(sdir, to)
    if not t.is_dir():
        die(f"目标会话不存在: {to}（先 init --session {to}；悬空的边不挂）")
    if to == sdir.name:
        die("不能指向自己（自环）")
    vals = [e.get("id") for e in (f.get("elements") or [])]
    if a.from_element and a.from_element not in vals:
        die(f"框里没有元素 {a.from_element}")
    if claim and not (t / "solution.json").exists():
        print(f"注意：{to} 还没有 solution.json，断言 {claim} 暂无法核对（会显示 pending/dangling）")
    if a.kind == "depends" and _reaches(t, sdir.name):
        die(f"会形成 depends 环：{to} 的依赖链已经绕回 {sdir.name}")
    all_added = [e for e in _read_log_at(sdir) if e.get("op") == "link_added"]
    lid = a.id or f"L{len(all_added) + 1}"
    if any((e.get("payload") or {}).get("link") == lid for e in all_added):
        die(f"链接 id 已用过: {lid}（撤销的 id 也不复用）")
    append_log(a.dir, "designer", "link_added",
               {"link": lid, "kind": a.kind, "to_session": to, "to_claim": claim or None,
                "from_element": a.from_element, "note": a.note or ""})
    print(f"{lid} 已挂：{sdir.name} --{a.kind}--> {to}" + (f"#{claim}" if claim else ""))
    if a.kind == "depends":
        st, detail = _target_state(sdir, {"to_session": to, "to_claim": claim})
        print(f"  当前拉取结果: {st}" + (f"（{detail}）" if detail else ""))
        if f.get("state") == "frozen" and st != "satisfied":
            print("  注意：frozen 下挂着未满足的 depends，本会话 check 会红——"
                  "这是故意的：要么让子框交付，要么先 unfreeze。")


def cmd_unlink(a):
    """撤销一条边。撤销＝追加一条事件，不就地删行。"""
    sdir = paths(a.dir)[0]
    live = current_links(sdir)
    if not any(x.get("link") == a.id for x in live):
        die(f"没有生效中的链接 {a.id}" + ("（已撤销过？）" if any(
            (e.get("payload") or {}).get("link") == a.id
            for e in _read_log_at(sdir) if e.get("op") == "link_revoked") else ""))
    append_log(a.dir, "designer", "link_revoked",
               {"link": a.id, "reason": a.reason or ""})
    print(f"{a.id} 已撤销（历史仍可查：link_added 与 link_revoked 都在日志里）")


def cmd_links(a):
    sdir = paths(a.dir)[0]
    if a.refs_to:
        t = _session_dir(sdir, a.refs_to)
        if not t.is_dir():
            die(f"找不到会话: {a.refs_to}")
        rows = []
        for sk in sorted(x for x in sdir.parent.iterdir() if x.is_dir()):
            for lk in current_links(sk):
                if lk.get("to_session") == a.refs_to:
                    rows.append((sk.name, lk))
        if not rows:
            print(f"没有会话指向 {a.refs_to}")
            return
        for name, lk in rows:
            print(f"{name:40} {lk.get('link'):5} {lk.get('kind'):10} "
                  f"{(lk.get('to_claim') or ''):8} {lk.get('note') or ''}")
        return
    rows = evaluate_links(sdir)
    if not rows:
        print("没有出边")
        return
    print(f"{'id':5} {'kind':10} {'目标':34} {'层级':5} {'状态':10} 说明")
    for r in rows:
        tgt = (r["to"] or "") + (("#" + r["claim"]) if r.get("claim") else "")
        print(f"{r['link']:5} {r['kind']:10} {tgt:34} {r['depth']:<5} {r['state']:10} "
              f"{r['detail'] or ''}")


def cmd_verify(a):
    """只读体检：已交付的结论，它依赖的东西今天还成立吗。不写日志、不改状态。"""
    f = load_frame(a.dir)
    sdir = paths(a.dir)[0]
    if not f.get("delivered_at"):
        print("提示：本会话尚未交付；verify 对未交付结论只反映当前状态")
    rows = evaluate_links(sdir)
    deps = [r for r in rows if r["kind"] == "depends"]
    if not deps:
        print("没有 depends 边，无需校验" + (f"（有 {len(rows)} 条 reference）" if rows else ""))
        return
    bad = [r for r in deps if r["state"] in ("broken", "dangling", "too_deep")]
    pend = [r for r in deps if r["state"] == "pending"]
    for r in deps:
        mark = {"satisfied": "✓", "pending": "…", "dangling": "✗", "broken": "✗",
                "too_deep": "✗"}[r["state"]]
        print(f"{mark} {r['link']} → {r['to']}"
              + (f"#{r['claim']}" if r.get("claim") else "")
              + f"  [{r['state']}]" + (f" {r['detail']}" if r["detail"] else ""))
    if bad:
        print(f"依赖链已断（{len(bad)} 条）：本会话的结论不能再当作成立")
        raise SystemExit(1)
    print(f"依赖仍成立" + (f"（{len(pend)} 条仍在等目标交付）" if pend else ""))


def cmd_check(a):
    f = load_frame(a.dir)
    errs, warns = check_frame(a.dir, f, final=a.final)
    if a.final:
        e2, w2 = check_final(a.dir, f, require_delivered=not a.pre_delivery)
        errs += e2
        warns += w2
    for w in warns:
        print(w)
    if errs:
        print(f"不变量未通过（{len(errs)} 项）:")
        for x in errs:
            print("  - " + x)
        raise SystemExit(1)
    print("不变量通过" + ("（含交付终检）" if a.final else "")
          + (f"，{len(warns)} 项警告" if warns else ""))


def cmd_status(a):
    f = load_frame(a.dir)
    session = paths(a.dir)[0].name
    tri = f.get("triage") or {}
    els = f.get("elements") or []
    cnt = {lb: sum(1 for e in els if e.get("label") == lb) for lb in LABELS}
    cur = current_freeze(f)
    logs = read_log(a.dir)
    print(f"会话: {session}")
    print(f"状态: {f.get('state')}")
    print(f"分诊: {tri.get('verdict')}" + (f"（裁决者: {tri.get('arbiter')}）" if tri.get("arbiter") else ""))
    print(f"框元素: {len(els)}  given={cnt['given']} verify={cnt['verify']} questionable={cnt['questionable']}")
    print(f"关系: {len(f.get('relations') or [])}")
    lks = current_links(paths(a.dir)[0])
    if lks:
        dep = sum(1 for x in lks if x.get("kind") == "depends")
        print(f"出边: {len(lks)}（depends={dep} reference={len(lks) - dep}）")
    if cur:
        ax = cur.get("axes") or {}
        print(f"当前冻结: {cur.get('id')} (批准={cur.get('approved_by') or '待批'})")
        print(f"  失败信号: {cur.get('signal')}  窗口: "
              f"{cur.get('window_events', cur.get('window'))} 条事件")
        st2 = audit_stats(paths(a.dir)[0], cur.get("id"))
        print(f"  审计: {st2['rounds']} 轮 {st2['attacks']} 条攻击 {st2['hits']} 次命中 "
              f"(命中率 {st2['hit_rate']:.3f})；上轮命中 {st2['hits_last_audit']}")
    print(f"日志: {len(logs)} 条，末条 seq={logs[-1]['seq'] if logs else 0}")


def cmd_attacks(a):
    print("# 9 条固定攻击（对框，不对元素）。每条报 hit / miss / skipped，skipped 必须写 note。\n")
    print("| id | 攻击什么 |")
    print("|---|---|")
    rows = {
        "a1_misplacement": "重验两条已确认元素的**相对关系**，找整体错位",
        "a2_absurd_premise": "问题本身该存在吗？框成立后结论是否平凡",
        "a3_counterexample": "主动搜框的反例（不是搜支持证据）",
        "a4_boundary": "适用边界能否被构造反例；边界外是否被误用",
        "a5_alternative_frame": "有没有更简单的框能解释同样证据",
        "a6_circularity": "支持框的证据是否独立于框",
        "a7_coverage": "必须有但框里完全没有的概念类型",
        "a8_staleness": "是否仍在使用已被 supersedes 的来源",
        "a9_trigger_health": "上次的失败信号是否定得太钝",
    }
    for k in ATTACK_IDS:
        print(f"| `{k}` | {rows[k]} |")
    print("\n填写后执行：\n")
    print("python3 <skill>/scripts/state.py audit --dir . --result <pass|fail|insufficient> \\")
    for k in ATTACK_IDS:
        print(f"  --attack {k}:miss \\")
    print("  --attack a9_trigger_health:miss   # 最后一条不要反斜杠，改成实际结果")


def cmd_render(a):
    f = load_frame(a.dir)
    sdir_of = paths(a.dir)[0]
    sol = load_json(paths(a.dir)[3], "先写 solution.json")
    out = []
    out.append(f"# {sol.get('question') or f.get('question')}\n")
    out.append(f"> 生成于 {now()}｜inquiry state={f.get('state')}｜分诊={f.get('triage', {}).get('verdict')}\n")
    if sol.get("answer"):
        out.append("## 结论\n")
        out.append(sol["answer"].strip() + "\n")
    out.append("## 断言与证据链\n")
    els = {e.get("id"): e for e in (f.get("elements") or [])}
    for c in sol.get("claims") or []:
        out.append(f"### {c.get('id')} — {c.get('text')}\n")
        out.append("**锚定的框元素**\n")
        for r in c.get("elements") or []:
            e = els.get(r) or {}
            out.append(f"- `{r}` [{e.get('label')}] {e.get('claim')}")
        out.append("\n**来源**\n")
        for s in c.get("sources") or []:
            out.append(f"- {s.get('ref')}｜{s.get('at')}｜信任={s.get('trust')}")
        for x in c.get("counterexamples") or []:
            out.append(f"- ⚠ 反例: {x}")
        out.append("")
    out.append("## 适用边界\n")
    for b in sol.get("boundary") or []:
        out.append(f"- {b}")
    out.append("\n## 已知反例\n")
    for x in sol.get("known_counterexamples") or []:
        out.append(f"- {x}")
    lrows = evaluate_links(sdir_of)
    if lrows:
        out.append("\n## 依赖与参考\n")
        for r in lrows:
            tgt = (r["to"] or "") + (("#" + r["claim"]) if r.get("claim") else "")
            tag = {"satisfied": "成立", "pending": "待交付", "dangling": "悬空",
                   "broken": "已失效", "too_deep": "链过深"}[r["state"]]
            out.append(f"- `{r['link']}` **{r['kind']}** → `{tgt}`｜{tag}"
                       + (f"（{r['detail']}）" if r["detail"] else "")
                       + (f"｜拉取时经 {r['via']}" if r["depth"] else ""))
        out.append("\n> depends 破一条，本结论就不再成立；reference 只是阅读痕迹，不影响交付。")
    suf = sol.get("sufficiency") or {}
    out.append("\n## 充分性自评\n")
    out.append(f"- 边际收益（仅框内有效）: {suf.get('marginal_gain')}")
    out.append(f"- 可反驳（构造过哪些推翻尝试）: {suf.get('refutability')}")
    out.append(f"- 可移交（第三方能否独立得出同结论）: {suf.get('transferable')}")
    out.append("\n## 推翻尝试（数字由日志重算，不可手填）\n")
    rf = suf.get("refutation")
    if isinstance(rf, dict):
        out.append(f"- seq {rf.get('seq_from')}–{rf.get('seq_to')}："
                   f"{rf.get('attacks')} 条攻击，{rf.get('hits')} 次命中")
    else:
        out.append("- （旧 schema 无结构化记录）")
    out.append("\n## 冻结历史\n")
    out.append("| id | 轮次 | 理由 | 失败信号 | 窗口(事件) | 解冻动作 | 批准 | 命中/攻击 |")
    out.append("|---|---|---|---|---|---|---|---|")
    for fr in f.get("freezes") or []:
        live = audit_stats(sdir_of, fr.get("id"))
        axes = fr.get("axes") or {}
        win = fr.get("window_events", fr.get("window"))
        hr = (f"{live['hits']}/{live['attacks']}"
              if live["attacks"]
              else f"{axes.get('counterexample_hit_rate')}")
        out.append(f"| {fr.get('id')} | {fr.get('round')} | {fr.get('rationale')} | "
                   f"{fr.get('signal')} | {win} | {fr.get('unfreeze_action')} | "
                   f"{fr.get('approved_by') or '待批'} | {hr} |")
    if f.get("delivered_at"):
        out.append(f"\n> 交付于 {f.get('delivered_at')}")
    md = "\n".join(out).rstrip() + "\n"
    p = paths(a.dir)[0] / "solution.md"
    p.write_text(md, encoding="utf-8")
    print(f"已渲染 {p}")


def build_parser():
    p = argparse.ArgumentParser(prog="state.py", description="inquiry 状态机守卫")
    s = p.add_subparsers(dest="cmd", required=True)

    q = s.add_parser("init")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--question", required=True)
    q.set_defaults(func=cmd_init)

    q = s.add_parser("list")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.set_defaults(func=cmd_list)

    q = s.add_parser("triage")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--verdict", required=True)
    q.add_argument("--arbiter")
    q.add_argument("--reason", default="")
    q.set_defaults(func=cmd_triage)

    q = s.add_parser("freeze")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--id")
    q.add_argument("--rationale", required=True)
    q.add_argument("--window-events", type=int, required=True,
                   help="观察窗上限（提议后允许经过多少条事件）；必须正整数")
    q.add_argument("--window-note", default="")
    q.add_argument("--signal", required=True)
    q.add_argument("--unfreeze-action", required=True)
    q.set_defaults(func=cmd_freeze)

    q = s.add_parser("amend")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--rationale")
    q.add_argument("--signal")
    q.add_argument("--unfreeze-action")
    q.add_argument("--window-events", type=int)
    q.add_argument("--window-note")
    q.add_argument("--note", default="")
    q.set_defaults(func=cmd_amend)

    q = s.add_parser("audit")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--result", required=True, choices=("pass", "fail", "insufficient"))
    q.add_argument("--attack", action="append", default=[])
    q.set_defaults(func=cmd_audit)

    q = s.add_parser("approve")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.set_defaults(func=cmd_approve)

    q = s.add_parser("unfreeze")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--reason", required=True)
    q.set_defaults(func=cmd_unfreeze)

    q = s.add_parser("log")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--actor", required=True, choices=("main", "designer", "executor", "auditor"))
    q.add_argument("--op", required=True)
    q.add_argument("--payload")
    q.set_defaults(func=cmd_log)

    q = s.add_parser("measure")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--evidence", required=True, help="证据文件路径（相对会话目录或 evidence/）")
    q.add_argument("--cmd", required=True, help="产出这条证据的命令，可复跑")
    q.add_argument("--env", default="", help="环境版本（解释器/依赖版本）")
    q.add_argument("--note", default="")
    q.set_defaults(func=cmd_measure)

    q = s.add_parser("deliver")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--note", default="")
    q.set_defaults(func=cmd_deliver)

    q = s.add_parser("check")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--final", action="store_true")
    q.add_argument("--pre-delivery", action="store_true",
                   help="配 --final 用：交付前自检，跳过 delivered 检查")
    q.set_defaults(func=cmd_check)

    q = s.add_parser("status")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.set_defaults(func=cmd_status)

    q = s.add_parser("links")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--refs-to", help="反过来看：谁指向了这个会话")
    q.set_defaults(func=cmd_links)

    q = s.add_parser("link")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--to", required=True, help="目标会话，可带断言: <session>#C1")
    q.add_argument("--kind", default="depends", choices=sorted(KIND_POLICY))
    q.add_argument("--from-element", default=None, help="这条边支撑本框的哪个元素")
    q.add_argument("--id", default=None, help="链接 id（默认 L1, L2…）")
    q.add_argument("--note", default="")
    q.set_defaults(func=cmd_link)

    q = s.add_parser("unlink")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.add_argument("--id", required=True)
    q.add_argument("--reason", default="")
    q.set_defaults(func=cmd_unlink)

    q = s.add_parser("verify")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.set_defaults(func=cmd_verify)

    q = s.add_parser("attacks")
    q.set_defaults(func=cmd_attacks)

    q = s.add_parser("render")
    q.add_argument("--dir", default=".")
    q.add_argument("--session", help="会话名（可唯一前缀）；init 时表示新建会话名")
    q.set_defaults(func=cmd_render)

    return p


def main(argv=None):
    global SESSION
    args = build_parser().parse_args(argv)
    SESSION = getattr(args, "session", None)
    if SESSION and "/" in SESSION:
        die("会话名不能含路径分隔符")
    args.func(args)


if __name__ == "__main__":
    main()
