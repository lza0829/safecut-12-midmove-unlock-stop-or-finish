from __future__ import annotations
import time
from app.db import db, rows, one, log


def _policy(con):
    return one(con, "SELECT * FROM policy WHERE id=1")


def _mid_door_rule(con):
    r = one(con, "SELECT * FROM mid_door_rule WHERE id=1")
    if not r:
        con.execute("INSERT OR IGNORE INTO mid_door_rule(id, mode) VALUES (1, 'void')")
        r = one(con, "SELECT * FROM mid_door_rule WHERE id=1")
    return r["mode"]


MID_DOOR_MODES = ("void", "complete")


def get_mid_door_rule():
    with db() as con:
        return {"口档": _mid_door_rule(con), "说明": _mode_zh(_mid_door_rule(con))}


def _mode_zh(mode: str) -> str:
    return {"void": "当场作废", "complete": "仍许完结"}.get(mode, mode)


def set_mid_door_rule(mode: str):
    mode = str(mode)
    if mode not in MID_DOOR_MODES:
        return {"结果": "拒改", "说明": f"口档只认 {MID_DOOR_MODES}，收到 {mode!r}"}
    with db() as con:
        con.execute("UPDATE mid_door_rule SET mode=? WHERE id=1", (mode,))
        log(con, "mid_door_rule", f"途中开盖口 → {_mode_zh(mode)}")
        return {"结果": "口已拨", "说明": f"途中开盖按「{_mode_zh(mode)}」执行", "口档": mode}


def _stop_gate(con):
    r = one(con, "SELECT * FROM stop_gate WHERE id=1")
    if not r:
        con.execute("INSERT OR IGNORE INTO stop_gate(id, mode) VALUES (1, 'reject')")
        r = one(con, "SELECT * FROM stop_gate WHERE id=1")
    return r["mode"]


STOP_GATE_MODES = ("reject", "allow")


def get_stop_gate():
    with db() as con:
        return {"停稳拒发闸": _stop_gate(con), "说明": _stop_zh(_stop_gate(con))}


def _stop_zh(mode: str) -> str:
    return {"reject": "停稳拒发", "allow": "停稳放行"}.get(mode, mode)


def set_stop_gate(mode: str):
    mode = str(mode)
    if mode not in STOP_GATE_MODES:
        return {"结果": "拒改", "说明": f"停稳拒发闸只认 {STOP_GATE_MODES}，收到 {mode!r}"}
    with db() as con:
        con.execute("UPDATE stop_gate SET mode=? WHERE id=1", (mode,))
        log(con, "stop_gate", f"停稳拒发闸 → {_stop_zh(mode)}")
        return {"结果": "闸已拨", "说明": f"停稳后发新令按「{_stop_zh(mode)}」执行", "停稳拒发闸": mode}


def _open_mid_record(con, command_id: int) -> dict | None:
    return one(
        con,
        "SELECT * FROM mid_door_records WHERE command_id=? AND finish_outcome IS NULL ORDER BY id DESC LIMIT 1",
        (command_id,),
    )


def _latest_pending_cmd(con) -> dict | None:
    """当前挂着的未完中途令：running 且 kind=half、半截中间相未收未退。"""
    half = one(
        con,
        "SELECT * FROM half_cut WHERE phase='mid' ORDER BY id DESC LIMIT 1",
    )
    if half:
        cmd = one(con, "SELECT * FROM commands WHERE id=?", (half["command_id"],))
        if cmd and cmd["status"] == "running":
            return cmd
    # 中途令若被别处改成 held（例如急停冻结）仍在途中，按 running/held 都算未完。
    cmd = one(
        con,
        "SELECT * FROM commands WHERE kind='half' AND status IN ('running','held','queued') ORDER BY id DESC LIMIT 1",
    )
    return cmd


def _record_door_event(con, interlock_id: str, closed_before: bool, closed_after: bool):
    """护罩沿时间条：记下闭合/拉开相对未完中途令号的先后。"""
    if interlock_id != "IL-DOOR" or closed_before == closed_after:
        return
    action = "closed" if closed_after else "opened"
    pending = _latest_pending_cmd(con)
    pending_id = pending["id"] if pending else None
    note = (
        f"相对未完中途令 #{pending_id} 的{'拉开' if action == 'opened' else '闭合'}："
        f"令 #{pending_id} 开盖当拍仍未完结"
        if pending
        else "当前无未完中途令"
    )
    con.execute(
        "INSERT INTO door_timeline(interlock_id, action, pending_cmd, note) VALUES (?,?,?,?)",
        (interlock_id, action, pending_id, note),
    )
    if action == "opened" and pending:
        _mark_opened(con, pending, _mid_door_rule(con))


def _mark_opened(con, cmd: dict, mode: str) -> dict:
    """开盖当拍把未完中途令记上途中开盖账。只记一次，不回写成功与否。"""
    existing = one(
        con,
        "SELECT * FROM mid_door_records WHERE command_id=? ORDER BY id DESC LIMIT 1",
        (cmd["id"],),
    )
    if existing:
        return existing
    decision = "voided" if mode == "void" else "allowed"
    cur = con.execute(
        "INSERT INTO mid_door_records(command_id, axis_id, rule_mode, decision, target, detail)"
        " VALUES (?,?,?,?,?,?)",
        (cmd["id"], cmd["axis_id"], mode, decision, cmd["target"], f"护罩 IL-DOOR 拉开时令 #{cmd['id']} 仍在途"),
    )
    rid = cur.lastrowid
    tag = "作废" if mode == "void" else "仍许完结"
    con.execute(
        "UPDATE commands SET mid_door_note=? WHERE id=?",
        (f"途中开盖·{tag}（账 #{rid}）", cmd["id"]),
    )
    log(
        con,
        "mid_door",
        f"护罩拉开命中未完中途令 #{cmd['id']}（{cmd['axis_id']} 目标 {cmd['target']}）· 口档 {_mode_zh(mode)} · 账 #{rid}",
    )
    return one(con, "SELECT * FROM mid_door_records WHERE id=?", (rid,))


def list_door_timeline():
    with db() as con:
        return rows(con, "SELECT * FROM door_timeline ORDER BY id DESC LIMIT 60")


def list_mid_door_records():
    with db() as con:
        return rows(con, "SELECT * FROM mid_door_records ORDER BY id DESC LIMIT 60")


def _estop(con):
    return one(con, "SELECT * FROM estop WHERE id=1")


def _interlocks_ok(con) -> bool:
    p = _policy(con)
    if not p or not p["require_interlock"]:
        return True
    open_ones = rows(con, "SELECT * FROM interlocks WHERE closed=0")
    return len(open_ones) == 0


def list_axes():
    with db() as con:
        return rows(con, "SELECT * FROM axes ORDER BY id")


def list_commands():
    with db() as con:
        return rows(con, "SELECT * FROM commands ORDER BY id DESC LIMIT 80")


def list_segments():
    with db() as con:
        return rows(con, "SELECT * FROM segments ORDER BY id DESC LIMIT 40")


def get_policy():
    with db() as con:
        return _policy(con)


def set_policy(soft_limit: str, speed_cap: str, estop_clears_queue: bool, require_interlock: bool):
    with db() as con:
        con.execute(
            "UPDATE policy SET soft_limit=?, speed_cap=?, estop_clears_queue=?, require_interlock=? WHERE id=1",
            (soft_limit, speed_cap, 1 if estop_clears_queue else 0, 1 if require_interlock else 0),
        )
        log(con, "policy", f"限幅钉 soft={soft_limit} speed={speed_cap} 清队={estop_clears_queue} 互锁={require_interlock}")
        return {"结果": "已保存", "说明": "限幅钉已更新"}


def list_interlocks():
    with db() as con:
        return rows(con, "SELECT * FROM interlocks ORDER BY id")


def set_interlock(iid: str, closed: bool):
    with db() as con:
        before = one(con, "SELECT * FROM interlocks WHERE id=?", (iid,))
        if not before:
            return {"结果": "失败", "说明": f"无此互锁 {iid}"}
        con.execute("UPDATE interlocks SET closed=? WHERE id=?", (1 if closed else 0, iid))
        log(con, "interlock", f"{iid} → {'合' if closed else '开'}")
        _record_door_event(con, iid, bool(before["closed"]), bool(closed))
        return {"结果": "互锁已改", "说明": f"{iid} 现为{'闭合' if closed else '断开'}"}


def get_estop():
    with db() as con:
        return _estop(con)


def engage_estop(reason: str = "手动急停"):
    with db() as con:
        p = _policy(con)
        con.execute("UPDATE estop SET engaged=1, reason=? WHERE id=1", (reason,))
        con.execute("UPDATE axes SET state='estop'")
        cut = 0
        if p and p["estop_clears_queue"]:
            cur = con.execute(
                "UPDATE commands SET status='cut', note='急停切断' WHERE status IN ('queued','running')"
            )
            cut = cur.rowcount
        else:
            con.execute(
                "UPDATE commands SET status='held', note='急停冻结' WHERE status IN ('queued','running')"
            )
        log(con, "estop", f"急停按下 · {reason} · 影响指令 {cut if p and p['estop_clears_queue'] else '冻结在途'}")
        return {"结果": "急停已按下", "说明": reason}


def clear_estop():
    with db() as con:
        e = _estop(con)
        if not e or not e["engaged"]:
            return {"结果": "无需恢复", "说明": "急停柱本来就松开"}
        if not _interlocks_ok(con):
            return {"结果": "拒恢复", "说明": "互锁环未全部闭合，恢复钥打不开"}
        con.execute("UPDATE estop SET engaged=0, reason='' WHERE id=1")
        con.execute("UPDATE axes SET state='idle' WHERE state='estop'")
        log(con, "recover", "急停松开，轴回空闲")
        return {"结果": "已恢复", "说明": "急停柱松开，轴态灯回空闲"}


def enqueue_jog(axis_id: str, delta: float, speed: float | None = None):
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停柱按下，点动手失效"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁环未合，禁止点动"}
        if ax["state"] == "moving":
            return {"结果": "拒动", "说明": "该轴仍在运动中，先收口后再点动"}
        p = _policy(con)
        target = ax["pos"] + delta
        note = ""
        if p["soft_limit"] == "reject" and (target < ax["soft_min"] or target > ax["soft_max"]):
            log(con, "reject", f"{axis_id} 点动越软限拒发")
            return {"结果": "拒发", "说明": f"目标 {target:.1f} 越出软限 [{ax['soft_min']},{ax['soft_max']}]"}
        if p["soft_limit"] == "clamp":
            clamped = min(max(target, ax["soft_min"]), ax["soft_max"])
            if clamped != target:
                note = f"软限夹到 {clamped:.1f}"
                target = clamped
        spd = speed if speed is not None else ax["vel_limit"]
        if p["speed_cap"] == "cap" and spd > ax["vel_limit"]:
            spd = ax["vel_limit"]
            note = (note + " · " if note else "") + f"限速帽 {spd}"
        if p["speed_cap"] == "reject" and speed is not None and speed > ax["vel_limit"]:
            return {"结果": "拒发", "说明": f"速度 {speed} 超过轴限速 {ax['vel_limit']}"}
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'running', ?)",
            (axis_id, "jog", target, spd, note),
        )
        cid = cur.lastrowid
        con.execute("UPDATE axes SET pos=?, state='moving' WHERE id=?", (target, axis_id))
        con.execute("UPDATE commands SET status='done' WHERE id=?", (cid,))
        con.execute("UPDATE axes SET state='idle' WHERE id=?", (axis_id,))
        log(con, "jog", f"{axis_id} → {target:.1f} @ {spd}")
        return {"结果": "点动完成", "说明": f"{axis_id} 到 {target:.1f}" + (f"（{note}）" if note else ""), "指令号": cid}


def enqueue_goto(axis_id: str, target: float, speed: float | None = None):
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停柱按下"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁环未合"}
        if ax["state"] == "moving":
            return {"结果": "拒动", "说明": "该轴仍在运动中，先收口后再到位"}
        p = _policy(con)
        note = ""
        t = target
        if p["soft_limit"] == "reject" and (t < ax["soft_min"] or t > ax["soft_max"]):
            return {"结果": "拒发", "说明": "到位目标越软限"}
        if p["soft_limit"] == "clamp":
            t = min(max(t, ax["soft_min"]), ax["soft_max"])
            if t != target:
                note = f"软限夹到 {t:.1f}"
        spd = speed if speed is not None else ax["vel_limit"]
        if p["speed_cap"] == "cap" and spd > ax["vel_limit"]:
            spd = ax["vel_limit"]
            note = (note + " · " if note else "") + f"限速帽 {spd}"
        if p["speed_cap"] == "reject" and speed is not None and speed > ax["vel_limit"]:
            return {"结果": "拒发", "说明": "速度超轴限"}
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'done', ?)",
            (axis_id, "goto", t, spd, note),
        )
        con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (t, axis_id))
        log(con, "goto", f"{axis_id} goto {t:.1f}")
        return {"结果": "到位完成", "说明": f"{axis_id} → {t:.1f}", "指令号": cur.lastrowid}


def start_half(axis_id: str, target: float, label: str | None = None):
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停中"}
        # 停稳拒发闸：与途中开盖口分开的另一只开关，只守「轴已停稳 + 护罩已开」这段。
        # 它不是途中开盖账，也不能被它顶替；主轴起令时护罩闭合，故不受此闸。
        if _stop_gate(con) == "reject" and con.execute(
            "SELECT 1 FROM interlocks WHERE id='IL-DOOR' AND closed=0"
        ).fetchone():
            log(con, "stop_gate_reject", f"{axis_id} 已停稳且护罩已开，新令被停稳拒发闸拒（与途中开盖口分开）")
            return {"结果": "拒动", "说明": "停稳拒发闸：轴已停稳且护罩已开，不收新中途令"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁未合"}
        if ax["state"] == "moving":
            return {"结果": "拒动", "说明": "该轴已在运动中，先把上一笔收口或回退"}
        mid = (ax["pos"] + target) / 2.0
        lbl = label or (f"mid-{axis_id}-{int(mid)}" if axis_id == "J2" else "")
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note, label) VALUES (?,?,?,?, 'running', '半截在途', ?)",
            (axis_id, "half", target, ax["vel_limit"], lbl),
        )
        cid = cur.lastrowid
        con.execute("UPDATE axes SET pos=?, state='moving' WHERE id=?", (mid, axis_id))
        con.execute(
            "INSERT INTO half_cut(command_id, phase, note) VALUES (?,?,?)",
            (cid, "mid", f"已到中点 {mid:.1f}，待确认收口或回退"),
        )
        log(con, "half", f"{axis_id} 半截令 #{cid} 停在中点" + (f" · 工单标 {lbl}" if lbl else ""))
        return {"结果": "半截挂起", "说明": f"指令 {cid} 在中点 {mid:.1f}", "指令号": cid, "中点": mid, "工单标": lbl}


def finish_half(commit: bool, command_id: int | None = None, hold_ms: int | None = None):
    # 在途测试缝：只用在本进程、只在本服务函数内起作用的短眠，用来把「完结已发出未返回」
    # 的窗口撑开，供脚本在窗口内拉门。它不是产品语义，也不改变本单判据。
    if hold_ms:
        time.sleep(min(max(int(hold_ms), 0), 500) / 1000.0)
    with db() as con:
        h = one(con, "SELECT * FROM half_cut ORDER BY id DESC LIMIT 1")
        if not h or h["phase"] != "mid":
            return {"结果": "无半截", "说明": "没有待收口的半截令"}
        if command_id is not None and h["command_id"] != command_id:
            return {"结果": "无半截", "说明": f"最新半截令是 #{h['command_id']}，不是 #{command_id}"}
        cmd = one(con, "SELECT * FROM commands WHERE id=?", (h["command_id"],))
        if not cmd:
            return {"结果": "失败", "说明": "指令丢失"}
        ax = one(con, "SELECT * FROM axes WHERE id=?", (cmd["axis_id"],))
        if commit:
            door_rec = _open_mid_record(con, cmd["id"])
            if door_rec and door_rec["decision"] == "voided":
                rec = _close_mid_record(
                    con,
                    door_rec,
                    "failed",
                    ax["pos"] if ax else None,
                    "盖已拉开，作废档拒绝完结；本笔当场作废，终角不得贴原目标",
                )
                con.execute("UPDATE commands SET status='aborted', mid_door_note=? WHERE id=?",
                            ("途中开盖·当场作废·完结被拒", cmd["id"]))
                con.execute("UPDATE half_cut SET phase='aborted' WHERE id=?", (h["id"],))
                con.execute("UPDATE axes SET state='idle' WHERE id=?", (cmd["axis_id"],))
                log(con, "half_void", f"作废档·半截 #{cmd['id']} 盖已开，完结确认失败；轴停 {ax['pos'] if ax else '?'}，目标 {cmd['target']} 未达（账 #{rec['id']}）")
                return {
                    "结果": "完结失败·途中开盖作废",
                    "说明": f"护罩 IL-DOOR 已开，口档「当场作废」：指令 {cmd['id']} 当场作废，轴留 {ax['pos'] if ax else '?'}，未到目标 {cmd['target']}",
                    "指令号": cmd["id"],
                    "口档": "void",
                    "完结": "失败",
                    "终角": ax["pos"] if ax else None,
                    "原目标": cmd["target"],
                    "作废账": rec["id"],
                }
            con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (cmd["target"], cmd["axis_id"]))
            con.execute("UPDATE commands SET status='done', note='半截收口到位' WHERE id=?", (cmd["id"],))
            con.execute("UPDATE half_cut SET phase='committed' WHERE id=?", (h["id"],))
            rec = None
            if door_rec:
                rec = _close_mid_record(con, door_rec, "succeeded", cmd["target"], "盖已开仍许完结，终角到原目标")
                con.execute("UPDATE commands SET mid_door_note=? WHERE id=?", ("途中开盖·仍许完结·已完结", cmd["id"]))
            log(con, "half", f"半截 #{cmd['id']} 收口到 {cmd['target']}")
            out = {"结果": "半截收口", "说明": f"{cmd['axis_id']} 到 {cmd['target']}", "指令号": cmd["id"], "终角": cmd["target"], "原目标": cmd["target"]}
            if rec:
                out.update({"口档": "complete", "完结": "成功", "开盖账": rec["id"]})
                log(con, "mid_door_finish", f"仍许完结档·半截 #{cmd['id']} 盖已开仍完结成功，终角 {cmd['target']}（账 #{rec['id']}）")
            return out
        # rollback to pre-mid roughly: stay at mid recorded as abort
        door_rec = _open_mid_record(con, cmd["id"])
        con.execute("UPDATE axes SET state='idle' WHERE id=?", (cmd["axis_id"],))
        con.execute("UPDATE commands SET status='aborted', note='半截回退' WHERE id=?", (cmd["id"],))
        con.execute("UPDATE half_cut SET phase='aborted' WHERE id=?", (h["id"],))
        rec = None
        if door_rec:
            rec = _close_mid_record(con, door_rec, "aborted", ax["pos"] if ax else None, "盖已开且主动回退")
        log(con, "half", f"半截 #{cmd['id']} 回退，轴停在 {ax['pos'] if ax else '?'}")
        return {"结果": "半截回退", "说明": f"指令 {cmd['id']} 已中止，轴保持当前角", "终角": ax["pos"] if ax else None}


def _close_mid_record(con, rec: dict, outcome: str, final_pos, detail: str):
    con.execute(
        "UPDATE mid_door_records SET finish_outcome=?, final_pos=?, detail=? WHERE id=?",
        (outcome, final_pos, detail, rec["id"]),
    )
    return one(con, "SELECT * FROM mid_door_records WHERE id=?", (rec["id"],))



def add_segment(name: str, axis_id: str, waypoints: str):
    with db() as con:
        con.execute(
            "INSERT INTO segments(name, axis_id, waypoints, status) VALUES (?,?,?, 'draft')",
            (name, axis_id, waypoints),
        )
        log(con, "segment", f"轨迹段 {name} 草稿")
        return {"结果": "已登记", "说明": f"轨迹段 {name}"}


def run_segment(sid: int):
    with db() as con:
        seg = one(con, "SELECT * FROM segments WHERE id=?", (sid,))
        if not seg:
            return {"结果": "失败", "说明": "无此轨迹段"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒跑", "说明": "急停中"}
        if not _interlocks_ok(con):
            return {"结果": "拒跑", "说明": "互锁未合"}
        pts = [float(x.strip()) for x in seg["waypoints"].split(",") if x.strip()]
        if not pts:
            return {"结果": "失败", "说明": "路点空"}
        ax = one(con, "SELECT * FROM axes WHERE id=?", (seg["axis_id"],))
        if ax and ax["state"] == "moving":
            return {"结果": "拒跑", "说明": "该轴仍在运动中（中途令未收口），先收口或回退"}
        p = _policy(con)
        last = pts[-1]
        if p["soft_limit"] == "reject" and ax and (last < ax["soft_min"] or last > ax["soft_max"]):
            con.execute("UPDATE segments SET status='rejected' WHERE id=?", (sid,))
            return {"结果": "拒跑", "说明": "末点越软限"}
        if p["soft_limit"] == "clamp" and ax:
            last = min(max(last, ax["soft_min"]), ax["soft_max"])
        con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (last, seg["axis_id"]))
        con.execute("UPDATE segments SET status='done' WHERE id=?", (sid,))
        con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'done', ?)",
            (seg["axis_id"], "segment", last, ax["vel_limit"] if ax else 0, seg["name"]),
        )
        log(con, "segment", f"轨迹段 {seg['name']} 跑完 → {last}")
        return {"结果": "轨迹完成", "说明": f"{seg['name']} 末点 {last}"}


def list_events():
    with db() as con:
        return rows(con, "SELECT * FROM events ORDER BY id DESC LIMIT 100")


def list_half():
    with db() as con:
        return rows(con, "SELECT * FROM half_cut ORDER BY id DESC LIMIT 20")


def verify():
    with db() as con:
        axes = rows(con, "SELECT * FROM axes")
        open_cmds = rows(con, "SELECT * FROM commands WHERE status IN ('queued','running','held')")
        e = _estop(con)
        bad = []
        for ax in axes:
            if e and e["engaged"] and ax["state"] != "estop":
                bad.append(f"{ax['id']} 急停中却非 estop 态")
            if (not e or not e["engaged"]) and ax["state"] == "estop":
                bad.append(f"{ax['id']} 急停已松仍为 estop")
        for c in open_cmds:
            if e and e["engaged"] and c["status"] == "running":
                bad.append(f"指令 {c['id']} 急停下仍 running")
        # 对读：轴已停稳却仍挂可完结的未完中途令。
        for ax in axes:
            if ax["state"] != "moving":
                stuck = one(
                    con,
                    "SELECT * FROM commands WHERE kind='half' AND axis_id=? AND status IN ('running','held','queued') ORDER BY id DESC LIMIT 1",
                    (ax["id"],),
                )
                if stuck:
                    bad.append(f"{ax['id']} 已{ax['state']}却仍挂未完中途令 #{stuck['id']}，可完结口没关")
        ok = len(bad) == 0
        md = one(con, "SELECT * FROM mid_door_rule WHERE id=1")
        sg = one(con, "SELECT * FROM stop_gate WHERE id=1")
        return {
            "结果": "合缝" if ok else "撕裂",
            "说明": "指令册与轴态一致" if ok else "；".join(bad),
            "对齐": ok,
            "轴数": len(axes),
            "未完指令": len(open_cmds),
            "急停": bool(e and e["engaged"]),
            "途中开盖口": md["mode"] if md else None,
            "停稳拒发闸": sg["mode"] if sg else None,
            "未完中途令": len([c for c in open_cmds if c["kind"] == "half"]),
        }
