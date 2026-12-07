async function req(path, opts = {}) {
  const r = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await r.text();
  let data;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { 结果: "读失败", 说明: text.slice(0, 200) };
  }
  if (!r.ok) throw new Error((data && (data.说明 || data.结果)) || r.statusText);
  return data;
}

export const api = {
  axes: () => req("/轴册"),
  commands: () => req("/指令槽"),
  segments: () => req("/轨迹段"),
  policy: () => req("/限幅钉"),
  setPolicy: (body) => req("/限幅钉", { method: "POST", body: JSON.stringify(body) }),
  interlocks: () => req("/互锁环"),
  setInterlock: (id, closed) => req(`/互锁环/${id}`, { method: "POST", body: JSON.stringify({ closed }) }),
  midDoor: () => req("/途中开盖口"),
  setMidDoor: (mode) => req("/途中开盖口", { method: "POST", body: JSON.stringify({ 口档: mode }) }),
  stopGate: () => req("/停稳拒发闸"),
  setStopGate: (mode) => req("/停稳拒发闸", { method: "POST", body: JSON.stringify({ 停稳拒发闸: mode }) }),
  midDoorRecords: () => req("/途中开盖账"),
  doorTimeline: () => req("/护罩时间条"),
  estop: () => req("/急停柱"),
  estopOn: (reason) => req("/急停柱/按下", { method: "POST", body: JSON.stringify({ reason }) }),
  recover: () => req("/恢复钥", { method: "POST", body: "{}" }),
  jog: (body) => req("/点动手", { method: "POST", body: JSON.stringify(body) }),
  goto: (body) => req("/到位令", { method: "POST", body: JSON.stringify(body) }),
  halfStart: (body) => req("/半截令/起", { method: "POST", body: JSON.stringify(body) }),
  halfFinish: (commit, 指令号 = null) => req("/半截令/收", { method: "POST", body: JSON.stringify({ commit, 指令号 }) }),
  halfList: () => req("/半截令"),
  addSeg: (body) => req("/轨迹段", { method: "POST", body: JSON.stringify(body) }),
  runSeg: (id) => req(`/轨迹段/${id}/跑`, { method: "POST", body: "{}" }),
  events: () => req("/事记卷"),
  verify: () => req("/安切合缝"),
  health: () => req("/健康"),
};
