import React, { useEffect, useState } from "react";
import { api } from "../api";

const OUTCOME = {
  failed: "完结失败",
  succeeded: "完结成功",
  aborted: "已回退",
};

/**
 * 未完中途令页：看 shield-mid-jia 开盖当拍的完结成败与终角，
 * 加护罩时间条（闭合/拉开相对未完令号的先后）。
 */
export default function Unfinished() {
  const [cmds, setCmds] = useState([]);
  const [recs, setRecs] = useState([]);
  const [tl, setTl] = useState([]);

  const load = () => {
    api.commands().then(setCmds);
    api.midDoorRecords().then(setRecs);
    api.doorTimeline().then(setTl);
  };
  useEffect(() => { load(); }, []);

  const open = cmds.filter((c) => c.kind === "half" && ["running", "held", "queued"].includes(c.status));
  return (
    <div className="page">
      <h2>未完中途令</h2>
      <p className="sub">
        挂着的中途令、开盖当拍的完结成败、以及护罩闭合/拉开相对令号的先后。别事后口头补。
      </p>

      <div className="panel">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <strong>仍挂着的未完中途令</strong>
          <button type="button" className="ghost" onClick={load}>刷新</button>
        </div>
        {open.length === 0 ? (
          <p className="sub">当前没有未完中途令。</p>
        ) : (
          <table>
            <thead><tr><th>令号</th><th>轴</th><th>目标</th><th>工单标</th><th>状态</th><th>开盖标</th></tr></thead>
            <tbody>
              {open.map((c) => (
                <tr key={c.id}>
                  <td>#{c.id}</td><td>{c.axis_id}</td><td>{c.target}</td>
                  <td>{c.label || "-"}</td><td>{c.status}</td>
                  <td>{c.mid_door_note || "未开盖"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="panel">
        <strong>开盖当拍的完结账</strong>
        {recs.length === 0 ? (
          <p className="sub">还没有开盖命中未完中途令的记录。</p>
        ) : (
          <table>
            <thead>
              <tr><th>账</th><th>令号</th><th>轴</th><th>口档</th><th>决定</th><th>完结</th><th>终角</th><th>原目标</th></tr>
            </thead>
            <tbody>
              {recs.map((r) => (
                <tr key={r.id}>
                  <td>#{r.id}</td><td>#{r.command_id}</td><td>{r.axis_id}</td>
                  <td>{r.rule_mode === "void" ? "当场作废" : "仍许完结"}</td>
                  <td>{r.decision === "voided" ? "作废" : "仍许完结"}</td>
                  <td>{r.finish_outcome ? OUTCOME[r.finish_outcome] || r.finish_outcome : "未完待判"}</td>
                  <td>{r.final_pos != null ? Number(r.final_pos).toFixed(1) : "-"}</td>
                  <td>{r.target != null ? Number(r.target).toFixed(1) : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="panel">
        <strong>护罩时间条</strong>
        <p className="sub">只记护罩（IL-DOOR）闭合与拉开，以及相对当时未完中途令号。</p>
        {tl.length === 0 ? (
          <p className="sub">还没有护罩动作。</p>
        ) : (
          <table>
            <thead><tr><th>时间</th><th>护罩</th><th>动作</th><th>未完令</th><th>记</th></tr></thead>
            <tbody>
              {tl.map((t) => (
                <tr key={t.id}>
                  <td>{t.at}</td><td>{t.interlock_id}</td>
                  <td>{t.action === "opened" ? "拉开" : "闭合"}</td>
                  <td>{t.pending_cmd != null ? `#${t.pending_cmd}` : "-"}</td>
                  <td>{t.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
