import React, { useEffect, useState } from "react";
import { api } from "../api";
import { formatResult } from "../format";

export default function Half() {
  const [axes, setAxes] = useState([]);
  const [axisId, setAxisId] = useState("J2");
  const [target, setTarget] = useState(100);
  const [list, setList] = useState([]);
  const [msg, setMsg] = useState("");
  const [bad, setBad] = useState(false);
  const load = () => api.halfList().then(setList);
  useEffect(() => { api.axes().then((a) => { setAxes(a); }); load(); }, []);
  const finish = async (commit) => {
    const latest = list.find((h) => h.phase === "mid");
    const r = await api.halfFinish(commit, latest ? latest.command_id : null);
    setMsg(formatResult(r));
    setBad(String(r.结果 || "").includes("失") || String(r.结果 || "").includes("拒"));
    load();
  };
  return (
    <div className="page">
      <h2>半截令</h2>
      <p className="sub">运动走到中点挂起。收口继续到位，或回退中止，轴角与指令状态一起变。</p>
      <p className="sub">开盖当拍的完结成败见 <a href="/unfinished">未完中途令</a> 页。</p>
      <div className="panel">
        <div className="row">
          <label>轴</label>
          <select value={axisId} onChange={(e) => setAxisId(e.target.value)}>
            {axes.map((a) => <option key={a.id} value={a.id}>{a.id}</option>)}
          </select>
          <label>目标</label>
          <input value={target} onChange={(e) => setTarget(e.target.value)} />
          <button type="button" onClick={async () => { setMsg(formatResult(await api.halfStart({ axis_id: axisId, target: Number(target), label: axisId === "J2" ? "shield-mid-jia" : null }))); load(); }}>起半截</button>
          <button type="button" className="ghost" onClick={() => finish(true)}>完结确认</button>
          <button type="button" className="danger" onClick={() => finish(false)}>回退</button>
        </div>
        <table>
          <thead><tr><th>号</th><th>指令</th><th>阶段</th><th>说明</th></tr></thead>
          <tbody>
            {list.map((h) => (
              <tr key={h.id}><td>{h.id}</td><td>{h.command_id}</td><td>{h.phase}</td><td>{h.note}</td></tr>
            ))}
          </tbody>
        </table>
        {msg && <div className={"flash" + (bad ? " bad" : "")}>{msg}</div>}
      </div>
    </div>
  );
}
