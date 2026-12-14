/* 率土之滨军功系统 · 面板逻辑 */
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

async function api(path, opts) {
  const r = await fetch(path, opts);
  const j = await r.json();
  if (j.code !== 200) throw new Error(j.msg || "请求失败");
  return j.data;
}
const fmt = (n) => {
  if (n === null || n === undefined) return "-";
  if (Math.abs(n) >= 10000) return (n / 10000).toFixed(2) + "万";
  return n;
};

/* ---------------- Tab 切换 ---------------- */
$$(".tab").forEach((t) =>
  t.addEventListener("click", () => {
    $$(".tab").forEach((x) => x.classList.remove("active"));
    $$(".panel").forEach((x) => x.classList.remove("active"));
    t.classList.add("active");
    $("#" + t.dataset.tab).classList.add("active");
  })
);

/* ---------------- 总览 ---------------- */
async function loadOverview() {
  const d = await api("/api/v1/stats");
  $("#stat-cards").innerHTML = [
    ["同盟成员", d.counts.members], ["战报总量", d.counts.reports],
    ["今日战报", d.today_reports], ["在线采集端", d.counts.agents],
    ["主公簿", d.counts.books],
  ].map(([k, v]) => `<div class="card"><div class="v">${fmt(v)}</div><div class="k">${k}</div></div>`).join("");

  const tb = $("#agent-table tbody");
  tb.innerHTML = d.agents.map((a) => `
    <tr><td>${a.agent_id}</td><td>${a.role_name || "-"}</td>
    <td>${a.reports_seen}</td><td>${a.members_seen}</td><td>${a.last_seen_text}</td></tr>`).join("");
  $("#overview-empty").classList.toggle("hidden", d.counts.reports > 0 || d.counts.members > 0);
}

/* ---------------- 军功排行 ---------------- */
let curPeriod = "season";
$$("#period-seg button").forEach((b) =>
  b.addEventListener("click", () => {
    $$("#period-seg button").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    curPeriod = b.dataset.v;
    loadBoard();
  })
);

async function loadBoard() {
  const group = $("#board-group").value;
  const d = await api(`/api/v1/leaderboard?period=${curPeriod}&group=${encodeURIComponent(group)}`);
  $("#board-table tbody").innerHTML = d.rows.map((r) => `
    <tr>
      <td class="${r.rank <= 3 ? "rank" + r.rank : ""}">${r.rank}</td>
      <td>${r.name}</td><td>${r.group}</td><td>${fmt(r.power)}</td>
      <td class="score">${fmt(r.score)}</td>
      <td>${fmt(r.wuxun)}</td><td>${fmt(r.kills)}</td>
      <td>${r.battles}</td><td>${r.siege}</td><td>${r.demolish}</td>
      <td class="${r.attendance === 0 ? "zero-warn" : ""}">${r.attendance}</td>
    </tr>`).join("") || `<tr><td colspan="11" class="empty">暂无数据</td></tr>`;

  const w = d.rules.weights;
  const lbl = d.labels;
  $("#board-formula").textContent =
    "当前公式：军功 = " + Object.keys(lbl).filter((k) => w[k])
      .map((k) => `${lbl[k]}×${w[k]}`).join(" + ") + "（可在「军功规则」页调整）";
  $("#board-export").href = `/api/v1/export/leaderboard.csv?period=${curPeriod}`;

  const groups = [...new Set(d.rows.map((r) => r.group))];
  const sel = $("#board-group");
  const cur = sel.value;
  sel.innerHTML = `<option value="">全部分组</option>` +
    groups.map((g) => `<option value="${g}" ${g === cur ? "selected" : ""}>${g}</option>`).join("");
}

/* ---------------- 战报明细 ---------------- */
let repOffset = 0;
async function loadReports(append) {
  const name = $("#rep-name").value.trim();
  if (!append) repOffset = 0;
  const d = await api(`/api/v1/reports?name=${encodeURIComponent(name)}&limit=50&offset=${repOffset}`);
  const rowsHtml = d.rows.map((r) => `
    <tr data-bid="${r.battle_id}">
      <td>${r.time_text}</td><td>${r.wid_name || "-"}</td>
      <td>${r.garrison ? '<span class="tag demololish demolish">拆迁</span>' : '<span class="tag main">主力</span>'}</td>
      <td><span class="tag ${r.result === 1 ? "win" : "lose"}">${r.result === 1 ? "胜" : "其他"}</span></td>
      <td>${r.attack_name}<br><small style="color:var(--muted)">${r.attack_union_name}</small></td>
      <td>${fmt(r.attacker_xwc)}</td>
      <td>${r.defend_name}<br><small style="color:var(--muted)">${r.defend_union_name}</small></td>
      <td>${fmt(r.defender_xwc)}</td>
    </tr>`).join("");
  $("#rep-table tbody").innerHTML = append
    ? $("#rep-table tbody").innerHTML + rowsHtml
    : rowsHtml || `<tr><td colspan="8" class="empty">暂无战报</td></tr>`;
  repOffset += d.rows.length;
  $("#rep-total").textContent = `共 ${d.total} 条，已加载 ${repOffset}`;
  $("#rep-export").href = `/api/v1/export/reports.csv?name=${encodeURIComponent(name)}`;
}

/* ---------------- 战报详情 ---------------- */
function renderDetail(d) {
  const nameOf = (id) => d.hero_names?.[id] || `武将${id}`;
  const skillNameOf = (id) => d.skill_names?.[id] || `战法${id}`;
  const gearNameOf = (id) => d.gear_names?.[id] || `宝物${id}`;
  const armyNameOf = (id) => d.army_names?.[id] || "";
  const featureOf = (id) => d.gear_feature_names?.[id] || null;
  const policyOf = (id) => d.hero_policies?.[id] || null;
  const iconOf = (id) => (d.hero_icons?.[id]) || id;
  const sideBlock = (label, side, stats) => {
    if (!side && !stats) return "";
    const units = stats?.units || [];
    const statRows = units.map((u) => {
      const idx = u.unit <= 3 ? u.unit - 1 : u.unit - 4;  // 攻方unit1-3 / 守方unit4-6
      const st = side?.heroes?.find((h) => h.hero_id === u.hero_id) || side?.heroes?.[idx] || {};
      const hid = u.hero_id || st.hero_id || 0;
      const feat = st.gear?.effect ? featureOf(st.gear.effect) : null;
      const gear = st.gear?.id ? `${gearNameOf(st.gear.id)}${st.gear.level ? "+" + st.gear.level : ""}` : "";
      const pol = policyOf(hid);
      return `<tr>
        <td class="hero-cell"><img class="hero-img" src="${heroIcon(iconOf(hid))}" loading="lazy" onerror="this.style.display='none'"><b>${nameOf(hid)}</b>
          <small>Lv.${u.level || st.level || 0} <span class="stars">${"★".repeat(st.red_stars || 0)}</span>
          ${st.troop_type ? " · " + (armyNameOf(st.troop_type) || st.troop_type) : ""}</small>
          ${gear ? `<small title="${st.gear.effect ? "词条ID " + st.gear.effect : ""}">${gear}${feat ? " · " + feat.name + "·" + feat.level : ""}</small>` : ""}
          ${pol && pol.name ? `<small title="${(pol.desc || "").replace(/"/g, "&quot;")}">📜 ${pol.name}</small>` : ""}</td>
        <td>${fmt(u.troops_init)}</td><td>${fmt(u.troops_left ?? 0)}</td>
        <td class="zero-warn">${fmt(u.loss)}</td>
        <td>${fmt(u.normal_damage)}</td><td>${fmt(u.skill_damage)}</td>
        <td>${u.skill_casts}</td><td>${fmt(u.rescue)}</td>
        <td>${fmt(u.wounded_this_battle ?? 0)}</td><td>${fmt(u.wounded_total ?? 0)}</td>
      </tr>`;
    }).join("");
    const skillRows = units.map((u) => `
      <tr><td class="hero-cell"><b>${nameOf(u.hero_id)}</b></td><td colspan="7">
        普攻 ${u.normal_casts ?? "-"} 次 · 杀伤 ${fmt(u.normal_damage)}　|
        ${(u.skill_stats || []).map((s) => `${skillNameOf(s.skill_id)} ${s.casts}次 杀伤${fmt(s.damage)}${s.rescue ? ` 救援${fmt(s.rescue)}` : ""}`).join("　|　")}
      </td></tr>`).join("");
    return `<div class="side-block"><h4>${label}${side ? `　${side.name}（${side.union}）　总兵力 ${fmt(side.total_troops)}` : ""}</h4>
      ${statRows ? `<table class="tbl"><thead><tr>
        <th>武将</th><th>初始兵力</th><th>剩余</th><th>损失</th>
        <th>普通杀伤</th><th>战法杀伤</th><th>释放</th><th>救援</th>
        <th>本场伤兵</th><th>总伤兵</th></tr></thead><tbody>${statRows}</tbody></table>` : "<div class='empty'>暂无回放数据</div>"}
      ${skillRows ? `<table class="tbl" style="margin-top:8px"><thead><tr><th>武将</th><th>战法统计</th></tr></thead><tbody>${skillRows}</tbody></table>` : ""}
    </div>`;
  };
  const atkUnits = (d.stats?.units || []).filter((u) => u.unit <= 3);
  const defUnits = (d.stats?.units || []).filter((u) => u.unit > 3);
  $("#detail-body").innerHTML =
    (d.outcome || d.rewards
      ? `<div style="background:var(--card);border:1px solid var(--border);border-radius:8px;padding:10px 14px;margin-bottom:12px;line-height:2">
        ${d.outcome ? `<b style="font-size:16px;color:${d.outcome.win === false ? "var(--muted-foreground)" : "var(--accent)"}">【${d.outcome.label}】</b>` : ""}
        ${d.rewards ? `
          ${d.rewards.morale ? `<span style="margin-left:12px">士气<b>${d.rewards.morale > 0 ? "+" : ""}${d.rewards.morale}</b></span>` : ""}
          <span style="margin-left:12px">武勋<b>+${d.rewards.wuxun}</b></span>
          <span style="margin-left:12px">同盟经验<b>+${d.rewards.union_exp}</b></span>
          ${d.rewards.nation_exp ? `<span style="margin-left:12px">国家经验<b>+${d.rewards.nation_exp}</b></span>` : ""}
          <span style="margin-left:12px">获得贡献：<b>${d.rewards.contribution}</b></span>` : ""}
       </div>`
      : "") +
    (d.static ? `<div class="hint">${d.static.wid_name || ""}　${d.static.result === 1 ? "胜" : "其他"}</div>` : "") +
    ((d.has_replay || d.has_static)
      ? sideBlock("我方/攻方", d.static?.attack, { units: atkUnits }) +
        sideBlock("敌方/守方", d.static?.defend, { units: defUnits })
      : "<div class='empty'>该战报尚未被采集端捕获回放数据（在盟友电脑挂机采集后即可查看）</div>");
}

async function openDetail(bid) {
  try {
    const d = await api(`/api/v1/report_detail?battle_id=${bid}`);
    renderDetail(d);
    $("#detail-modal").classList.remove("hidden");
    $("#detail-title").textContent = `战报详情 #${bid}`;
  } catch (e) {
    alert("加载详情失败: " + e.message);
  }
}

/* ---------------- 攻城考勤 ---------------- */
async function loadAttendance() {
  const wid = $("#att-wid").value.trim();
  const d = await api(`/api/v1/attendance?wid=${encodeURIComponent(wid)}`);
  $("#att-events").innerHTML = d.events.map((e) => `
    <div class="ev">
      <h4>${e.wid_name || "坐标 " + e.wid} —— ${e.window_text} 起 · ${e.member_count} 人出勤</h4>
      <table class="tbl">
        <thead><tr><th>玩家</th><th>主力次数</th><th>拆迁次数</th><th>主力队伍</th><th>拆迁队伍</th></tr></thead>
        <tbody>${e.members.map((m) => `
          <tr><td>${m.name}</td><td>${m.atk_num}</td><td>${m.dis_num}</td>
          <td>${m.atk_team_num}</td><td>${m.dis_team_num}</td></tr>`).join("")}
        </tbody>
      </table>
    </div>`).join("") || `<div class="empty">暂无攻城事件</div>`;
}

/* ---------------- 成员 ---------------- */
async function loadMembers() {
  const d = await api("/api/v1/members");
  $("#mem-table tbody").innerHTML = d.rows.map((m) => `
    <tr><td>${m.name}</td><td>${m.group_name}</td><td>${fmt(m.power)}</td>
    <td class="${m.wu === 0 ? "zero-warn" : ""}">${fmt(m.wu)}</td>
    <td>${fmt(m.contribute_total)}</td><td>${fmt(m.contribute_week)}</td></tr>`).join("")
    || `<tr><td colspan="6" class="empty">暂无成员（打开同盟成员面板后自动同步）</td></tr>`;
}

/* ---------------- 规则 ---------------- */
async function loadRules() {
  const d = await api("/api/v1/rules");
  $("#rule-weights").innerHTML = Object.entries(d.labels).map(([k, label]) => `
    <div class="rule-item">
      <label>${label} 权重（${k}）</label>
      <input type="number" step="0.1" data-w="${k}" value="${d.rules.weights[k] ?? 0}">
    </div>`).join("");
  $("#rule-exclude-npc").checked = !!d.rules.exclude_npc;
  $("#rule-count-defense").checked = !!d.rules.count_defense;
  $("#rule-window").value = d.rules.attendance_window_hours || 4;
}

async function saveRules() {
  const weights = {};
  $$("#rule-weights input").forEach((i) => (weights[i.dataset.w] = parseFloat(i.value) || 0));
  const body = {
    weights,
    exclude_npc: $("#rule-exclude-npc").checked,
    count_defense: $("#rule-count-defense").checked,
    attendance_window_hours: parseInt($("#rule-window").value) || 4,
  };
  await api("/api/v1/rules", {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-Agent-Token": localStorage.getItem("adminToken") || "" },
    body: JSON.stringify(body),
  });
  $("#rule-msg").textContent = "✓ 已保存并生效";
  setTimeout(() => ($("#rule-msg").textContent = ""), 3000);
}

/* ---------------- 官方图鉴 ---------------- */
const CDN = "https://g0.gph.netease.com/ngsocial/community/stzb";
const heroIcon = (id) => `${CDN}/cn/cards/cut/card_small_${id}.jpg?gameid=g10`;
const gearIcon = (id) => `${CDN}/cn/gears/gear_icon/gear_icon_${id}.jpg?gameid=g10`;
const SKILL_TYPE_ICON = { "指挥": "001", "主动": "002", "被动": "003", "追击": "004" };
const skillIcon = (type) =>
  `${CDN}/front_end/img/jineng/tactics_${SKILL_TYPE_ICON[type] || "001"}.png?gameid=g10`;

const LIB_COLS = {
  heroes: (r) => `<td>${r.id}</td>
    <td class="lib-name"><img class="lib-icon card" src="${heroIcon(r.icon_id || r.id)}" loading="lazy" onerror="this.style.visibility='hidden'"><b>${r.name}</b></td>
    <td>${r.country}</td><td>${r.cost}</td>
    <td>${r.attack}</td><td>${r.def}</td><td>${r.intelligence}</td><td>${r.speed}</td>
    <td>${r.method_name || "-"}</td><td title="${(r.desc || "").replace(/"/g, "&quot;")}">${r.policy_name || "-"}</td>`,
  skills: (r) => `<td>${r.id}</td>
    <td class="lib-name"><img class="lib-icon" src="${skillIcon(r.type)}" loading="lazy" onerror="this.style.visibility='hidden'"><b>${r.name}</b></td>
    <td>${r.quality || "-"}</td><td>${r.type || "-"}</td>
    <td>${r.target || "-"}</td><td>${r.distance || "-"}</td><td>${r.probability || "-"}</td>
    <td class="lib-desc">${(r.desc || "").slice(0, 90)}${(r.desc || "").length > 90 ? "…" : ""}</td>`,
  gears: (r) => `<td>${r.id}</td>
    <td class="lib-name"><img class="lib-icon" src="${gearIcon(r.id)}" loading="lazy" onerror="this.style.visibility='hidden'"><b>${r.name}</b></td>
    <td>${r.quality || "-"}</td><td>${r.type || "-"}</td>
    <td>${r.skill_name || "-"}</td><td class="lib-desc">${r.skill_desc || "-"}</td><td>${r.obtain || "-"}</td>`,
};

async function loadLib(type) {
  const q = document.getElementById(`lib-${type}-q`).value.trim();
  const d = await api(`/api/v1/lib?type=${type}&q=${encodeURIComponent(q)}`);
  const cols = LIB_COLS[type];
  document.querySelector(`#lib-${type}-table tbody`).innerHTML =
    d.rows.map((r) => `<tr data-lid="${r.id}">${cols(r)}</tr>`).join("") ||
    `<tr><td colspan="10" class="empty">无匹配结果</td></tr>`;
  document.getElementById(`lib-${type}-count`).textContent = `共 ${d.total} 条`;
}

/* ---------------- 图鉴详情 ---------------- */
const LIB_OFFICIAL = {
  heroes: (id) => `https://stzb.163.com/herolist/${id}.html`,
  skills: (id) => `https://stzb.163.com/jinenglist/${id}.html`,
  gears: (id) => `https://stzb.163.com/baowulist/${id}.html`,
};

function detailSection(title, inner) {
  return `<div class="side-block"><h4>${title}</h4>${inner}</div>`;
}
function kvGrid(pairs) {
  return `<div class="kv-grid">${pairs.filter((p) => p[1] !== undefined && p[1] !== null && p[1] !== "")
    .map(([k, v]) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`).join("")}</div>`;
}

function renderHeroDetail(x) {
  return `
  <div class="lib-hero-head">
    <img class="hero-img big" src="${heroIcon(x.iconId || x.id)}" onerror="this.style.display='none'">
    <div><h2>${x.name} <small class="chip">${x.country} · ${x.type}</small> <small class="chip">${x.quality || ""}</small></h2>
    <div class="hint">${x.sex || ""} · COST ${x.cost} · 攻击距离 ${x.distance} · ${x.type_availible || ""}</div></div>
  </div>
  ${detailSection("基础属性（+每级成长）", kvGrid([
    ["攻击", `${x.attack}　<span class="hint">(+${x.attGrow})</span>`],
    ["防御", `${x.def}　<span class="hint">(+${x.defGrow})</span>`],
    ["谋略", `${x.ruse}　<span class="hint">(+${x.ruseGrow})</span>`],
    ["速度", `${x.speed}　<span class="hint">(+${x.speedGrow})</span>`],
    ["攻城", `${x.siege}　<span class="hint">(+${x.siegeGrow})</span>`],
  ]))}
  ${x.methodName ? detailSection("自带战法", `
    <div class="skill-card"><b>${x.methodName}</b>
    <div class="hint">${x.methodDesc || ""}</div>
    ${x.methodId ? `<a class="link" onclick="openLibDetail('skills', ${x.methodId})">查看战法详情 →</a>` : ""}</div>`) : ""}
  ${x.policyName ? detailSection("政策", `
    <div class="skill-card"><b>📜 ${x.policyName}</b><div class="hint">${x.policyDesc || ""}</div></div>`) : ""}
  ${x.groupName ? detailSection("称号组合", `
    <div class="skill-card"><b>${x.groupName}</b><div class="hint">${(x.group || "").replace(/^.*?成员:/, "成员: ")}</div></div>`) : ""}
  ${x.desc ? detailSection("武将生平", `<div class="hint">${x.desc}</div>`) : ""}`;
}

function renderSkillDetail(x) {
  return `
  <div class="lib-hero-head">
    <img class="hero-img" src="${skillIcon(x.type)}" onerror="this.style.display='none'">
    <div><h2>${x.name} <small class="chip">${x.zfQuality || ""}</small> <small class="chip">${x.type || ""}</small></h2>
    <div class="hint">${x.effect ? "效果标签: " + x.effect : ""}</div></div>
  </div>
  ${detailSection("战法效果", `<div class="skill-card"><b>${x.desc || ""}</b></div>`)}
  ${detailSection("基本参数", kvGrid([
    ["目标", x.targetType || x.targetShow], ["有效距离", x.distance],
    ["发动率", x.probability], ["适用兵种", x.soldierType],
    ["可配置数量", x.skillCount], ["研究星级", x.studyStar],
  ]))}
  ${(x.studyDesc || x.studyDesc2) ? detailSection("获取途径", `
    <div class="skill-card">${x.studyDesc ? `<div>${x.studyDesc}</div>` : ""}
    <div class="hint">${x.studyDesc2 || ""}</div></div>`) : ""}
  ${(x.disassembleHero1 || x.dismantling) ? detailSection("拆解武将", `
    <div class="skill-card">${[x.disassembleHero1, x.disassembleHero2, x.disassembleHero3].filter(Boolean).join("　")}</div>`) : ""}
  ${x.notice ? detailSection("提示", `<div class="hint">${x.notice}</div>`) : ""}`;
}

function renderGearDetail(x) {
  return `
  <div class="lib-hero-head">
    <img class="hero-img" src="${gearIcon(x.id)}" onerror="this.style.display='none'">
    <div><h2>${x.name} <small class="chip">${x.quality || ""}</small> <small class="chip">${x.type || ""}</small></h2></div>
  </div>
  ${x.skillName ? detailSection("宝物技能", `
    <div class="skill-card"><b>${x.skillName}</b><div class="hint">${x.skillDesc || ""}</div></div>`) : ""}
  ${detailSection("基本信息", kvGrid([
    ["装备条件", x.condition], ["获取方式", x.obtain],
    ["可附魔", x.ironEnchant === "yes" ? "是" : (x.ironEnchant || "")],
  ]))}
  ${x.desc ? detailSection("宝物背景", `<div class="hint">${x.desc}</div>`) : ""}`;
}

const LIB_DETAIL_RENDER = { heroes: renderHeroDetail, skills: renderSkillDetail, gears: renderGearDetail };

async function openLibDetail(type, id) {
  const d = await api(`/api/v1/lib_detail?type=${type}&id=${id}`);
  const x = d.detail;
  $("#lib-modal-title").textContent = `${{ heroes: "武将", skills: "战法", gears: "宝物" }[type]}详情 · ${x.name}`;
  $("#lib-modal-link").href = LIB_OFFICIAL[type](id);
  $("#lib-modal-body").innerHTML = LIB_DETAIL_RENDER[type](x);
  $("#lib-modal").classList.remove("hidden");
}

/* ---------------- 初始化 ---------------- */
$("#board-refresh").addEventListener("click", loadBoard);
$("#rep-refresh").addEventListener("click", () => loadReports(false));
$("#rep-more").addEventListener("click", () => loadReports(true));
$("#att-refresh").addEventListener("click", loadAttendance);
$("#rule-save").addEventListener("click", saveRules);
$("#rep-name").addEventListener("keydown", (e) => e.key === "Enter" && loadReports(false));
$("#rep-table").addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-bid]");
  if (tr) openDetail(tr.dataset.bid);
});
$("#detail-close").addEventListener("click", () => $("#detail-modal").classList.add("hidden"));
$("#lib-modal-close").addEventListener("click", () => $("#lib-modal").classList.add("hidden"));
["heroes", "skills", "gears"].forEach((t) => {
  const inp = document.getElementById(`lib-${t}-q`);
  inp.addEventListener("keydown", (e) => e.key === "Enter" && loadLib(t));
  document.querySelector(`#lib-${t}-table`).addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-lid]");
    if (tr && !e.target.closest("a")) openLibDetail(t, tr.dataset.lid);
  });
  loadLib(t).catch(console.error);
});

/* ---------------- 城池坐标 ---------------- */
async function loadCities() {
  const raw = document.getElementById("cities-q").value.trim();
  const kind = document.getElementById("cities-kind").value;
  let url = "/api/v1/cities?";
  const m = raw.match(/^(\d{1,4})\s*[,，\s]\s*(\d{1,4})$/); // (292,395) / 292,395
  if (m) {
    url += `x=${m[1]}&y=${m[2]}`;
  } else {
    url += `q=${encodeURIComponent(raw)}`;
  }
  if (kind) url += `&kind=${encodeURIComponent(kind)}`;
  const d = await api(url);
  document.querySelector("#cities-table tbody").innerHTML =
    d.rows
      .map(
        (r) => `<tr data-wid="${r.wid}" data-cname="${r.name}">
      <td><b>${r.name}</b></td>
      <td><span class="tag">${r.kind}</span></td>
      <td><b>(${r.x},${r.y})</b></td>
      <td class="hint">${r.wid}</td>
    </tr>`
      )
      .join("") || `<tr><td colspan="4" class="empty">无匹配结果</td></tr>`;
  document.getElementById("cities-count").textContent = `共 ${d.total} 条`;
}
document.getElementById("cities-q")
  .addEventListener("keydown", (e) => e.key === "Enter" && loadCities());
loadCities().catch(console.error);

/* ---------------- 城池详情弹层 ---------------- */
function rankTable(rows, label) {
  if (!rows || !rows.length) return `<div class="empty">暂无${label}数据</div>`;
  return `<table class="tbl"><thead><tr><th>名次</th><th>玩家</th><th>${label}</th></tr></thead>
    <tbody>${rows.map((r) => `<tr><td>${r.rank}</td><td>${r.name}</td><td><b>${r.score}</b></td></tr>`).join("")}</tbody></table>`;
}

async function openCity(wid, name) {
  const d = await api(`/api/v1/city_live?wid=${wid || ""}${!wid && name ? `&name=${encodeURIComponent(name)}` : ""}`);
  const live = d.live || {};
  const st = d.static || {};
  const title = live.name || st.name || name || `wid ${wid}`;
  document.getElementById("city-modal-title").textContent =
    `${title} · ${st.kind || "城池"} (${st.x ?? "-"},${st.y ?? "-"})`;
  const info = d.has_live
    ? `<table class="tbl"><tbody>
        <tr><td>所属同盟</td><td><b>${live.union_name || "-"}</b></td>
            <td>关系</td><td>${live.relation || "-"}</td></tr>
        <tr><td>盟主</td><td>${live.leader_name || "-"}</td>
            <td>首次占领</td><td>${live.first_time ? new Date(live.first_time * 1000).toLocaleString() : "-"}</td></tr>
        <tr><td>耐久度</td><td>${live.durability ?? "-"}</td>
            <td>采集时间</td><td>${live.captured_at ? new Date(live.captured_at * 1000).toLocaleString() : "-"}</td></tr>
       </tbody></table>`
    : `<div class="empty">该城池尚未采集实时数据 —— 在游戏里点开它的城池面板，采集端会自动入库（约 5 秒）</div>`;
  document.getElementById("city-modal-body").innerHTML = `
    ${info}
    <h4 style="margin:12px 0 6px">⚔️ 灭敌战功排行</h4>${rankTable(live.kill_rank, "灭敌战功")}
    <h4 style="margin:12px 0 6px">🏯 攻城战功排行</h4>${rankTable(live.siege_rank, "攻城战功")}`;
  document.getElementById("city-modal").classList.remove("hidden");
}
document.addEventListener("click", (e) => {
  const tr = e.target.closest("#cities-table tr[data-wid]");
  if (tr) openCity(tr.dataset.wid, tr.dataset.cname);
});
document.getElementById("city-modal-close").addEventListener("click", () =>
  document.getElementById("city-modal").classList.add("hidden"));

/* ---------------- 深度分析 ---------------- */
async function loadAnalytics() {
  const d = await api("/api/v1/territory");
  document.getElementById("terr-total").textContent = d.total_tiles;
  const mine = (d.unions || []).find((u) => u.union_name === d.my_union);
  document.getElementById("terr-mine").textContent = mine ? mine.tiles : 0;
  document.getElementById("terr-contacts").textContent = (d.contacts || []).length;
  document.getElementById("terr-table").innerHTML = (d.unions || []).map((u) =>
    `<tr><td>${esc(u.union_name) || "(无主)"}</td><td>${u.tiles}</td>
     <td>(${u.min_x},${u.min_y})-(${u.max_x},${u.max_y})</td></tr>`).join("");
  document.getElementById("contact-table").innerHTML = (d.contacts || []).map((c) =>
    `<tr><td>${esc(c.union_name)}</td><td>${c.border_tiles}</td></tr>`).join("")
    || `<tr><td colspan="2">暂无接壤（地图样本覆盖不足时无结果）</td></tr>`;

  const ad = await api("/api/v1/analytics");
  document.getElementById("watch-table").innerHTML = (ad.watchlist || []).map((w) =>
    `<tr><td>${esc(w.name)}</td><td>${esc(w.union)}</td><td>${w.battles}</td>
     <td>${w.wins}</td><td>${w.losses}</td><td>${w.draws}</td>
     <td>${w.last ? new Date(w.last * 1000).toLocaleDateString() : "-"}</td></tr>`).join("")
    || `<tr><td colspan="7">近 7 天暂无数据</td></tr>`;
  const maxH = Math.max(1, ...(ad.hourly || []));
  document.getElementById("hourly-chart").innerHTML = (ad.hourly || []).map((v, i) =>
    `<div class="hbar" title="${i}:00 = ${v}场"><i style="height:${Math.round(v / maxH * 100)}%"></i><s>${i % 6 === 0 ? i : ""}</s></div>`).join("");
  const rc = ad.red_census || {my: [], enemy: []};
  document.getElementById("red-my-head").textContent = `我盟（${d.my_union || "?"}）`;
  document.getElementById("red-table").innerHTML = rc.my.map((v, i) =>
    `<tr><td>${"★".repeat(i) || "无星"}</td><td>${v}</td><td>${rc.enemy[i] || 0}</td></tr>`).join("");
  document.getElementById("forecast-table").innerHTML = (ad.siege_forecast || []).map((f) =>
    `<tr><td>${esc(f.name)}</td><td>${f.durability}</td><td>${f.rate_per_hour}</td>
     <td>${f.eta_hours < 48 ? f.eta_hours + " 小时" : (f.eta_hours / 24).toFixed(1) + " 天"}</td></tr>`).join("")
    || `<tr><td colspan="4">暂无足够耐久样本（点击城池自动积累）</td></tr>`;
  document.getElementById("inactive-table").innerHTML = (ad.inactive_members || []).map((m) =>
    `<tr><td>${esc(m.name)}</td><td>${m.power}</td><td>${m.wu}</td><td>${m.contribute_week}</td></tr>`).join("")
    || `<tr><td colspan="4">暂无（成员均在出战或样本不足）</td></tr>`;
}

/* ---------------- 态势地图 ---------------- */
const warMap = { data: null, scale: 0.6, ox: 20, oy: 20 };

function unionColor(name, my) {
  if (!name) return "#3a3f4b";
  if (name === my) return "#f5c542";
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % 360;
  return `hsl(${h}, 55%, 52%)`;
}

function drawWarMap() {
  const cv = document.getElementById("war-map");
  const ctx = cv.getContext("2d");
  const d = warMap.data;
  if (!d) return;
  const s = warMap.scale, ox = warMap.ox, oy = warMap.oy;
  const Y = (y) => 1500 - y;
  ctx.fillStyle = "#12151c";
  ctx.fillRect(0, 0, cv.width, cv.height);
  for (const t of d.tiles) {
    ctx.fillStyle = unionColor(t.u, d.my_union);
    ctx.globalAlpha = t.u === d.my_union ? 0.95 : 0.45;
    const sz = Math.max(3.5, s);
    ctx.fillRect(ox + t.x * s - (sz - s) / 2, oy + Y(t.y) * s - (sz - s) / 2, sz, sz);
  }
  ctx.globalAlpha = 1;
  for (const c of d.cities) {
    const x = ox + c.x * s, y = oy + Y(c.y) * s;
    ctx.strokeStyle = c.u ? unionColor(c.u, d.my_union) : "#cfd6e4";
    ctx.lineWidth = 2;
    ctx.strokeRect(x - 4, y - 4, 8, 8);
    if (s > 1.1) {
      ctx.fillStyle = "#e8ecf4";
      ctx.font = "11px sans-serif";
      ctx.fillText(c.n, x + 7, y + 4);
    }
  }
  for (const t of d.troops) {
    const x = ox + t.x * s, y = oy + Y(t.y) * s;
    ctx.fillStyle = "#e5484d";
    ctx.beginPath();
    ctx.arc(x, y, 3.5, 0, Math.PI * 2);
    ctx.fill();
    if (s > 1.1) {
      ctx.fillStyle = "#ffb3b5";
      ctx.font = "10px sans-serif";
      ctx.fillText(t.n, x + 6, y + 3);
    }
  }
}

async function loadWarMap() {
  warMap.data = await api("/api/v1/map");
  const d = warMap.data;
  const count = {};
  for (const t of d.tiles) if (t.u) count[t.u] = (count[t.u] || 0) + 1;
  const top = Object.entries(count).sort((a, b) => b[1] - a[1]).slice(0, 8);
  document.getElementById("map-legend").innerHTML =
    `<span class="lg"><i style="background:#f5c542"></i>${esc(d.my_union) || "我盟"}</span>` +
    top.filter(([n]) => n !== d.my_union).map(([n, v]) =>
      `<span class="lg"><i style="background:${unionColor(n, d.my_union)}"></i>${esc(n)} ${v}</span>`).join("") +
    `<span class="lg"><i style="background:#cfd6e4"></i>城池 □</span>
     <span class="lg"><i style="background:#e5484d;border-radius:50%"></i>部队 ●</span>`;
  drawWarMap();

  const cv = document.getElementById("war-map");
  cv.onwheel = (e) => {
    e.preventDefault();
    const rect = cv.getBoundingClientRect();
    const mx = (e.clientX - rect.left) * (cv.width / rect.width);
    const my = (e.clientY - rect.top) * (cv.height / rect.height);
    const k = e.deltaY < 0 ? 1.2 : 1 / 1.2;
    const ns = Math.min(8, Math.max(0.15, warMap.scale * k));
    warMap.ox = mx - (mx - warMap.ox) * (ns / warMap.scale);
    warMap.oy = my - (my - warMap.oy) * (ns / warMap.scale);
    warMap.scale = ns;
    drawWarMap();
  };
  let drag = null;
  cv.onmousedown = (e) => {
    drag = { x: e.clientX, y: e.clientY, ox: warMap.ox, oy: warMap.oy };
  };
  window.addEventListener("mousemove", (e) => {
    if (drag) {
      const rect = cv.getBoundingClientRect();
      const k = cv.width / rect.width;
      warMap.ox = drag.ox + (e.clientX - drag.x) * k;
      warMap.oy = drag.oy + (e.clientY - drag.y) * k;
      drawWarMap();
    }
  });
  window.addEventListener("mouseup", () => (drag = null));
  cv.onmousemove = (e) => {
    if (drag) return;
    const rect = cv.getBoundingClientRect();
    const mx = (e.clientX - rect.left) * (cv.width / rect.width);
    const my = (e.clientY - rect.top) * (cv.height / rect.height);
    const wx = Math.round((mx - warMap.ox) / warMap.scale);
    const wy = Math.round(1500 - (my - warMap.oy) / warMap.scale);
    const info = document.getElementById("map-info");
    let hit = null;
    for (const c of d.cities) {
      if (Math.abs(c.x - wx) <= 4 && Math.abs(c.y - wy) <= 4) {
        hit = `□ 城池 ${c.n} (${c.x},${c.y})${c.u ? " · " + c.u : " · 无主"}${c.r ? " · " + c.r : ""}`;
        break;
      }
    }
    if (!hit) for (const t of d.troops) {
      if (Math.abs(t.x - wx) <= 4 && Math.abs(t.y - wy) <= 4) {
        hit = `● 部队 ${t.n} @(${t.x},${t.y}) 兵力 ${t.hp}/${t.mhp}`;
        break;
      }
    }
    if (!hit) {
      const tile = d.tiles.find((t) => t.x === wx && t.y === wy);
      if (tile) hit = `地块 (${wx},${wy}) → ${tile.u || "无主"}`;
    }
    info.textContent = hit || `坐标 (${wx},${wy})`;
  };
}

/* ---------------- 战场情报 ---------------- */
async function loadEnemyIntel() {
  const q = document.getElementById("enemy-q").value.trim();
  const d = await api(`/api/v1/enemy_intel?q=${encodeURIComponent(q)}`);
  const rows = [];
  (d.players || []).forEach((p) => {
    (p.lineups || []).slice(0, 2).forEach((lp) => {
      const heroes = lp.heroes.map((h) =>
        `<b>${h.name}</b><span class="hint">★${h.red}·Lv.${h.lv}${h.troop ? "·" + h.troop : ""}</span>`).join(" / ");
      const skills = lp.heroes.map((h) => (h.skills || []).join("·")).filter(Boolean).join(" | ");
      rows.push(`<tr>
        <td><b>${p.name}</b></td>
        <td><span class="tag">${p.union || "-"}</span></td>
        <td>${heroes}${skills ? `<div class="hint">战法: ${skills}</div>` : ""}</td>
        <td><b>×${lp.count}</b><div class="hint">${lp.last_time ? new Date(lp.last_time * 1000).toLocaleDateString() : ""}</div></td>
      </tr>`);
    });
  });
  document.querySelector("#enemy-table tbody").innerHTML =
    rows.join("") || `<tr><td colspan="4" class="empty">暂无敌方阵容数据——发生战斗后自动汇总</td></tr>`;
  document.getElementById("enemy-count").textContent =
    `敌方玩家 ${d.total || 0} 人（战报交手记录自动聚合）`;
}
document.getElementById("enemy-q")
  .addEventListener("keydown", (e) => e.key === "Enter" && loadEnemyIntel());

async function loadRecon() {
  const d = await api("/api/v1/recon");
  const byUnion = {};
  (d.forts || []).forEach((f) => {
    const k = f.union_name || "(无盟)";
    (byUnion[k] = byUnion[k] || []).push(f);
  });
  const rows = [];
  Object.keys(byUnion).sort((a, b) => byUnion[b].length - byUnion[a].length).forEach((u) => {
    const owners = {};
    byUnion[u].forEach((f) => { owners[f.owner] = (owners[f.owner] || 0) + 1; });
    const top = Object.entries(owners).sort((a, b) => b[1] - a[1]).slice(0, 4)
      .map(([n, c]) => `${n}×${c}`).join("、");
    rows.push(`<tr><td><b>${u}</b></td><td class="hint">${top}</td><td><b>${byUnion[u].length}</b></td></tr>`);
  });
  document.querySelector("#forts-table tbody").innerHTML =
    rows.join("") || `<tr><td colspan="3" class="empty">暂无数据——浏览大地图即自动采集</td></tr>`;
  document.querySelector("#scouts-table tbody").innerHTML =
    (d.scouts || []).map((s) => `<tr>
      <td><b>(${s.x ?? "-"},${s.y ?? "-"})</b></td><td>${s.name || "建筑"}</td>
      <td>${s.owner || "-"}<div class="hint">${s.detail || ""}</div></td><td><b>${s.hp ? s.hp + (s.max_hp ? "/" + s.max_hp : "") : "-"}</b></td></tr>`).join("") ||
    `<tr><td colspan="4" class="empty">暂无数据——点击敌方部队/建筑即自动采集</td></tr>`;
  document.getElementById("recon-count").textContent =
    `要塞 ${d.forts_total} 座｜侦察记录 ${(d.scouts || []).length} 条`;
}
loadRecon().catch(console.error);
loadEnemyIntel().catch(console.error);
loadAnalytics().catch(console.error);
loadWarMap().catch(console.error);

loadOverview().catch(console.error);
loadBoard().catch(console.error);
loadReports(false).catch(console.error);
loadAttendance().catch(console.error);
loadMembers().catch(console.error);
loadRules().catch(console.error);
setInterval(loadOverview, 30000);
