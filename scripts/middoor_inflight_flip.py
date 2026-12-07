#!/usr/bin/env python3
"""在途开盖闸：完结请求已发出、尚未返回时拉开护罩。

断言「口档作废却终角已到目标」不得出现；终局由真后端在下一次完结尝试时给出，
脚本只核对「发出当拍不预先宣称被杀/已成」。两档都跑。

退出码：0 合规；1 违例；2 环境/服务起不来。
"""
from __future__ import annotations
import argparse
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from middoor_harness import Backend, Checker, call, ENV, PASS, FAIL  # noqa: E402


def probe(c: Checker, mode: str) -> bool:
    c.lines.append(f"-- 在途中开盖 · {mode} 档 --")
    c.post("/途中开盖口", {"口档": mode})
    c.post("/互锁环/IL-DOOR", {"closed": True})
    if c.axis("J2")["state"] == "moving":
        print("  [SKIP] J2 仍运动中：先收口再跑本闸")
        return False

    j2 = c.axis("J2")
    target = j2["pos"] + 40 if j2["pos"] <= 80 else j2["pos"] - 40
    start = c.post("/半截令/起", {"axis_id": "J2", "target": target, "label": "shield-mid-flip"})
    cid = start.get("指令号")
    c.ok(cid is not None and c.axis("J2")["state"] == "moving", f"未完中途令 #{cid} 运动中")

    # 完结请求已发出、尚未返回：用后端在途测试缝把窗口撑开，
    # 发出完结（带 hold_ms）→ 窗口内拉门 → 等完结真正返回。
    holder = {}
    HOLD_MS = 150

    def fire():
        holder["fin"] = call(c.base, "/半截令/收", {"commit": True, "指令号": cid, "hold_ms": HOLD_MS}, timeout=15)

    th = threading.Thread(target=fire, daemon=True)
    th.start()
    time.sleep(HOLD_MS / 1000.0 * 0.6)  # 落在窗口内，不预设后端处理顺序
    c.post("/互锁环/IL-DOOR", {"closed": False})
    th.join(timeout=15)
    fin = holder.get("fin") or {}
    c.lines.append(f"  完结返回：{fin.get('结果')} · 完结={fin.get('完结')} · 指令号={cid}")

    # 当拍不能借「开盖」把本笔写成被杀：开盖账上不得有 killed 字样
    recs = [r for r in c.get("/途中开盖账") if r.get("command_id") == cid]
    rec = recs[0] if recs else {}
    c.ok(bool(rec), f"在途开盖确实记了账（{rec.get('decision')} / {rec.get('finish_outcome')}）")
    c.ok("killed" not in json.dumps(rec, ensure_ascii=False), "账上未写「已杀死」")
    c.ok("被杀" not in json.dumps(fin, ensure_ascii=False), "完结返回未宣称被杀")

    # 本闸要抓的违例：口档作废，却出现终角已到目标（开盖账或指令终态任一）。
    target = float(rec.get("target") if rec else target)
    pos_now = c.axis("J2")["pos"]
    violated = (
        (rec.get("decision") == "voided" and rec.get("finish_outcome") == "succeeded")
        or ("失败" not in str(fin.get("结果")) and fin.get("完结") == "成功" and "作废" in str(fin.get("结果")))
    )
    if mode == "void":
        c.ok(not violated, "未出现「作废档却终角已到目标」")
        c.ok(rec.get("finish_outcome") == "failed", f"在途开盖·作废档：账上完结=失败（{rec.get('finish_outcome')}）")
        c.ok(abs(pos_now - target) > 1e-6, f"在途开盖·作废档：终角 {pos_now} 未贴原目标 {target}")
        c.ok("失败" in str(fin.get("结果")), f"在途开盖·作废档：完结请求返回失败（{fin.get('结果')}）")
    else:
        # 仍许完结档：盖已开也能完结到原目标；在完结完成前不得宣称被杀。
        c.ok(rec.get("decision") == "allowed", f"在途开盖·仍许完结：账上口径 allowed（{rec.get('decision')}）")
        c.ok(rec.get("finish_outcome") == "succeeded", f"在途开盖·仍许完结：账上完结=成功（{rec.get('finish_outcome')}）")
        c.ok(abs(pos_now - target) < 1e-6, f"在途开盖·仍许完结：终角 {pos_now} 等于原目标 {target}")

    c.ok(c.get("/安切合缝").get("对齐") is True, "对读仍是合缝")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=None)
    args = ap.parse_args()
    c = Checker(args.base_url.rstrip("/")) if args.base_url else None
    backend = None
    tmp = None
    if c is None:
        tmp = tempfile.TemporaryDirectory(prefix="middoor-flip-")
        backend = Backend(Path(tmp.name) / "safecut.db")
        try:
            backend.start()
        except Exception as e:
            print(f"[FAIL] 起服务: {e}")
            return ENV
        c = Checker(backend.base)
    try:
        ran_any = False
        for mode in ("void", "complete"):
            ran_any = probe(c, mode) or ran_any
        if not ran_any:
            print("[FAIL] 两档都因前置不满足未跑，不能算合规")
            return FAIL
    finally:
        if backend:
            backend.stop()
        if tmp:
            tmp.cleanup()
    print("\n".join(c.lines))
    if c.fails:
        print(f"\n[FAIL] {len(c.fails)} 项违例")
        return FAIL
    print("\n[PASS] 在途开盖未出现作废档终角到目标")
    return PASS


if __name__ == "__main__":
    sys.exit(main())
