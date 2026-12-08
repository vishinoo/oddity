// Oddity dashboard. Plain JavaScript, no build step: every view calls the API in oddity/api.py.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p, d = 1) => (p == null ? "–" : (p * 100).toFixed(d) + "%");
const signed = (p, d = 1) => (p == null ? "–" : (p >= 0 ? "+" : "−") + Math.abs(p * 100).toFixed(d) + "%");
const line = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(1).replace(/\.0$/, "");
const pts = (x) => (x > 0 ? "+" : "−") + Math.abs(x).toFixed(1);
const money = (x) => (x == null ? "–" : (x < 0 ? "−$" : "$") + Math.abs(x).toFixed(2));
const ICON = {
  chev: `<svg class="icon chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`,
  right: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>`,
};

// Standard normal CDF (Abramowitz-Stegun 7.1.26), used to price posted spreads and totals.
function phi(z) {
  const t = 1 / (1 + 0.3275911 * Math.abs(z) / Math.SQRT2);
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z / 2);
  return z >= 0 ? (1 + y) / 2 : (1 - y) / 2;
}

const localDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
function dayLabel(iso) {
  const d = new Date(iso), diff = Math.round((localDay(d) - localDay(new Date())) / 864e5);
  const date = d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  return diff === 0 ? ["Tonight", date] : diff === 1 ? ["Tomorrow", date] : [date, ""];
}
const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 6e4);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(iso).toLocaleDateString();
}

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `${res.status} ${res.statusText}`);
  return res.json();
}

let toastTimer;
function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `toast ${kind}`;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 4000);
}

async function busy(btn, label, fn) {
  const span = $("span", btn), old = span.textContent;
  btn.disabled = true; btn.classList.add("busy"); span.textContent = label;
  try { return await fn(); }
  catch (e) { toast(e.message, "error"); }
  finally { btn.disabled = false; btn.classList.remove("busy"); span.textContent = old; }
}

// ---------------------------------------------------------------- state + navigation
const state = { sport: localStorage.getItem("oddity.sport") || "nba", sports: [], view: "board",
                items: [], filter: "all", sort: "time" };
const sportInfo = () => state.sports.find((s) => s.key === state.sport) || { key: state.sport, name: state.sport.toUpperCase(), unit: "points" };
const isNBA = () => sportInfo().unit === "points";

function show(view) {
  state.view = view;
  $$(".tab").forEach((t) => (t.dataset.view === view ? t.setAttribute("aria-current", "page") : t.removeAttribute("aria-current")));
  $$(".view").forEach((v) => (v.hidden = v.id !== `view-${view}`));
  ({ board: loadBoard, research: loadResearch, models: loadModels, journal: loadJournal })[view]?.();
}
$$(".tab").forEach((t) => t.addEventListener("click", () => { history.replaceState(null, "", `#${t.dataset.view}`); show(t.dataset.view); }));
$(".wordmark").addEventListener("click", (e) => { e.preventDefault(); history.replaceState(null, "", "#board"); show("board"); });

function segmented(group, onPick) {
  $$("button", group).forEach((b) => b.addEventListener("click", () => {
    $$("button", group).forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    onPick(b);
  }));
}

function renderLeagues() {
  $("#league").innerHTML = state.sports.map((s) =>
    `<button role="radio" aria-checked="${s.key === state.sport}" data-sport="${s.key}">${esc(s.name)}</button>`).join("");
  segmented($("#league"), (b) => {
    state.sport = b.dataset.sport;
    localStorage.setItem("oddity.sport", state.sport);
    $("#research-q").placeholder = isNBA() ? "Lakers vs Celtics" : "Oilers vs Maple Leafs";
    show(state.view);
  });
}

async function loadStatus() {
  try {
    const s = await api("/api/status");
    if (!state.sports.length) {
      state.sports = s.sports;
      if (!s.sports.some((x) => x.key === state.sport)) state.sport = s.default_sport;
      renderLeagues();
    }
    const fresh = s.last_refresh && Date.now() - new Date(s.last_refresh) < 30 * 6e4;
    $("#status").innerHTML = `<span class="dot ${fresh ? "live" : ""}"></span>${s.last_refresh ? `Odds ${ago(s.last_refresh)}` : "No odds yet"}`;
    $("#status").title = `${s.counts.games.toLocaleString()} games, ${s.counts.odds_snapshots.toLocaleString()} price snapshots, ${s.counts.player_games.toLocaleString()} player box scores`;
  } catch { $("#status").innerHTML = `<span class="dot"></span>Server unreachable`; }
}

// ---------------------------------------------------------------- the price strip
function strip(item) {
  const p = item.p_home, fair = item.market.fair_home, g = item.game;
  const lo = fair == null ? p : Math.min(p, fair), hi = fair == null ? p : Math.max(p, fair);
  return `
    <div class="strip" role="img" aria-label="Oddity gives ${esc(g.home)} ${pct(p)}${fair == null ? "" : `, the market ${pct(fair)}`}">
      <div class="mid"></div>
      ${fair == null ? "" : `<div class="gap" style="left:${lo * 100}%;width:${(hi - lo) * 100}%"></div>
      <div class="mark market" style="left:${fair * 100}%"></div>`}
      <div class="mark model" style="left:${p * 100}%"></div>
    </div>
    <div class="strip-labels" aria-hidden="true">
      <span>${esc(g.away)} <span class="m">${pct(1 - p, 0)}</span>${fair == null ? "" : ` <span class="k">${pct(1 - fair, 0)}</span>`}</span>
      <span>${fair == null ? "" : `<span class="k">${pct(fair, 0)}</span> `}<span class="m">${pct(p, 0)}</span> ${esc(g.home)}</span>
    </div>`;
}

const bestEdge = (it) => (it.market.sides ? Math.max(it.market.sides.home.edge, it.market.sides.away.edge) : -1);
const isClean = (it) => it.market.pick && !it.market.warning;

function verdict(item) {
  const m = item.market, team = (k) => item.game[k];
  if (m.fair_home == null) return `<b>No odds yet</b>Prices usually post on game day`;
  const best = m.sides.home.ev > m.sides.away.ev ? "home" : "away";
  let html = m.pick
    ? `<b class="pick">${esc(team(m.pick))} at ${m.sides[m.pick].dec.toFixed(2)}</b>EV <span class="num">${signed(m.sides[m.pick].ev)}</span> · stake <span class="num">${money(m.stake)}</span>`
    : `<b>Pass</b>Best EV <span class="num">${signed(m.sides[best].ev)}</span> on ${esc(team(best))}`;
  if (m.warning) html += `<br><span class="flag">Large gap, research first</span>`;
  return html;
}

function lineupLine(item) {
  const out = [];
  for (const side of ["away", "home"]) {
    for (const n of item.lineup_notes?.[side] || []) {
      out.push(`<span class="${n.impact > 0 ? "back" : ""}">${esc(item.game[side])} ${n.impact < 0 ? "without" : "with"} <b>${esc(n.name)}</b> <span class="num">${pts(n.impact)}</span></span>`);
    }
  }
  return out.length ? `<span class="lineup">${out.slice(0, 4).join("")}</span>` : "";
}

// Plain-language reasons behind a pick, from the same features the models used.
function reasons(it, side) {
  const f = it.features, g = it.game, opp = side === "home" ? "away" : "home", out = [];
  const elo = (f[`elo_${side}`] - f[`elo_${opp}`]) + (side === "home" ? f.home_adv : -f.home_adv);
  out.push(elo >= 0 ? `Elo rates ${esc(g[side])} ${Math.round(elo)} points stronger, home court included`
    : `${esc(g[side])} is the underdog by ${Math.round(-elo)} Elo points, but the price pays more than that risk`);
  if (f[`b2b_${opp}`] && !f[`b2b_${side}`]) out.push(`${esc(g[opp])} is on the second night of a back-to-back`);
  else if (f[`dense_${opp}`] && !f[`dense_${side}`]) out.push(`${esc(g[opp])} is playing a third game in four nights`);
  const lineup = (f[`avail_${side}`] || 0) - (f[`avail_${opp}`] || 0);
  const missing = (it.lineup_notes?.[opp] || []).filter((n) => n.impact < 0).map((n) => esc(n.name));
  if (lineup > 3) out.push(`Lineups favour ${esc(g[side])} by ${lineup.toFixed(1)} Game Score points tonight${missing.length ? ` (${esc(g[opp])} without ${missing.slice(0, 2).join(" and ")})` : ""}`);
  const s = it.market.sides[side];
  out.push(`Oddity gives ${esc(g[side])} ${pct(s.p)}; the market's fair price is ${pct(s.fair)}`);
  return out;
}

// ---------------------------------------------------------------- board
async function loadBoard() {
  $("#board-title").textContent = `${sportInfo().name} board`;
  $("#spotlight").hidden = true;
  $("#board-figures").innerHTML = ["Games", "With prices", "Value picks", "Largest gap"]
    .map((l) => `<div><dt>${l}</dt><dd><span class="skeleton" style="width:48px;height:28px"></span></dd></div>`).join("");
  $("#board").innerHTML = `<ol class="board">${Array.from({ length: 4 }, () => `<li class="game"><div class="game-row loading">
      <span class="skeleton" style="width:48px"></span><span class="skeleton" style="width:70%"></span>
      <span class="skeleton" style="height:28px"></span><span class="skeleton" style="width:60%;margin-left:auto"></span><span></span></div></li>`).join("")}</ol>`;
  try {
    state.items = await api(`/api/slate?sport=${state.sport}&days=2`);
    boardFigures(state.items);
    spotlight(state.items);
    renderBoard();
  } catch (e) {
    $("#board-figures").innerHTML = "";
    $("#board").innerHTML = `<p class="warning">Couldn't load the board: ${esc(e.message)}. Check that the server is running, then refresh.</p>`;
  }
}

function boardFigures(items) {
  const priced = items.filter((i) => i.market.fair_home != null);
  const picks = priced.filter((i) => i.market.pick), clean = picks.filter((i) => !i.market.warning);
  const big = priced.length ? Math.max(...priced.map(bestEdge)) : null;
  const stake = clean.reduce((a, i) => a + (i.market.stake || 0), 0);
  const fig = (label, value, note, cls = "") => `<div><dt>${label}</dt><dd class="${cls}">${value}</dd><small>${note}</small></div>`;
  $("#board-figures").innerHTML = [
    fig("Games", items.length, "in the next two days"),
    fig("With prices", priced.length, priced.length < items.length ? `${items.length - priced.length} waiting on the books` : "every game is priced"),
    fig("Value picks", clean.length, picks.length ? `${picks.length - clean.length} more flagged for research${clean.length ? `, ${money(stake)} staked` : ""}` : "nothing clears the bar", clean.length ? "accent" : ""),
    fig("Largest gap", big == null ? "–" : signed(big), "Oddity vs the market"),
  ].join("");
}

function spotlight(items) {
  const box = $("#spotlight");
  const clean = items.filter(isClean).sort((a, b) => b.market.sides[b.market.pick].ev - a.market.sides[a.market.pick].ev);
  const flagged = items.filter((i) => i.market.pick && i.market.warning).length;
  const priced = items.filter((i) => i.market.fair_home != null).length;
  box.hidden = !items.length;
  if (!clean.length) {
    box.className = "spotlight calm";
    box.innerHTML = !priced
      ? `<h2>Waiting on prices</h2><p>The books usually post lines on game day. Oddity snapshots them every 15 minutes while the server runs.</p>`
      : flagged
        ? `<h2>No clean edge right now</h2><p>${flagged} ${flagged === 1 ? "game shows" : "games show"} a gap large enough to suggest the market knows something Oddity doesn't, usually a late lineup change. Research ${flagged === 1 ? "it" : "them"} before trusting the number. Passing is a position.</p>`
        : `<h2>No value on the board</h2><p>Oddity agrees with the market within the vig on every priced game. Passing is a position.</p>`;
    return;
  }
  const it = clean[0], m = it.market, side = m.pick, s = m.sides[side], g = it.game, name = side === "home" ? it.home_name : it.away_name;
  box.className = "spotlight";
  box.innerHTML = `
    <div>
      <p class="kicker">Best value on the board${clean.length > 1 ? `, 1 of ${clean.length}` : ""}</p>
      <h2>${esc(name)}</h2>
      <p class="sub">${esc(it.away_name)} at ${esc(it.home_name)} · ${dayLabel(g.start_time)[0]}, ${clock(g.start_time)}</p>
      ${strip(it)}
      <ul class="why">${reasons(it, side).map((r) => `<li>${r}</li>`).join("")}</ul>
    </div>
    <aside class="ticket" aria-label="Paper ticket">
      <dl>
        <dt>Best price</dt><dd>${s.dec.toFixed(2)}</dd>
        <dt>Book</dt><dd>${esc(s.book)}</dd>
        <dt>Edge</dt><dd>${signed(s.edge)}</dd>
        <dt>Expected value</dt><dd class="big">${signed(s.ev)}</dd>
        <dt>Paper stake</dt><dd>${money(m.stake)}</dd>
      </dl>
      <div class="actions">
        <button class="btn" data-open="${g.game_id}">Open game</button>
        <button class="btn btn-primary" data-research="${g.game_id}">Research</button>
      </div>
    </aside>`;
  $("[data-open]", box).addEventListener("click", () => openGame(g.game_id));
  $("[data-research]", box).addEventListener("click", () => startResearch({ game_id: g.game_id, sport: state.sport }));
}

function gameRow(it) {
  return `<li class="game" data-id="${it.game.game_id}">
    <button class="game-row" aria-expanded="false" aria-controls="detail-${it.game.game_id}">
      <span class="time"><b>${clock(it.game.start_time)}</b>${state.sort === "edge" ? new Date(it.game.start_time).toLocaleDateString([], { month: "short", day: "numeric" }) : ""}</span>
      <span class="teams">
        <span class="team"><span class="abbr">${esc(it.game.away)}</span>${esc(it.away_name)}</span>
        <span class="team home"><span class="abbr">${esc(it.game.home)}</span>${esc(it.home_name)}</span>
      </span>
      <span>${strip(it)}</span>
      <span class="verdict">${verdict(it)}</span>
      ${ICON.chev}
      ${lineupLine(it)}
    </button>
    <div class="detail" id="detail-${it.game.game_id}" hidden></div>
  </li>`;
}

function renderBoard() {
  let items = state.items;
  const box = $("#board");
  if (!items.length) {
    box.innerHTML = `<div class="panel"><p class="empty">No ${esc(sportInfo().name)} games in the next two days.</p></div>`;
    return;
  }
  if (state.filter === "picks") items = items.filter((i) => i.market.pick);
  if (!items.length) {
    box.innerHTML = `<div class="panel"><p class="empty">No picks right now. Every priced game is within the vig, so Oddity passes.</p></div>`;
    return;
  }
  if (state.sort === "edge") {
    items = [...items].sort((a, b) => bestEdge(b) - bestEdge(a));
    box.innerHTML = `<ol class="board">${items.map(gameRow).join("")}</ol>`;
  } else {
    const groups = new Map();
    for (const it of items) {
      const [label, date] = dayLabel(it.game.start_time);
      if (!groups.has(label)) groups.set(label, { date, rows: [] });
      groups.get(label).rows.push(it);
    }
    box.innerHTML = [...groups].map(([label, { date, rows }]) =>
      `<h2 class="day">${label}<small>${date}${date ? " · " : ""}${rows.length} ${rows.length === 1 ? "game" : "games"}</small></h2>
       <ol class="board">${rows.map(gameRow).join("")}</ol>`).join("");
  }
  $$(".game-row", box).forEach((b) => b.addEventListener("click", () => toggleGame(b.closest(".game"))));
}

segmented($('[aria-label="Show"]'), (b) => { state.filter = b.dataset.filter; renderBoard(); });
segmented($('[aria-label="Sort by"]'), (b) => { state.sort = b.dataset.sort; renderBoard(); });

function openGame(id) {
  const li = $(`.game[data-id="${id}"]`);
  if (!li) return;
  if ($(".game-row", li).getAttribute("aria-expanded") !== "true") toggleGame(li);
  li.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

async function toggleGame(li) {
  const btn = $(".game-row", li), detail = $(".detail", li);
  const open = btn.getAttribute("aria-expanded") === "true";
  btn.setAttribute("aria-expanded", String(!open));
  detail.hidden = open;
  if (open || detail.dataset.loaded) return;
  detail.innerHTML = `<div class="col"><div class="card"><span class="skeleton" style="width:40%;margin:8px 0 16px"></span><span class="skeleton"></span></div></div>`;
  try {
    const d = await api(`/api/game/${li.dataset.id}`);
    detail.dataset.loaded = "1";
    detail.innerHTML = gameDetail(d);
    $(".research-this", detail)?.addEventListener("click", () => startResearch({ game_id: Number(li.dataset.id), sport: state.sport }));
  } catch (e) { detail.innerHTML = `<p class="warning">${esc(e.message)}</p>`; }
}

function gameDetail(d) {
  const it = d.prediction, m = it.market, sm = it.score_markets, g = it.game;
  const scoreLabel = sm.kind === "normal" ? "Points margin" : "Poisson goals";
  const evRows = m.sides ? ["away", "home"].map((k) => {
    const s = m.sides[k];
    return `<tr><td>${esc(g[k])}</td><td>${pct(s.p)}</td><td>${pct(s.fair)}</td><td class="${s.edge > 0 ? "pos" : "neg"}">${signed(s.edge)}</td>
      <td>${s.dec.toFixed(2)} <small>${esc(s.book)}</small></td><td class="${s.ev > 0 ? "pos" : "neg"}">${signed(s.ev)}</td></tr>`;
  }).join("") : "";
  const books = m.books?.length
    ? `<table class="data"><tr><th>Book</th><th>${esc(g.away)}</th><th>${esc(g.home)}</th><th>Margin</th><th>Fair ${esc(g.home)}</th></tr>
      ${m.books.map((b) => {
        const ih = 1 / b.home_dec, ia = 1 / b.away_dec;
        return `<tr><td>${esc(b.book)}</td><td>${b.away_dec.toFixed(2)}</td><td>${b.home_dec.toFixed(2)}</td><td>${pct(ih + ia - 1)}</td><td>${pct(ih / (ih + ia))}</td></tr>`;
      }).join("")}</table>
      ${m.ignored_books?.length ? `<p class="note">Ignored as likely bad data (far from the other books): ${m.ignored_books.map(esc).join(", ")}</p>` : ""}
      ${d.odds_history.length > 1 ? `<p class="note">${d.odds_history.length} price snapshots since ${new Date(d.odds_history[0].captured_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}. They give line movement and closing line value.</p>` : ""}`
    : `<p class="note">No sportsbook prices yet. They usually appear on game day.</p>`;
  const lineup = ["away", "home"].flatMap((side) => (it.lineup_notes?.[side] || []).map((n) =>
    `<tr><td>${esc(n.name)} <small>${esc(g[side])}</small></td><td>${pct(n.usual_availability, 0)}</td><td>${pct(n.plays, 0)}</td><td class="${n.impact < 0 ? "neg" : "pos"}">${pts(n.impact)}</td></tr>`)).join("");

  return `
    ${m.warning ? `<p class="warning">${esc(m.warning)}</p>` : ""}
    <div class="col">
      <div class="card">
        <h3>Win probability for ${esc(g.home)}</h3>
        <table class="data"><tr><th>Model</th><th>Probability</th></tr>
          <tr><td>Elo ratings</td><td>${pct(it.elo)}</td></tr>
          <tr><td>${scoreLabel}</td><td>${pct(it.score)}</td></tr>
          <tr><td>Logistic regression</td><td>${pct(it.logistic)}</td></tr>
          <tr class="best"><td>Ensemble</td><td>${pct(it.p_home)}</td></tr></table>
      </div>
      ${m.sides ? `<div class="card"><h3>Oddity vs the market</h3><table class="data"><tr><th>Side</th><th>Oddity</th><th>Market</th><th>Edge</th><th>Best price</th><th>EV</th></tr>${evRows}</table></div>` : ""}
      ${lineup ? `<div class="card"><h3>Lineup changes</h3><table class="data"><tr><th>Player</th><th>Usually plays</th><th>Tonight</th><th>Impact</th></tr>${lineup}</table>
        <p class="note">Impact is in Game Score points per game, from the injury report. It is already in Oddity's number.</p></div>` : ""}
      <div class="card"><h3>Prices by book</h3>${books}</div>
    </div>
    <div class="col">
      ${sm.kind === "normal" ? marginPanel(sm, m, g) : poissonPanel(sm, g)}
      <div class="actions"><button class="btn btn-primary research-this">Research this game</button></div>
    </div>`;
}

// NBA: the final margin is roughly normal around the expected margin.
function marginPanel(sm, m, g) {
  const mu = sm.margin, sd = sm.margin_sd, spread = m.lines?.spread, total = m.lines?.total;
  const rows = Object.entries(sm.spreads).map(([s, p]) => {
    const v = Number(s);
    return `<tr><td>${esc(g.home)} ${line(v)} <small>${v < 0 ? `wins by ${Math.ceil(-v)}+` : `loses by ${Math.floor(v)} or less`}</small></td><td>${pct(p)}</td></tr>`;
  }).join("");
  const totals = Object.entries(sm.over).map(([t, p]) => `<tr><td>Over ${t}</td><td>${pct(p)}</td></tr>`).join("");
  const posted = [];
  if (spread != null) posted.push(`<tr class="best"><td>${esc(g.home)} ${line(spread)} <small>posted spread</small></td><td>${pct(phi((mu + spread) / sd))}</td></tr>`);
  if (total != null && sm.total != null) posted.push(`<tr class="best"><td>Over ${total} <small>posted total</small></td><td>${pct(1 - phi((total - sm.total) / sm.total_sd))}</td></tr>`);
  return `
    <div class="card">
      <h3>Expected score: ${esc(g.home)} ${sm.exp_home.toFixed(1)}, ${esc(g.away)} ${sm.exp_away.toFixed(1)}</h3>
      <div class="curve">${marginCurve(mu, sd, spread, g)}</div>
      <p class="note">Likely final margins. Oddity's fair line is ${esc(g.home)} ${line(sm.fair_spread)}${spread != null ? `, the books have ${line(spread)}` : ""}.
        The shaded side covers the ${spread != null ? "posted" : "fair"} spread.</p>
    </div>
    <div class="card">
      <h3>Spreads and totals</h3>
      <table class="data"><tr><th>Market</th><th>Oddity</th></tr>${posted.join("") || `<tr><td colspan="2" class="empty">No posted lines yet</td></tr>`}</table>
      <details class="more"><summary>${ICON.right}All alternate lines</summary>
        <table class="data"><tr><th>Market</th><th>Oddity</th></tr>${rows}${totals}</table></details>
    </div>`;
}

function marginCurve(mu, sd, spread, g) {
  const W = 520, H = 180, L = 12, R = 12, T = 16, B = 32, span = 30;
  const x = (v) => L + ((v + span) / (2 * span)) * (W - L - R);
  const pdf = (v) => Math.exp(-0.5 * ((v - mu) / sd) ** 2);
  const y = (v) => H - B - pdf(v) * (H - T - B);
  const pts_ = [];
  for (let v = -span; v <= span; v += 0.5) pts_.push([x(v), y(v)]);
  const cut = spread != null ? -spread : Math.round(mu * 2) / 2;  // home must win by more than this
  const cover = pts_.filter(([px]) => px >= x(cut));
  const area = `M${x(cut)},${H - B} ` + cover.map(([a, b]) => `L${a},${b}`).join(" ") + ` L${x(span)},${H - B} Z`;
  const mono = `font-size="11" font-family="IBM Plex Mono, monospace" fill="#737373"`;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Distribution of the final margin, centred on ${esc(g.home)} ${line(-mu)}">
    <path d="${area}" fill="rgba(194,65,12,0.12)"/>
    <path d="M${pts_.map(([a, b]) => `${a},${b}`).join(" L")}" fill="none" stroke="#171717" stroke-width="1.5"/>
    <line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="rgba(23,23,23,0.16)"/>
    <line x1="${x(0)}" x2="${x(0)}" y1="${T}" y2="${H - B}" stroke="rgba(23,23,23,0.16)" stroke-dasharray="3 3"/>
    <line x1="${x(mu)}" x2="${x(mu)}" y1="${y(mu)}" y2="${H - B}" stroke="#c2410c" stroke-width="2"/>
    ${spread != null ? `<line x1="${x(cut)}" x2="${x(cut)}" y1="${T}" y2="${H - B}" stroke="#171717" stroke-width="1.5"/>` : ""}
    ${[-20, -10, 0, 10, 20].map((t) => `<text x="${x(t)}" y="${H - B + 16}" ${mono} text-anchor="middle">${t === 0 ? "tie" : t > 0 ? `${esc(g.home)} +${t}` : `${esc(g.away)} +${-t}`}</text>`).join("")}
  </svg>`;
}

// NHL: Poisson grid of regulation scores.
function poissonPanel(sm, g) {
  const grid = sm.grid, max = Math.max(...grid.flat());
  let cells = `<span class="ax">${esc(g.home)}</span>` + grid[0].map((_, j) => `<span class="ax">${j}</span>`).join("");
  grid.forEach((row, i) => {
    cells += `<span class="ax">${i}</span>` + row.map((p, j) => {
      const a = p / max, rgb = i > j ? "194,65,12" : i < j ? "23,23,23" : "160,160,160";
      return `<span style="background:rgba(${rgb},${(0.05 + a * (i === j ? 0.35 : 0.6)).toFixed(2)});color:${a > 0.6 && i !== j ? "#fff" : "inherit"}" title="${esc(g.home)} ${i}, ${esc(g.away)} ${j}: ${pct(p)}">${(p * 100).toFixed(0)}</span>`;
    }).join("");
  });
  return `
    <div class="card">
      <h3>Expected goals: ${esc(g.home)} ${sm.exp_home.toFixed(2)}, ${esc(g.away)} ${sm.exp_away.toFixed(2)}</h3>
      <div class="grid-wrap" style="grid-template-columns:repeat(${grid.length + 1},auto)">${cells}</div>
      <p class="note">Chance (%) of each regulation score. Rows are ${esc(g.home)} goals, columns ${esc(g.away)} goals.
        Orange cells are ${esc(g.home)} wins, dark cells ${esc(g.away)} wins, grey go to overtime.</p>
    </div>
    <div class="card">
      <h3>Derived markets</h3>
      <table class="data"><tr><th>Market</th><th>Oddity</th></tr>
        <tr><td>${esc(g.home)} wins in regulation</td><td>${pct(sm.reg_home)}</td></tr>
        <tr><td>Tied after 60 minutes</td><td>${pct(sm.reg_tie)}</td></tr>
        <tr><td>${esc(g.home)} −1.5</td><td>${pct(sm.spreads["-1.5"])}</td></tr>
        <tr><td>${esc(g.home)} +1.5</td><td>${pct(sm.spreads["+1.5"])}</td></tr>
        ${Object.entries(sm.over).map(([t, p]) => `<tr><td>Over ${t} goals</td><td>${pct(p)}</td></tr>`).join("")}</table>
    </div>`;
}

$("#refresh-btn").addEventListener("click", (e) => busy(e.currentTarget, "Refreshing", async () => {
  const r = await api("/api/refresh", { method: "POST" });
  await Promise.all([loadBoard(), loadStatus()]);
  toast(`Odds refreshed. ${r.predictions ?? 0} predictions journaled, ${r.settled ?? 0} games settled.`);
}));

// ---------------------------------------------------------------- research
function md(text) {
  const inline = (s) => esc(s)
    .replace(/\[\[(\d+)\]\]\((https?:[^)\s]+)\)/g, (_, n, u) => `<a href="${u}" target="_blank" rel="noopener">[${n}]</a>`)
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, (_, t, u) => `<a href="${u}" target="_blank" rel="noopener">${t}</a>`)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  const out = []; let list = false;
  for (const ln of text.split("\n")) {
    const h = ln.match(/^(#{1,3})\s+(.*)/), li = ln.match(/^\s*[-*]\s+(.*)/);
    if (!li && list) { out.push("</ul>"); list = false; }
    if (h) out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`);
    else if (li) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${inline(li[1])}</li>`); }
    else if (ln.trim()) out.push(`<p>${inline(ln)}</p>`);
  }
  if (list) out.push("</ul>");
  return out.join("");
}

async function loadResearch() {
  loadRuns();
  if ($("#report").dataset.run) return;
  if (!state.items.length || state.items[0]?.sport !== state.sport) {
    state.items = await api(`/api/slate?sport=${state.sport}&days=2`).catch(() => []);
  }
  const picks = [...state.items].sort((a, b) => bestEdge(b) - bestEdge(a)).slice(0, 4);
  $("#report").innerHTML = `<div class="start">
      <h2>Start with tonight's biggest gaps</h2>
      <p>Where Oddity and the market disagree most is where research pays off.</p>
      ${picks.length ? `<div class="suggestions">${picks.map((it) =>
        `<button class="btn" data-game="${it.game.game_id}">${esc(it.game.away)} at ${esc(it.game.home)}${it.market.fair_home != null ? ` <span class="num">${signed(bestEdge(it), 0)}</span>` : ""}</button>`).join("")}</div>`
        : `<p class="empty">No upcoming games. Type any matchup above to price it as if it were played tonight.</p>`}
    </div>`;
  $$("[data-game]", $("#report")).forEach((b) => b.addEventListener("click", () => startResearch({ game_id: Number(b.dataset.game), sport: state.sport })));
}

const STEPS = ["Reading the injury report and expected lineups", "Searching news, stats and betting coverage",
  "Asking a contrarian to argue against the lean", "Writing a cited memo"];

function renderRun(run) {
  const report = $("#report");
  report.dataset.run = run.run_id;
  $$("#runs button").forEach((b) => b.setAttribute("aria-current", String(Number(b.dataset.id) === Number(run.run_id))));
  if (run.status === "running") {
    report.innerHTML = `<div class="start"><h2>Researching ${esc(run.query)}</h2><p>This usually takes one to three minutes. You can leave this page.</p>
      <ul class="steps">${STEPS.map((s) => `<li><span class="ring"></span>${s}</li>`).join("")}</ul></div>`;
    return;
  }
  const note = run.status === "unavailable"
    ? `<p class="warning">Web research is off because no Claude credentials were found. Run <code>ant auth login</code> (or set ANTHROPIC_API_KEY) and restart the server. This report uses Oddity's own data only.</p>`
    : run.status === "error" ? `<p class="warning">Research stopped early: ${esc(run.error)}</p>` : "";
  const sources = run.sources?.length ? `<h2>Observations</h2><table class="data sources"><tr><th>#</th><th>Agent</th><th>Claim</th><th>Source</th></tr>
    ${run.sources.map((s, i) => `<tr><td>${i + 1}</td><td>${esc(s.agent)}</td><td>${esc(s.claim)}</td>
      <td><span class="source-type">${esc(s.source_type)}, ${Math.round(s.confidence * 100)}%</span><br>
      ${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.source_name || "link")}</a>` : esc(s.source_name || "")}</td></tr>`).join("")}</table>
    <p class="note">Confidence comes from the type of source (official 95%, data 85%, reporter 75%, major media 70%, social 35%), not from the AI.</p>` : "";
  report.innerHTML = note + md(run.report_md || "") + sources;
}

async function pollRun(id) {
  try {
    const run = await api(`/api/research/${id}`);
    renderRun(run);
    if (run.status === "running") setTimeout(() => pollRun(id), 3000); else loadRuns();
  } catch (e) { toast(e.message, "error"); }
}

async function startResearch(body) {
  history.replaceState(null, "", "#research");
  $("#report").dataset.run = "pending";
  $("#report").innerHTML = `<div class="start"><h2>Starting research</h2><ul class="steps"><li><span class="ring"></span>Finding the game and the model's numbers</li></ul></div>`;
  show("research");
  try {
    const { run_id } = await api("/api/research", { method: "POST", body: JSON.stringify(body) });
    loadRuns(); pollRun(run_id);
  } catch (e) {
    $("#report").innerHTML = `<p class="warning">${esc(e.message)}</p>`;
    delete $("#report").dataset.run;
  }
}

$("#research-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("#research-q").value.trim();
  if (!q) { $("#research-q").focus(); return; }
  startResearch({ query: q, sport: state.sport });
});

async function loadRuns() {
  try {
    const runs = await api("/api/research");
    const label = { done: "done", unavailable: "data only", error: "stopped", running: "running" };
    $("#runs").innerHTML = runs.length ? runs.map((r) => `<li><button data-id="${r.run_id}" aria-current="${String(Number($("#report").dataset.run) === r.run_id)}">${esc(r.query)}
        <small>${esc((r.sport || "").toUpperCase())} · ${new Date(r.created_at).toLocaleDateString([], { month: "short", day: "numeric" })} · ${esc(label[r.status] || r.status)}</small></button></li>`).join("")
      : `<li class="empty">No research yet</li>`;
    $$("#runs button").forEach((b) => b.addEventListener("click", () => pollRun(b.dataset.id)));
  } catch (e) { $("#runs").innerHTML = `<li class="empty">${esc(e.message)}</li>`; }
}

// ---------------------------------------------------------------- models
const MODEL_NAMES = () => ({ baseline: "Baseline (home rate)", elo: "Elo ratings", score: isNBA() ? "Points margin" : "Poisson goals",
  logistic: "Logistic regression", ensemble: "Ensemble" });
const FEATURE_NAMES = { intercept: "Baseline (intercept)", elo_diff: "Elo gap, home court included", rating_diff: "Scoring-rate gap",
  rest_diff: "Rest gap", b2b_home: "Home on a back-to-back", b2b_away: "Away on a back-to-back", dense_home: "Home: 3 games in 4 nights",
  dense_away: "Away: 3 games in 4 nights", road_trip_away: "Away road-trip length", form_diff: "Recent form gap", neutral: "Neutral site",
  avail_diff: "Lineup availability gap" };

async function loadModels() {
  const s = state.sport;
  let bt, st, ratings;
  try {
    [bt, st, ratings] = await Promise.all([api(`/api/backtest?sport=${s}`), api("/api/status"), api(`/api/ratings?sport=${s}`).catch(() => [])]);
  } catch (e) { toast(e.message, "error"); return; }
  if (bt.error) {
    $("#bt-lede").textContent = `No backtest for ${sportInfo().name} yet. Choose Retrain models to run one.`;
    ["#bt-table", "#season-table", "#ratings", "#model-figures"].forEach((id) => ($(id).innerHTML = ""));
    $("#calib").innerHTML = $("#weights").innerHTML = "";
    return;
  }
  const names = MODEL_NAMES(), ens = bt.models.ensemble, base = bt.models.baseline;
  $("#bt-lede").textContent = `Walk-forward backtest: each game predicted using only games that finished before it. ` +
    `${bt.n_games.toLocaleString()} ${sportInfo().name} games from ${new Date(bt.evaluated_from).toLocaleDateString([], { month: "short", year: "numeric" })} to ${new Date(bt.evaluated_to).toLocaleDateString([], { month: "short", year: "numeric" })}.`;
  const fig = (label, value, note, cls = "") => `<div><dt>${label}</dt><dd class="${cls}">${value}</dd><small>${note}</small></div>`;
  const w = st.models?.[s];
  $("#model-figures").innerHTML = [
    fig("Winners picked", pct(ens.accuracy), `vs ${pct(base.accuracy)} always picking home`, "accent"),
    fig("Log loss", ens.log_loss.toFixed(4), `coin flip 0.6931, baseline ${base.log_loss.toFixed(4)}`),
    fig("Games tested", bt.n_games.toLocaleString(), "never seen during training"),
    fig("Model", w ? new Date(w.trained_through).toLocaleDateString([], { month: "short", day: "numeric" }) : "–", w ? `trained through, ${w.n_train.toLocaleString()} games` : "not trained yet"),
  ].join("");
  const bestLL = Math.min(...Object.values(bt.models).map((m) => m.log_loss));
  $("#bt-table").innerHTML = `<tr><th>Model</th><th>Log loss</th><th>Brier</th><th>Correct</th></tr>` +
    Object.entries(bt.models).map(([k, m]) => `<tr class="${m.log_loss === bestLL ? "best" : ""}"><td>${names[k] || k}</td>
      <td>${m.log_loss.toFixed(4)}</td><td>${m.brier.toFixed(4)}</td><td>${pct(m.accuracy)}</td></tr>`).join("");
  $("#season-table").innerHTML = `<tr><th>Season</th><th>Games</th><th>Log loss</th><th>Correct</th></tr>` +
    Object.entries(bt.by_season || {}).map(([season, r]) => `<tr><td>${season.slice(0, 4)}–${season.slice(6)}</td><td>${r.n.toLocaleString()}</td>
      <td>${r.ensemble.toFixed(4)}</td><td>${pct(r.accuracy)}</td></tr>`).join("");
  $("#calib").innerHTML = calibrationChart(ens.calibration);

  if (w) {
    const lw = Object.entries(w.logistic_explained || {}).filter(([k]) => k !== "intercept" && !(k === "avail_diff" && !isNBA()));
    lw.sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
    const maxW = Math.max(...lw.map(([, v]) => Math.abs(v)), 1e-9);
    $("#weights").innerHTML = `<table class="data"><tr><th>Factor</th><th>Weight</th></tr>
        ${lw.map(([k, v]) => `<tr><td>${esc(FEATURE_NAMES[k] || k)}</td><td><span class="bar ${v > 0 ? "pos" : ""}" style="width:${Math.max(2, Math.round(48 * Math.abs(v) / maxW))}px"></span>${v.toFixed(3)}</td></tr>`).join("")}</table>
      <table class="data" style="margin-top:16px"><tr><th>Ensemble trusts</th><th>Weight</th></tr>
        ${Object.entries(w.ensemble_explained || {}).filter(([k]) => k !== "intercept").map(([k, v]) => `<tr><td>${esc(names[k] || k)}</td><td>${typeof v === "number" ? v.toFixed(3) : esc(v)}</td></tr>`).join("")}</table>
      <p class="note">Positive weights push toward a home win. Weights act on log-odds, so they add up before becoming a probability.</p>`;
  } else $("#weights").innerHTML = `<p class="empty">No trained model yet</p>`;

  const unit = isNBA() ? "Points" : "Goals", dp = isNBA() ? 1 : 2;
  $("#ratings").innerHTML = `<tr><th>Team</th><th>Elo</th><th>${unit} for</th><th>${unit} against</th><th>Last 10</th></tr>` +
    ratings.map((r, i) => `<tr><td><span class="num" style="color:var(--muted);display:inline-block;width:28px">${i + 1}</span>${esc(r.name)}</td><td>${r.elo.toFixed(0)}</td>
      <td>${r.gf.toFixed(dp)}</td><td>${r.ga.toFixed(dp)}</td><td>${esc(r.form)}</td></tr>`).join("");
}

function calibrationChart(bins) {
  const W = 640, H = 320, L = 48, R = 16, T = 16, B = 40;
  const lo = Math.max(0, Math.floor(Math.min(...bins.map((b) => Math.min(b.predicted, b.actual))) * 10) / 10);
  const hi = Math.min(1, Math.ceil(Math.max(...bins.map((b) => Math.max(b.predicted, b.actual))) * 10) / 10);
  const x = (v) => L + ((v - lo) / (hi - lo)) * (W - L - R), y = (v) => H - B - ((v - lo) / (hi - lo)) * (H - T - B);
  const maxN = Math.max(...bins.map((b) => b.n));
  const ticks = []; for (let t = lo; t <= hi + 1e-9; t += 0.1) ticks.push(Math.round(t * 10) / 10);
  const mono = `font-family="IBM Plex Mono, monospace" font-size="11" fill="#737373"`;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Calibration: predicted versus actual home win rate">
    ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="rgba(23,23,23,0.06)"/>
      <text x="${x(t)}" y="${H - B + 18}" ${mono} text-anchor="middle">${Math.round(t * 100)}%</text>
      <text x="${L - 8}" y="${y(t) + 4}" ${mono} text-anchor="end">${Math.round(t * 100)}%</text>`).join("")}
    <line x1="${x(lo)}" y1="${y(lo)}" x2="${x(hi)}" y2="${y(hi)}" stroke="#737373" stroke-dasharray="4 4"/>
    ${bins.map((b) => `<circle cx="${x(b.predicted)}" cy="${y(Math.min(Math.max(b.actual, lo), hi))}" r="${3 + 7 * Math.sqrt(b.n / maxN)}" fill="#c2410c" fill-opacity="0.85" stroke="#fff" stroke-width="1.5">
      <title>Predicted ${pct(b.predicted)}, actual ${pct(b.actual)} (${b.n} games)</title></circle>`).join("")}
    <text x="${(W + L - R) / 2}" y="${H - 6}" font-size="12" text-anchor="middle" fill="#525252">Predicted home win</text>
  </svg>`;
}

$("#train-btn").addEventListener("click", (e) => busy(e.currentTarget, "Training", async () => {
  const r = await api(`/api/train?sport=${state.sport}`, { method: "POST" });
  await loadModels();
  toast(`Trained ${r.version}`);
}));

// ---------------------------------------------------------------- journal
async function loadJournal() {
  let j;
  try { j = await api(`/api/journal?sport=${state.sport}`); } catch (e) { toast(e.message, "error"); return; }
  const p = j.paper, mm = j.model_vs_market;
  const fig = (label, value, note, cls = "") => `<div><dt>${label}</dt><dd class="${cls}">${value}</dd><small>${note}</small></div>`;
  $("#perf").innerHTML = [
    fig("Predictions", j.predictions, `${j.settled} settled`),
    fig("Paper profit", p.bets ? money(p.pnl) : "–", p.bets ? `${p.bets} bets, ${signed(p.roi)} on stake` : "no bets settled yet", p.pnl > 0 ? "accent" : ""),
    fig("Closing line value", p.avg_clv == null ? "–" : signed(p.avg_clv), "average vs the closing price", p.avg_clv > 0 ? "accent" : ""),
    fig("Log loss", mm.n ? mm.model_log_loss : "–", mm.n ? `market ${mm.market_log_loss} on the same ${mm.n} games` : "needs settled games with prices"),
  ].join("");
  const result = (r) => {
    if (r.home_won == null) return `<span class="pill">pending</span>`;
    const score = `${r.away_score}–${r.home_score}${r.last_period && r.last_period !== "REG" ? " " + esc(r.last_period) : ""}`;
    if (!r.pick) return score;
    const won = (r.pick === "home") === Boolean(r.home_won);
    return `${score} <span class="pill ${won ? "win" : "loss"}">${won ? "won" : "lost"}</span>`;
  };
  $("#journal").innerHTML = `<tr><th>Game</th><th>Predicted</th><th>Oddity home</th><th>Market</th><th>Pick</th><th>Result</th><th>P/L</th><th>CLV</th></tr>` +
    (j.rows.length ? j.rows.map((r) => `<tr><td>${esc(r.away)} at ${esc(r.home)} <small>${new Date(r.start_time).toLocaleDateString([], { month: "short", day: "numeric" })}</small></td>
      <td>${new Date(r.made_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</td>
      <td>${pct(r.p_home)}</td><td>${pct(r.fair_home)}</td>
      <td>${r.pick ? `${esc(r.pick === "home" ? r.home : r.away)} at ${r.pick_dec.toFixed(2)}` : "–"}</td>
      <td>${result(r)}</td>
      <td class="${r.pnl > 0 ? "pos" : r.pnl < 0 ? "neg" : ""}">${r.pnl == null ? "–" : money(r.pnl)}</td>
      <td class="${r.clv > 0 ? "pos" : r.clv < 0 ? "neg" : ""}">${r.clv == null ? "–" : signed(r.clv)}</td></tr>`).join("")
      : `<tr><td colspan="8" class="empty-row">No predictions yet. Leave the server running and every game is journaled before tip-off.</td></tr>`);
}

// ---------------------------------------------------------------- start
(async () => {
  await loadStatus();
  setInterval(loadStatus, 60_000);
  $("#research-q").placeholder = isNBA() ? "Lakers vs Celtics" : "Oilers vs Maple Leafs";
  const h = location.hash.slice(1);
  show(["board", "research", "models", "journal"].includes(h) ? h : "board");
})();
