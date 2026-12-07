import React, { useEffect, useState } from "react";
import { api } from "../api";
import { formatResult } from "../format";

const MODES = [
  ["void", "当场作废", "盖开后对 shield-mid-jia 完结确认必败，终角不贴原目标"],
  ["complete", "仍许完结", "盖开后仍可完结到原目标；完结前不宣称本笔已被盖开杀死"],
];

/**
 * 途中开盖口：专指「未完中途令尚在运动、护罩被拉开」这一档。
 * 与「停稳拒发闸」分栏、各用各的开关——两闸不是同一个布尔。
 */
export default function MidDoor() {
  const [rule, setRule] = useState(null);
  const [gate, setGate] = useState(null);
  const [msg, setMsg] = useState("");
  const [bad, setBad] = useState(false);
  const loadRule = () => api.midDoor().then(setRule);
  const loadGate = () => api.stopGate().then(setGate);
  useEffect(() => { loadRule(); loadGate(); }, []);

  const pick = async (mode) => {
    const r = await api.setMidDoor(mode);
    setMsg(formatResult(r));
    setBad(r.结果 !== "口已拨");
    loadRule();
  };

  const pickGate = async (mode) => {
    const r = await api.setStopGate(mode);
    setMsg(formatResult(r));
    setBad(r.结果 !== "闸已拨");
    loadGate();
  };

  return (
    <div className="page">
      <h2>途中开盖口</h2>
      <p className="sub">
        护罩在未完中途令尚未收口时被拉开，只认一种口径。两档互拨，判断与终角要反过来。
      </p>

      <div className="panel">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <strong>途中开盖口</strong>
          <span className="tag">{rule ? (rule.口档 === "void" ? "当场作废" : "仍许完结") : "…"}</span>
        </div>
        <div className="row">
          {MODES.map(([mode, name, hint]) => (
            <button
              key={mode}
              type="button"
              className={rule && rule.口档 === mode ? "" : "ghost"}
              onClick={() => pick(mode)}
              title={hint}
            >
              {name}
            </button>
          ))}
        </div>
        <p className="sub">{rule ? `${rule.说明} · 当前口档 ${rule.口档}` : ""}</p>
      </div>

      <div className="panel" style={{ borderLeftColor: "var(--steel)" }}>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <strong>停稳拒发闸</strong>
          <span className="tag">{gate ? (gate.停稳拒发闸 === "reject" ? "停稳拒发" : "停稳放行") : "…"}</span>
        </div>
        <p className="sub">
          轴已停稳后的新令是否放行，与上面「途中开盖口」是两个开关。此处不改途中开盖口径。
        </p>
        <div className="row">
          {[["reject", "停稳拒发"], ["allow", "停稳放行"]].map(([mode, name]) => (
            <button
              key={mode}
              type="button"
              className={gate && gate.停稳拒发闸 === mode ? "" : "ghost"}
              onClick={() => pickGate(mode)}
            >
              {name}
            </button>
          ))}
        </div>
        <p className="sub">{gate ? gate.说明 : ""}</p>
      </div>

      {msg && <div className={"flash" + (bad ? " bad" : "")}>{msg}</div>}
    </div>
  );
}
