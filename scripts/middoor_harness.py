#!/usr/bin/env python3
"""途中开盖主链闸：造未完中途令 → 拉开护罩 → 完结确认 → 按口档断言成败与终角。

用法：
  python3 scripts/middoor_harness.py                 # 起临时后端，两档互拨各跑两轮
  python3 scripts/middoor_harness.py --base-url URL  # 打到已在跑的后端

退出码：0 全部合口；1 断言失败；2 环境/服务起不来。
"""
from __future__ import annotations
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASS, FAIL, ENV = 0, 1, 2


def call(base, path, body=None, timeout=8):
    url = base.rstrip("/") + urllib.parse.quote(path)
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return json.loads(raw)
        except Exception:
            return {"结果": "读失败", "说明": raw[:200]}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Backend:
    def __init__(self, db_path: Path):
        self.port = free_port()
        self.db_path = db_path
        self.proc = None

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}/api"

    def start(self):
        env = dict(os.environ, SAFECUT_DB=str(self.db_path), PYTHONPATH=str(ROOT / "backend"))
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", str(self.port), "--log-level", "warning"],
            cwd=str(ROOT / "backend"), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 25
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("后端进程提前退出")
            try:
                if call(self.base, "/健康", timeout=1.5):
                    return self
            except Exception:
                pass
            time.sleep(0.2)
        raise RuntimeError("后端 25 秒内未健康")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Checker:
    def __init__(self, base):
        self.base = base
        self.fails = []
        self.lines = []

    def ok(self, cond, msg):
        mark = "PASS" if cond else "FAIL"
        self.lines.append(f"  [{mark}] {msg}")
        if not cond:
            self.fails.append(msg)
        return cond

    def get(self, path):
        return call(self.base, path)

    def post(self, path, body):
        return call(self.base, path, body)

    def axis(self, aid):
        for a in self.get("/轴册"):
            if a["id"] == aid:
                return a
        return None

    def door(self):
        for il in self.get("/互锁环"):
            if il["id"] == "IL-DOOR":
                return il
        return None


def rule_of(c):
    r = c.get("/途中开盖口")
    return r.get("口档")


def run_round(c: Checker, mode: str, tag: str) -> int | None:
    """一轮：合门 → 挂未完中途令 → 拉门 → 完结 → 按档断言。返回令号。"""
    c.lines.append(f"-- {mode} 档 · {tag} --")
    # 口档确认（对面档须有独立入口）
    setr = c.post("/途中开盖口", {"口档": mode})
    c.ok(setr.get("结果") == "口已拨", f"口档可拨到 {mode}：{setr.get('结果')}")
    c.ok(rule_of(c) == mode, f"重读口档仍为 {mode}")

    # 先把护罩门合上，轴停稳后才允许挂令
    c.post("/互锁环/IL-DOOR", {"closed": True})
    c.ok(c.door()["closed"] is True or c.door()["closed"] == 1, "护罩门已闭合")

    j1_before = c.axis("J1")["pos"]
    j3_before = c.axis("J3")["pos"]

    j2 = c.axis("J2")
    c.lines.append(f"  J2 开跑前角 {j2['pos']} · 态 {j2['state']} · 抄 J1 {j1_before} / J3 {j3_before}")
    target = j2["pos"] - 40 if j2["pos"] > 80 else j2["pos"] + 40
    start = c.post("/半截令/起", {"axis_id": "J2", "target": target, "label": "shield-mid-jia"})
    cid = start.get("指令号")
    if not c.ok(start.get("结果") == "半截挂起" and cid is not None, f"未完中途令已挂（{start.get('结果')} 令号 {cid}）"):
        return None
    mid = c.axis("J2")
    c.ok(mid["state"] == "moving", "轴态灯仍为运动中")
    c.ok(abs(mid["pos"] - (j2["pos"] + target) / 2) < 1e-6, f"押到中点 {mid['pos']}")

    # 拉开护罩门（不点完结确认以外的任何东西）
    c.post("/互锁环/IL-DOOR", {"closed": False})
    door = c.door()
    c.ok(door["closed"] == 0 or door["closed"] is False, "护罩门已拉开")

    # 护罩沿时间条：闭合到拉开的相对未完令号顺序
    tl = c.get("/护罩时间条")
    opened = [e for e in tl if e["action"] == "opened"]
    c.ok(bool(opened) and opened[0]["pending_cmd"] == cid, f"时间条记下拉开 · 相对未完令 #{cid}")

    # 未提交前退出：口档与未完令号仍可读
    c.ok(rule_of(c) == mode, "开盖后未完结，口档仍可读")
    halfs = c.get("/半截令")
    c.ok(bool(halfs) and halfs[0]["command_id"] == cid and halfs[0]["phase"] == "mid",
         f"开盖后未完结，未完令 #{cid} 仍可读且为 mid")

    # 完结确认
    fin = c.post("/半截令/收", {"commit": True, "指令号": cid})
    pos_after = c.axis("J2")["pos"]
    rec = c.get("/途中开盖账")
    rec = rec[0] if rec else {}
    c.ok(rec.get("command_id") == cid, f"开盖账挂到令 #{cid}")

    if mode == "void":
        failed = fin.get("完结") == "失败" or "失败" in str(fin.get("结果")) or "作废" in str(fin.get("结果"))
        c.ok(failed, f"作废档：盖开后完结确认必须失败（{fin.get('结果')}）")
        c.ok(abs(pos_after - target) > 1e-6, f"作废档：终角 {pos_after} 不得贴原目标 {target}")
        c.ok(rec.get("finish_outcome") == "failed", f"作废档：账上完结=失败（{rec.get('finish_outcome')}）")
        cmd = [x for x in c.get("/指令槽") if x["id"] == cid]
        c.ok(bool(cmd) and cmd[0]["status"] == "aborted" and "开盖" in (cmd[0].get("mid_door_note") or ""),
             f"作废迹留在指令侧（{cmd[0]['status'] if cmd else '?'} / {cmd[0].get('mid_door_note') if cmd else ''}）")
    else:
        c.ok(fin.get("结完") == "成功" or fin.get("完结") == "成功" or "收口" in str(fin.get("结果")),
             f"仍许完结档：盖开后完结成功（{fin.get('结果')}）")
        c.ok(abs(pos_after - target) < 1e-6, f"仍许完结档：终角 {pos_after} 等于原目标 {target}")
        c.ok(rec.get("finish_outcome") == "succeeded", f"仍许完结档：账上完结=成功（{rec.get('finish_outcome')}）")

    # 完结完成前不得宣称被杀：开盖账在完结前只有 opened 决策，没有 killed 字段/说明
    c.ok("killed" not in json.dumps(rec, ensure_ascii=False), "账上不得出现「已杀死」字样")

    # 对读：主轴后不得留「轴已停稳却仍挂可完结未完令」
    ver = c.get("/安切合缝")
    c.ok(ver.get("对齐") is True, f"对读合缝（{ver.get('结果')} / {ver.get('说明')}）")

    # J1/J3 不得被误动
    c.ok(abs(c.axis("J1")["pos"] - j1_before) < 1e-6, "J1 未被误动")
    c.ok(abs(c.axis("J3")["pos"] - j3_before) < 1e-6, "J3 未被误动")

    # 旁证袋：轴已停稳（收口后）+ 盖仍开 → 停稳拒发闸拨「拒」时两档都拒；
    # 拨「放行」时不再顶替途中开盖口，新令另受护罩约束。证明主轴确实是「未完令遇开盖」。
    n_round_rec = len([r for r in c.get("/途中开盖账") if r.get("command_id") == cid])

    c.post("/停稳拒发闸", {"停稳拒发闸": "reject"})
    rej = c.post("/半截令/起", {"axis_id": "J2", "target": target, "label": "旁证-停稳拒"})
    c.ok("拒" in str(rej.get("结果")) or "失败" in str(rej.get("结果")),
         f"旁证·停稳拒闸：新令被拒（{rej.get('结果')}：{rej.get('说明')}）")
    c.ok("停稳拒发闸" in str(rej.get("说明")), "旁证·拒发确由停稳拒发闸发出，不是别的闸")
    c.ok(rej.get("指令号") is None, "旁证·停稳拒闸未落新令号")

    c.post("/停稳拒发闸", {"停稳拒发闸": "allow"})
    allow = c.post("/半截令/起", {"axis_id": "J2", "target": target, "label": "旁证-停稳放行"})
    c.ok(allow.get("结果") == "拒动" and "互锁" in str(allow.get("说明")),
         f"旁证·停稳放行：转由护罩约束（{allow.get('结果')}：{allow.get('说明')}）")
    c.ok(allow.get("指令号") is None, "旁证·停稳放行仍被护罩拦下，未落新令号")
    c.post("/停稳拒发闸", {"停稳拒发闸": "reject"})

    rec_after = [r for r in c.get("/途中开盖账") if r.get("command_id") == cid]
    c.ok(len(rec_after) == n_round_rec, "旁证未往本令的途中开盖账添笔")

    # 停稳拒发闸与途中开盖口不得共用一个开关
    c.post("/途中开盖口", {"口档": mode})
    sg = c.get("/停稳拒发闸").get("停稳拒发闸")
    c.ok(sg == "reject", "拨途中开盖口不牵动停稳拒发闸")
    c.ok(c.get("/途中开盖口").get("口档") == mode, "拨停稳拒发闸不牵动途中开盖口")

    # 事记分档
    ev = c.get("/事记卷")
    kinds = {e["kind"] for e in ev}
    want_kind = "half_void" if mode == "void" else "mid_door_finish"
    c.ok(want_kind in kinds, f"事记有独立档别 {want_kind}")
    detail_ok = any(("作废" in e["detail"] if mode == "void" else "仍许完结" in e["detail"]) for e in ev)
    c.ok(detail_ok, "事记详情能与人话对上本档")
    return cid


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=None)
    args = ap.parse_args()

    backend = None
    tmpdir = None
    if args.base_url:
        base = args.base_url.rstrip("/")
    else:
        tmpdir = tempfile.TemporaryDirectory(prefix="middoor-harness-")
        backend = Backend(Path(tmpdir.name) / "safecut.db")
        try:
            backend.start()
        except Exception as e:
            print(f"[FAIL] 起服务: {e}")
            return ENV
        base = backend.base

    c = Checker(base)
    try:
        # 独立入口 + 分栏：口档不寄生在限幅钉/停稳闸
        pol = c.get("/限幅钉")
        c.ok("口档" not in pol, "途中开盖口不在限幅钉里")
        c.ok(c.get("/途中开盖口").get("口档") in ("void", "complete"), "途中开盖口有独立读口")

        # 两档各两轮（同构复跑），口档互拨，成败与终角关系必须反过来
        cids = []
        cids.append(run_round(c, "void", "第一轮"))
        cids.append(run_round(c, "void", "同构第二轮"))
        cids.append(run_round(c, "complete", "第一轮"))
        cids.append(run_round(c, "complete", "同构第二轮"))

        # 拨回作废档，验证口不黏死
        back = c.post("/途中开盖口", {"口档": "void"})
        c.ok(back.get("结果") == "口已拨" and rule_of(c) == "void", "口档拨回作废档仍生效")

        # 冷库重启：口与未提交的未完令号仍在
        c.post("/互锁环/IL-DOOR", {"closed": True})
        pending = c.post("/半截令/起", {"axis_id": "J2", "target": 100 if c.axis("J2")["pos"] < 80 else 60,
                                        "label": "shield-mid-jia"})
        pend_id = pending.get("指令号")
        c.ok(pend_id is not None, f"冷重启前挂下未完令 #{pend_id}")
        if backend:
            backend.stop()
            backend.start()
            c.base = backend.base
            c.ok(rule_of(c) == "void", "冷重启后口档仍在")
            halfs = c.get("/半截令")
            c.ok(bool(halfs) and halfs[0]["command_id"] == pend_id and halfs[0]["phase"] == "mid",
                 f"冷重启后未完令 #{pend_id} 仍在")
    finally:
        if backend:
            backend.stop()
        if tmpdir:
            tmpdir.cleanup()

    print("\n".join(c.lines))
    if c.fails:
        print(f"\n[FAIL] {len(c.fails)} 项不合口")
        return FAIL
    print("\n[PASS] 两档互拨、同构复跑、冷重启与旁证全部合口")
    return PASS


if __name__ == "__main__":
    sys.exit(main())
