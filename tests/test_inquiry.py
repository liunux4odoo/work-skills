"""inquiry 状态机守卫的行为测试。

测的是「门能不能拦住」：非法转移必须失败，合法路径必须走通，
日志改写、数字手填、锚点悬空都必须被抓出来。
"""
import json
import subprocess
import sys
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[1]
          / "skills" / "inquiry" / "scripts" / "state.py")

ELEMENTS = [
    {"id": "E1", "label": "given", "claim": "约束来自既有规格",
     "basis": "验收标准写在文档里", "sources": [{"ref": "spec.md", "at": "2026-01-01", "trust": "high"}]},
    {"id": "E2", "label": "questionable", "claim": "方案 A 比 B 便宜",
     "basis": "由目标反推的必要比较维度", "sources": [], "counterexamples": []},
]

ATTACK_IDS = ["a1_misplacement", "a2_absurd_premise", "a3_counterexample", "a4_boundary",
              "a5_alternative_frame", "a6_circularity", "a7_coverage", "a8_staleness",
              "a9_trigger_health"]


def run(tmp, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                          capture_output=True, text=True, cwd=tmp)


def ws(tmp):
    """解析到当前会话目录（active 指针 > 最新会话）。"""
    root = tmp / ".inquiry"
    ap = root / "active"
    if ap.exists():
        name = ap.read_text(encoding="utf-8").strip()
        d = root / "sessions" / name
        if d.is_dir():
            return d
    sd = root / "sessions"
    if sd.is_dir():
        cands = sorted(x for x in sd.iterdir() if x.is_dir())
        if cands:
            return cands[-1]
    return root


def patch(tmp, fn):
    p = ws(tmp) / "frame.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    fn(data)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def init(tmp, verdict="construct", arbiter=None):
    r = run(tmp, "init", "--question", "要不要重构")
    assert r.returncode == 0, r.stderr
    args = ["triage", "--verdict", verdict, "--reason", "无外部裁决者"]
    if arbiter:
        args += ["--arbiter", arbiter]
    r = run(tmp, *args)
    assert r.returncode == 0, r.stderr
    patch(tmp, lambda d: d.__setitem__("elements", ELEMENTS))


def write_evidence(tmp, name="e1.json", supports=("E1",), meta=True, payload=None):
    d = {"ts": "2026-11-04T12:00:00+08:00", "cmd": "python3 evidence/gen.py",
         "env": "py3.12", "supports": list(supports), "data": payload or {"n": 1}}
    if not meta:
        d.pop("ts")
        d.pop("cmd")
    p = ws(tmp) / "evidence" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def measure(tmp, name="e1.json", cmd="python3 evidence/gen.py"):
    r = run(tmp, "measure", "--evidence", f"evidence/{name}", "--cmd", cmd, "--env", "py3.12")
    assert r.returncode == 0, r.stderr
    return r


def setup_evidence(tmp):
    write_evidence(tmp)
    measure(tmp)


def do_freeze(tmp, window=50, *extra):
    base = ["freeze", "--rationale", "元素已齐", "--window-events", str(window),
            "--signal", "E2 出现支持方案 B 的证据", "--unfreeze-action", "回到 framing 重画"]
    return run(tmp, *base, *extra)


def audit_all(tmp, result="pass", override=None, skip=()):
    args = ["audit", "--result", result]
    for aid in ATTACK_IDS:
        if aid in skip:
            continue
        res = (override or {}).get(aid, "miss")
        args += ["--attack", f"{aid}:{res}"]
    return run(tmp, *args)


def last_seq(tmp):
    lines = (ws(tmp) / "log.jsonl").read_text(encoding="utf-8").splitlines()
    return json.loads([x for x in lines if x.strip()][-1])["seq"]


def write_solution(tmp, refutation=None, claims=None, sources_exist=True):
    if sources_exist:
        (ws(tmp) / "a.md").write_text("资料来源", encoding="utf-8")
    last = last_seq(tmp)
    sol = {"claims": claims if claims is not None else
           [{"id": "C1", "text": "方案 A 更便宜", "elements": ["E2"],
             "sources": [{"ref": "a.md", "at": "2026-11-02", "trust": "medium"}],
             "counterexamples": ["样本仅覆盖一年"]}],
           "boundary": ["仅在年请求量低于 10 万时成立"],
           "known_counterexamples": ["峰值流量下成本优势消失"],
           "sufficiency": {"marginal_gain": "连续两轮未改变元素状态",
                           "refutability": "跑了 1 轮 9 条攻击，0 命中",
                           "transferable": "材料与方法已落盘",
                           "refutation": refutation or
                           {"seq_from": 1, "seq_to": last, "attacks": 9, "hits": 0}}}
    (ws(tmp) / "solution.json").write_text(
        json.dumps(sol, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- 分诊 / 冻结


def test_init_requires_triage(tmp_path):
    r = run(tmp_path, "init", "--question", "q")
    assert r.returncode == 0, r.stderr
    r = run(tmp_path, "check")
    assert r.returncode == 1
    assert "I1" in r.stdout


def test_discover_requires_arbiter(tmp_path):
    run(tmp_path, "init", "--question", "q")
    r = run(tmp_path, "triage", "--verdict", "discover")
    assert r.returncode == 2
    assert "arbiter" in r.stderr


def test_freeze_requires_signal(tmp_path):
    init(tmp_path)
    r = run(tmp_path, "freeze", "--rationale", "r", "--window-events", "3",
            "--unfreeze-action", "重画")
    assert r.returncode == 2
    assert "signal" in r.stderr


def test_freeze_rejects_hand_filled_numbers(tmp_path):
    """P1：--round / --budget-used / --hit-rate 必须已删除，否则又回到手填。"""
    init(tmp_path)
    r = run(tmp_path, "freeze", "--rationale", "r", "--window-events", "3",
            "--signal", "s", "--unfreeze-action", "u", "--hit-rate", "0")
    assert r.returncode == 2
    assert "hit-rate" in r.stderr


def test_freeze_axes_derived_from_log(tmp_path):
    """axes 是提议时刻的快照，全部来自日志：先打一轮攻击，再提 F2。"""
    init(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path, "fail", override={"a3_counterexample": "hit"})
    assert do_freeze(tmp_path).returncode == 0
    f = json.loads((ws(tmp_path) / "frame.json").read_text(encoding="utf-8"))
    ax = f["freezes"][-1]["axes"]
    assert ax["round"] == 2
    assert ax["attacks_total"] == 9
    assert ax["hits_total"] == 1
    assert abs(ax["hit_rate"] - 1 / 9) < 1e-6
    assert ax["hits_last_audit"] == 1


def test_approve_requires_audit(tmp_path):
    init(tmp_path)
    assert do_freeze(tmp_path).returncode == 0
    r = run(tmp_path, "approve")
    assert r.returncode == 2
    assert "审计" in r.stderr


def test_window_exhausted_blocks_approve(tmp_path):
    init(tmp_path)
    do_freeze(tmp_path, window=1)
    assert audit_all(tmp_path).returncode == 0     # 提议后第 1 条事件
    assert audit_all(tmp_path).returncode == 0     # 第 2 条 → 超窗
    r = run(tmp_path, "approve")
    assert r.returncode == 2
    assert "观察窗" in r.stderr


# ---------------------------------------------------------------- 审计门


def test_audit_rejects_pass_with_hit(tmp_path):
    init(tmp_path)
    assert do_freeze(tmp_path).returncode == 0
    r = audit_all(tmp_path, "pass", {"a3_counterexample": "hit"})
    assert r.returncode == 2
    assert "命中" in r.stderr


def test_audit_pass_requires_all_nine(tmp_path):
    init(tmp_path)
    do_freeze(tmp_path)
    r = run(tmp_path, "audit", "--result", "pass", "--attack", "a1_misplacement:miss")
    assert r.returncode == 2
    assert "9 条攻击" in r.stderr


def test_audit_incomplete_is_rejected_for_any_result(tmp_path):
    """9 条固定攻击每轮都要跑满，fail/insufficient 也不许漏（否则可以只报容易的）。"""
    init(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path, "fail", override={"a3_counterexample": "hit"})
    r = audit_all(tmp_path, "pass", skip=("a3_counterexample",))
    assert r.returncode == 2
    assert "9 条攻击" in r.stderr


def test_skipped_requires_note(tmp_path):
    init(tmp_path)
    do_freeze(tmp_path)
    r = run(tmp_path, "audit", "--result", "insufficient", "--attack", "a1_misplacement:skipped")
    assert r.returncode == 2
    assert "note" in r.stderr


def test_failed_audit_revokes_approval(tmp_path):
    """P2：已批准的冻结被后续 fail 审计命中，必须立刻失效。"""
    init(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path)
    assert run(tmp_path, "approve").returncode == 0
    assert audit_all(tmp_path, "fail", {"a6_circularity": "hit"}).returncode == 0

    f = json.loads((ws(tmp_path) / "frame.json").read_text(encoding="utf-8"))
    assert f["state"] == "freeze_pending"
    assert f["freezes"][-1]["approved_by"] is None
    assert f["freezes"][-1]["invalidated_by_audit"]

    r = run(tmp_path, "approve")
    assert r.returncode == 2


# ---------------------------------------------------------------- 冻结后修订


def test_frozen_rejects_new_freeze_and_allows_amend(tmp_path):
    """P3：frozen 下不许再提冻结；amend 只改元数据，不新增冻结记录。"""
    init(tmp_path)
    setup_evidence(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path)
    assert run(tmp_path, "approve").returncode == 0

    r = do_freeze(tmp_path)
    assert r.returncode == 2
    assert "amend" in r.stderr

    r = run(tmp_path, "amend", "--signal", "E2 出现支持 B 的证据或成本差 <10%",
            "--note", "信号加量化阈值")
    assert r.returncode == 0, r.stderr
    f = json.loads((ws(tmp_path) / "frame.json").read_text(encoding="utf-8"))
    assert len(f["freezes"]) == 1                       # 没有新增冻结
    assert f["state"] == "frozen"                       # 批准仍有效
    assert f["freezes"][-1]["amendments"][-1]["fields"] == {"signal": "E2 出现支持 B 的证据或成本差 <10%"}
    assert run(tmp_path, "check").returncode == 0


# ---------------------------------------------------------------- 证据锚点


def test_dangling_evidence_anchor_fails(tmp_path):
    init(tmp_path)
    write_evidence(tmp_path, supports=("E9",))
    measure(tmp_path)
    r = run(tmp_path, "check")
    assert r.returncode == 1
    assert "不存在的框元素" in r.stdout


def test_given_element_needs_evidence_support(tmp_path):
    init(tmp_path)
    write_evidence(tmp_path, supports=("E2",))          # E1 无人支持
    measure(tmp_path)
    r = run(tmp_path, "check")
    assert r.returncode == 1
    assert "E1" in r.stdout and "I9" in r.stdout


def test_evidence_requires_meta(tmp_path):
    init(tmp_path)
    write_evidence(tmp_path, meta=False)
    measure(tmp_path)
    r = run(tmp_path, "check")
    assert r.returncode == 1
    assert "缺元数据" in r.stdout


def test_measure_fingerprint_detects_edit(tmp_path):
    init(tmp_path)
    p = write_evidence(tmp_path)
    measure(tmp_path)
    p.write_text(json.dumps({"ts": "x", "cmd": "y", "supports": ["E1"],
                             "data": {"n": 2}}, ensure_ascii=False), encoding="utf-8")
    r = run(tmp_path, "check")
    assert r.returncode == 1
    assert "指纹不符" in r.stdout


def test_evidence_without_measure_is_untraceable(tmp_path):
    init(tmp_path)
    write_evidence(tmp_path)                            # 有 supports，无 measure
    r = run(tmp_path, "check")
    assert r.returncode == 1
    assert "没有 measure" in r.stdout


# ---------------------------------------------------------------- 交付


def test_happy_path_then_deliver(tmp_path):
    init(tmp_path)
    setup_evidence(tmp_path)
    assert do_freeze(tmp_path).returncode == 0
    assert audit_all(tmp_path).returncode == 0
    assert run(tmp_path, "approve").returncode == 0
    assert run(tmp_path, "check").returncode == 0

    r = run(tmp_path, "check", "--final")
    assert r.returncode == 1
    assert "I7" in r.stdout

    write_solution(tmp_path)
    r = run(tmp_path, "check", "--final")
    assert r.returncode == 1
    assert "I14" in r.stdout                          # 还没 deliver

    r = run(tmp_path, "deliver", "--note", "交给 caller")
    assert r.returncode == 0, r.stdout + r.stderr

    r = run(tmp_path, "check", "--final")
    assert r.returncode == 0, r.stdout
    assert run(tmp_path, "render").returncode == 0
    md = (ws(tmp_path) / "solution.md").read_text(encoding="utf-8")
    assert "适用边界" in md and "已知反例" in md and "E2" in md
    assert "9 条攻击，0 次命中" in md


def test_refutation_numbers_must_match_log(tmp_path):
    init(tmp_path)
    setup_evidence(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path, "fail", override={"a3_counterexample": "hit"})
    audit_all(tmp_path)
    assert run(tmp_path, "approve").returncode == 0
    write_solution(tmp_path, refutation={"seq_from": 1, "seq_to": last_seq(tmp_path),
                                         "attacks": 9, "hits": 0})   # 实际 1 次命中
    r = run(tmp_path, "check", "--final")
    assert r.returncode == 1
    assert "I13" in r.stdout and "hits" in r.stdout


def test_claim_source_file_must_exist(tmp_path):
    init(tmp_path)
    setup_evidence(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path)
    run(tmp_path, "approve")
    write_solution(tmp_path, sources_exist=False)
    r = run(tmp_path, "check", "--final")
    assert r.returncode == 1
    assert "来源文件不存在" in r.stdout


def test_claim_without_element_ref_fails(tmp_path):
    init(tmp_path)
    setup_evidence(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path)
    run(tmp_path, "approve")
    write_solution(tmp_path, claims=[{"id": "C1", "text": "x", "elements": [],
                                     "sources": []}])
    r = run(tmp_path, "check", "--final")
    assert r.returncode == 1
    assert "没有锚定" in r.stdout


# ---------------------------------------------------------------- 日志 / 会话


def test_log_tamper_detected(tmp_path):
    init(tmp_path)
    lp = ws(tmp_path) / "log.jsonl"
    lines = lp.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[1])
    entry["payload"]["verdict"] = "discover"          # 事后改写分诊记录
    lines[1] = json.dumps(entry, ensure_ascii=False)
    lp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    r = run(tmp_path, "check")
    assert r.returncode == 1
    assert "哈希不匹配" in r.stdout


def test_unfreeze_roundtrip(tmp_path):
    init(tmp_path)
    do_freeze(tmp_path)
    audit_all(tmp_path)
    run(tmp_path, "approve")
    r = run(tmp_path, "unfreeze", "--reason", "a3 命中")
    assert r.returncode == 0, r.stderr
    assert json.loads((ws(tmp_path) / "frame.json").read_text(encoding="utf-8"))["state"] == "framing"

    assert do_freeze(tmp_path).returncode == 0
    r = run(tmp_path, "approve")                       # 没审计不许批
    assert r.returncode == 2


def test_legacy_schema_warns_but_passes(tmp_path):
    """旧会话（无 schema 字段）不报硬错，只给警告——否则历史产物全废。"""
    init(tmp_path)
    def strip(d):
        d.pop("schema", None)
        d["freezes"] = [{"id": "F1", "round": 1, "minor": True, "rationale": "r",
                         "signal": "s", "window": "3 轮", "unfreeze_action": "u",
                         "axes": {"round": 1, "budget_used": 0.4,
                                  "counterexample_hit_rate": 0.0},
                         "proposed_at": "2026-11-04T12:00:00+08:00",
                         "approved_at": "2026-11-04T12:00:00+08:00",
                         "approved_by": "designer-minor", "audit_ref": None}]
        d["state"] = "frozen"
    patch(tmp_path, strip)
    r = run(tmp_path, "check")
    assert r.returncode == 0, r.stdout
    assert "W " in r.stdout


def test_two_sessions_do_not_overwrite(tmp_path):
    r = run(tmp_path, "init", "--question", "问题甲", "--session", "s-甲")
    assert r.returncode == 0, r.stderr
    r = run(tmp_path, "init", "--question", "问题乙", "--session", "s-乙")
    assert r.returncode == 0, r.stderr

    sd = tmp_path / ".inquiry" / "sessions"
    assert (sd / "s-甲" / "frame.json").is_file()
    assert (sd / "s-乙" / "frame.json").is_file()
    assert (tmp_path / ".inquiry" / "active").read_text(encoding="utf-8").strip() == "s-乙"

    r = run(tmp_path, "triage", "--session", "s-甲", "--verdict", "construct")
    assert r.returncode == 0, r.stderr
    a = json.loads((sd / "s-甲" / "frame.json").read_text(encoding="utf-8"))
    b = json.loads((sd / "s-乙" / "frame.json").read_text(encoding="utf-8"))
    assert a["triage"]["verdict"] == "construct"
    assert b["triage"]["verdict"] is None


def test_init_twice_without_session_keeps_both(tmp_path):
    assert run(tmp_path, "init", "--question", "同名问题").returncode == 0
    assert run(tmp_path, "init", "--question", "同名问题").returncode == 0
    sd = tmp_path / ".inquiry" / "sessions"
    names = sorted(x.name for x in sd.iterdir() if x.is_dir())
    assert len(names) == 2, names


def test_slug_cuts_at_boundary(tmp_path):
    r = run(tmp_path, "init", "--question",
            "技能数量增长后，每轮对话都全量注入所有技能的 name+description；会话启动时只注入名字")
    assert r.returncode == 0, r.stderr
    name = (tmp_path / ".inquiry" / "active").read_text(encoding="utf-8").strip()
    slug = name.split("-", 2)[2]
    assert slug.endswith("的"), name          # 在逗号边界断开，不切在词中间


def test_session_prefix_and_ambiguity(tmp_path):
    run(tmp_path, "init", "--question", "甲", "--session", "s-甲")
    run(tmp_path, "init", "--question", "乙", "--session", "s-乙")
    r = run(tmp_path, "status", "--session", "s-甲")
    assert r.returncode == 0, r.stderr
    assert "s-甲" in r.stdout

    r = run(tmp_path, "status", "--session", "s-")
    assert r.returncode != 0
    assert "歧义" in r.stderr

    r = run(tmp_path, "status", "--session", "s-丙")
    assert r.returncode != 0
    assert "找不到会话" in r.stderr


def test_list_marks_active_and_shows_state(tmp_path):
    run(tmp_path, "init", "--question", "会不会重构", "--session", "s-1")
    init(tmp_path)
    r = run(tmp_path, "list")
    assert r.returncode == 0, r.stderr
    assert "s-1" in r.stdout
    assert "* `" in r.stdout


def test_no_session_yet_errors(tmp_path):
    r = run(tmp_path, "status")
    assert r.returncode != 0
    assert "没有会话" in r.stderr
