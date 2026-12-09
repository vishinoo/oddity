// Oddity dashboard. Plain JavaScript, no build step: every view calls the API in oddity/api.py.
// Routes live in the URL hash: #, #board, #models, #journal, #research,
// #game/<id>, #matchup/<sport>/<away>/<home>, #team/<sport>/<abbr>.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p, d = 1) => (p == null ? "–" : (p * 100).toFixed(d) + "%");
const signed = (p, d = 1) => (p == null ? "–" : (p >= 0 ? "+" : "−") + Math.abs(p * 100).toFixed(d) + "%");
const line = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(1).replace(/\.0$/, "");
const pts = (x) => (x > 0 ? "+" : "−") + Math.abs(x).toFixed(1);
const money = (x) => (x == null ? "–" : (x < 0 ? "−$" : "$") + Math.abs(x).toFixed(2));
const rec = (r) => `${r[0]}–${r[1]}`;
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
const ICON = {
  flag: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17h.01"/></svg>`,
  edit: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m14 6 4 4"/></svg>`,
  right: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>`,
  models: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 5-6"/></svg>`,
  market: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h10M4 17h6"/></svg>`,
  research: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>`,
  journal: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h11a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6z"/><path d="M9 8h6M9 12h6"/></svg>`,
  data: `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/></svg>`,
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
const shortDate = (iso) => new Date(iso).toLocaleDateString([], { month: "short", day: "numeric" });
function when(iso) {
  const [label] = dayLabel(iso);
  return `${label.length > 9 ? new Date(iso).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) : label}, ${clock(iso)}`;
}
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 6e4);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(iso).toLocaleDateString();
}

const STATIC = window.ODDITY_STATIC || null;  // set by `python -m oddity export-site` (GitHub Pages demo)

async function api(path, opts = {}) {
  if (STATIC) return staticApi(path, opts);
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `${res.status} ${res.statusText}`);
  return res.json();
}

// ---------------------------------------------------------------- static demo (GitHub Pages)
// The API's answers were saved as files at export time; search and your bets run in the browser.
const dataKey = (path) => path.replace(/^\/api\//, "").replace(/[?&=/]/g, "_") + ".json";  // matches oddity/site.py key()
const NEEDS_SERVER = "This is a static demo, so that needs the live server. Run Oddity yourself to do it (see the README).";
const staticIndex = {};
async function gameIndex(sport) {
  if (!staticIndex[sport]) staticIndex[sport] = await (await fetch(`data/index_${sport}.json`)).json().catch(() => []);
  return staticIndex[sport];
}
async function fileApi(path) {
  const res = await fetch(`data/${dataKey(path)}`);
  if (!res.ok) throw new Error("This game isn't in the demo snapshot. Run Oddity yourself to open any game.");
  return res.json();
}

async function staticApi(path, opts) {
  const method = (opts.method || "GET").toUpperCase(), url = new URL(path, location.href), p = url.searchParams;
  if (url.pathname.startsWith("/api/bets")) return localBets(url, method, opts.body ? JSON.parse(opts.body) : {});
  if (method !== "GET") throw new Error(NEEDS_SERVER);
  if (url.pathname === "/api/search") return staticSearch(p.get("q") || "", p.get("sport") || "nba");
  if (url.pathname === "/api/matchup") {
    let id = p.get("game_id");
    if (!id) {  // a named matchup: open their next game the snapshot priced, else their latest meeting
      const [a, b] = [p.get("a"), p.get("b")], now = Date.now() - 6 * 36e5;
      const both = (await gameIndex(p.get("sport"))).filter((x) => [x.home, x.away].sort().join() === [a, b].sort().join());
      const next = both.filter((x) => !["FINAL", "OFF"].includes(x.state) && new Date(x.start_time) > now).sort((x, y) => new Date(x.start_time) - new Date(y.start_time));
      const past = both.filter((x) => ["FINAL", "OFF"].includes(x.state)).sort((x, y) => new Date(y.start_time) - new Date(x.start_time));
      for (const x of [...next.slice(0, 3), ...past.slice(0, 10)])
        if ((await fetch(`data/${dataKey(`/api/matchup?game_id=${x.game_id}`)}`, { method: "HEAD" })).ok) { id = x.game_id; break; }
      if (!id) throw new Error("This matchup isn't in the demo snapshot. Pricing any matchup needs the live server: run Oddity yourself to try it.");
    }
    const d = await fileApi(`/api/matchup?game_id=${id}`);
    d.my_bets = (await localBets(new URL(`/api/bets?sport=${d.sport}`, location.href), "GET")).rows.filter((x) => x.game_id === Number(id));
    return d;
  }
  return fileApi(path);
}

// Free-text search over the exported games: teams first, "A vs B" as a matchup.
async function staticSearch(q, sport) {
  const norm = (x) => x.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/\./g, "").trim();
  const keys = [sport, ...state.sports.map((x) => x.key).filter((k) => k !== sport)];
  for (const key of keys) {
    const teams = Object.values(await ensureTeams(key));
    const find = (text) => {
      const t = norm(text).replace(/^the /, "");
      if (!t) return [];
      return teams.filter((x) => { const n = norm(x.name); return t === x.team.toLowerCase() || n === t || n.split(" ").some((w) => w.startsWith(t)) || (t.length > 3 && n.includes(t)); }).map((x) => x.team);
    };
    const parts = q.split(/\s+(?:vs\.?|v\.?|at|@|versus|-)\s+/i);
    let hits, matchup = null;
    if (parts.length === 2) {
      const [a, b] = [find(parts[0])[0], find(parts[1])[0]];
      if (a && b && a !== b) { hits = [a, b]; matchup = { sport: key, a, b }; }
    }
    hits = hits || find(q);
    if (!hits.length) continue;
    const idx = await gameIndex(key), now = Date.now() - 4 * 36e5;
    const mine = idx.filter((g) => matchup ? [g.home, g.away].sort().join() === [...hits].sort().join() : hits.includes(g.home) || hits.includes(g.away));
    const up = mine.filter((g) => !["FINAL", "OFF"].includes(g.state) && new Date(g.start_time) > now).sort((x, y) => new Date(x.start_time) - new Date(y.start_time)).slice(0, 8);
    const past = mine.filter((g) => ["FINAL", "OFF"].includes(g.state)).sort((x, y) => new Date(y.start_time) - new Date(x.start_time)).slice(0, 8);
    return { query: q, matchup, teams: hits.slice(0, 6).map((t) => ({ team: t, sport: key, ...team(key, t) })),
             games: [...up.map((g) => ({ ...g, sport: key, when: "upcoming" })), ...past.map((g) => ({ ...g, sport: key, when: "recent" }))] };
  }
  return { query: q, matchup: null, teams: [], games: [] };
}

// Your paper bets in the demo live in this browser (localStorage) and settle from the snapshot's scores.
async function localBets(url, method, body = {}) {
  const KEY = "oddity.demo.bets", load = () => JSON.parse(localStorage.getItem(KEY) || "[]"), save = (x) => localStorage.setItem(KEY, JSON.stringify(x));
  let all = load();
  const id = Number(url.pathname.split("/")[3]);
  const toDec = (v) => { const x = Number(v); return Math.abs(x) >= 100 ? 1 + (x > 0 ? x / 100 : 100 / -x) : x; };
  if (method === "POST" || method === "PATCH") {
    const price = body.price != null ? toDec(body.price) : null;
    if (price != null && !(price > 1)) throw new Error("Odds must be above 1.00, or American odds like -110 or +150.");
    if (body.stake != null && !(body.stake > 0)) throw new Error("Stake must be more than $0.");
  }
  if (method === "POST") {
    const d = await fileApi(`/api/matchup?game_id=${body.game_id}`);
    const g = d.game, now = new Date().toISOString();
    all.push({ id: Math.max(0, ...all.map((x) => x.id)) + 1, sport: d.sport, game_id: body.game_id, side: body.side, price: toDec(body.price),
               stake: body.stake, note: (body.note || "").trim(), created_at: now, updated_at: now, home: g.home, away: g.away, start_time: g.start_time });
    save(all); return all.at(-1);
  }
  if (method === "PATCH") {
    all = all.map((x) => x.id !== id ? x : { ...x, ...Object.fromEntries(Object.entries(body).filter(([, v]) => v != null)),
      price: body.price != null ? toDec(body.price) : x.price, note: (body.note ?? x.note).trim(), updated_at: new Date().toISOString() });
    save(all); return all.find((x) => x.id === id);
  }
  if (method === "DELETE") { save(all.filter((x) => x.id !== id)); return { deleted: id }; }
  const sport = url.searchParams.get("sport");
  const idx = Object.fromEntries((await gameIndex(sport)).map((g) => [g.game_id, g]));
  const rows = all.filter((b) => !sport || b.sport === sport).map((b) => {
    const g = idx[b.game_id] || {}, r = { ...b, state: g.state, home_score: g.home_score, away_score: g.away_score,
      late: b.created_at >= b.start_time, status: "pending", pnl: null, clv: null };
    if (["FINAL", "OFF"].includes(g.state) && g.home_score != null && g.home_score !== g.away_score) {
      const won = (g.home_score > g.away_score) === (b.side === "home");
      r.status = won ? "won" : "lost"; r.pnl = Math.round((won ? b.stake * (b.price - 1) : -b.stake) * 100) / 100;
    }
    return r;
  }).sort((a, b) => new Date(b.start_time) - new Date(a.start_time) || b.id - a.id);
  const counted = rows.filter((r) => !r.late), done = counted.filter((r) => r.status !== "pending");
  const staked = done.reduce((a, r) => a + r.stake, 0), pnl = done.reduce((a, r) => a + r.pnl, 0);
  return { rows, summary: { bets: counted.length, settled: done.length, pending: counted.length - done.length, late: rows.length - counted.length,
    wins: done.filter((r) => r.status === "won").length, staked, pnl, roi: staked ? pnl / staked : null, avg_clv: null } };
}

function staticChrome() {
  if (!STATIC) return;
  const when = new Date(STATIC.exported_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const bar = document.createElement("div");
  bar.className = "demo-bar";
  bar.innerHTML = `<p><b>Demo snapshot</b> from ${esc(when)}. Odds and predictions are frozen, and your paper bets save in this browser.
    <a href="${esc(STATIC.repo)}#run-it">Run it yourself</a> for live data.</p>`;
  $(".topbar").after(bar);
  ["#refresh-btn", "#train-btn"].forEach((id) => $(id) && ($(id).style.display = "none"));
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

// ---------------------------------------------------------------- scoreboard counters (the signature)
// Figures render at their final value, then tick up from zero once they scroll into view.
const FMT = {
  int: (v) => Math.round(v).toLocaleString(),
  pct0: (v) => (v * 100).toFixed(0) + "%",
  pct1: (v) => (v * 100).toFixed(1) + "%",
  spct: (v) => signed(v),
  d1: (v) => v.toFixed(1),
  d2: (v) => v.toFixed(2),
  d4: (v) => v.toFixed(4),
  money: (v) => money(v),
};
const C = (v, f = "int") => (v == null || Number.isNaN(v) ? "–" : `<span class="count" data-to="${v}" data-f="${f}">${FMT[f](v)}</span>`);
const io = new IntersectionObserver((entries) => entries.forEach((e) => {
  if (!e.isIntersecting) return;
  io.unobserve(e.target);
  const el = e.target, to = Number(el.dataset.to), f = FMT[el.dataset.f], t0 = performance.now(), dur = 900;
  const step = (t) => {
    const k = Math.min(1, (t - t0) / dur);
    el.textContent = f(to * (1 - Math.pow(1 - k, 3)));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}));
function animate(root = document) {
  if (!reduceMotion.matches) {
    $$(".count[data-to]:not([data-done])", root).forEach((el) => { el.dataset.done = "1"; el.textContent = FMT[el.dataset.f](0); io.observe(el); });
  }
  // Bars grow from nothing to their value on the next frame.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $$("[data-w]", root).forEach((el) => (el.style.width = el.dataset.w));
    $$("[data-g]", root).forEach((el) => (el.style.flexGrow = el.dataset.g));
  }));
}

// ---------------------------------------------------------------- teams: logos + colours
const state = { sport: localStorage.getItem("oddity.sport") || "nba", sports: [], view: "home", teams: {},
                items: [], filter: "all", sort: "time", status: null };
const sportInfo = (k = state.sport) => state.sports.find((s) => s.key === k) || { key: k, name: k.toUpperCase(), unit: "points" };
const isNBA = (k = state.sport) => sportInfo(k).unit === "points";

async function ensureTeams(sport) {
  if (state.teams[sport]) return state.teams[sport];
  const list = await api(`/api/teams?sport=${sport}`).catch(() => []);
  state.teams[sport] = Object.fromEntries(list.map((t) => [t.team, t]));
  return state.teams[sport];
}
const team = (sport, abbr) => state.teams[sport]?.[abbr] || { team: abbr, name: abbr, brand: null };
const nick = (sport, abbr) => team(sport, abbr).brand?.short || team(sport, abbr).name.split(" ").pop();

function lum(hex) {
  const n = parseInt(hex.slice(1), 16);
  const c = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
const rgbDist = (a, b) => {
  const x = parseInt(a.slice(1), 16), y = parseInt(b.slice(1), 16);
  return Math.hypot(((x >> 16) & 255) - ((y >> 16) & 255), ((x >> 8) & 255) - ((y >> 8) & 255), (x & 255) - (y & 255));
};
// A team colour that reads on a dark surface: navy and black fall back to the alternate colour.
function visible(b, skip) {
  for (const c of [b?.color, b?.alt]) if (c && /^#[0-9a-f]{6}$/i.test(c) && lum(c) > 0.045 && (!skip || rgbDist(c, skip) > 90)) return c;
  return skip && rgbDist("#8a8a92", skip) < 90 ? "#5b5b63" : "#8a8a92";
}
function pairColors(sport, away, home) {
  const h = visible(team(sport, home).brand);
  return [visible(team(sport, away).brand, h), h];
}

function mark(sport, abbr, size = "") {
  const b = team(sport, abbr).brand, c = visible(b);
  if (b?.logo_dark) return `<img class="logo ${size}" src="${esc(b.logo_dark)}" alt="" loading="lazy" decoding="async" data-abbr="${esc(abbr)}" data-c="${c}">`;
  return `<span class="mono-mark ${size}" style="background:${c}" aria-hidden="true">${esc(abbr)}</span>`;
}
// A logo that fails to load becomes a monogram in the team's colour.
document.addEventListener("error", (e) => {
  const img = e.target;
  if (!(img instanceof HTMLImageElement) || !img.classList.contains("logo")) return;
  const span = document.createElement("span");
  span.className = img.className.replace("logo", "mono-mark");
  span.style.background = img.dataset.c || "#5b5b63";
  span.textContent = img.dataset.abbr || "";
  img.replaceWith(span);
}, true);

// ---------------------------------------------------------------- router
const VIEWS = ["home", "game", "team", "board", "models", "journal", "research"];
function route() {
  const [head, ...rest] = location.hash.slice(1).split("/").map(decodeURIComponent);
  if (head === "game" && rest[0]) return show("game", { game_id: Number(rest[0]) });
  if (head === "matchup" && rest.length === 3) return show("game", { sport: rest[0], a: rest[1], b: rest[2] });
  if (head === "team" && rest.length === 2) return show("team", { sport: rest[0], abbr: rest[1] });
  show(VIEWS.includes(head) ? head : "home");
}
window.addEventListener("hashchange", route);

function show(view, params = {}) {
  const changed = state.view !== view || view === "game" || view === "team";
  state.view = view;
  const tab = view === "game" || view === "team" ? "home" : view;
  $$(".tab").forEach((t) => (t.dataset.view === tab ? t.setAttribute("aria-current", "page") : t.removeAttribute("aria-current")));
  $$(".view").forEach((v) => (v.hidden = v.id !== `view-${view}`));
  if (changed) window.scrollTo(0, 0);
  closeSuggest();
  ({ home: loadHome, game: () => loadDossier(params), team: () => loadTeam(params), board: loadBoard,
     research: loadResearch, models: loadModels, journal: loadJournal })[view]?.();
}

function segmented(group, onPick) {
  $$("button", group).forEach((b) => b.addEventListener("click", () => {
    $$("button", group).forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    onPick(b);
  }));
}

function renderLeagues() {
  $("#league").innerHTML = state.sports.map((s) =>
    `<button role="radio" aria-checked="${s.key === state.sport}" data-sport="${s.key}">${esc(s.name)}</button>`).join("");
  segmented($("#league"), async (b) => {
    state.sport = b.dataset.sport;
    localStorage.setItem("oddity.sport", state.sport);
    syncPlaceholders();
    await ensureTeams(state.sport);
    if (state.view === "game" || state.view === "team") location.hash = "";
    else show(state.view);
  });
}
function syncPlaceholders() {
  const ex = isNBA() ? "Lakers vs Celtics" : "Oilers vs Maple Leafs";
  $("#q").placeholder = ex;
  $("#research-q").placeholder = ex;
  $("#league-name").textContent = sportInfo().name;
  document.body.dataset.sport = state.sport;
}

async function loadStatus() {
  try {
    const s = await api("/api/status");
    state.status = s;
    if (!state.sports.length) {
      state.sports = s.sports;
      if (!s.sports.some((x) => x.key === state.sport)) state.sport = s.default_sport;
      renderLeagues();
    }
    if (STATIC) { $("#status").innerHTML = `<span class="dot"></span>Snapshot ${new Date(STATIC.exported_at).toLocaleDateString([], { month: "short", day: "numeric" })}`; return; }
    const fresh = s.last_refresh && Date.now() - new Date(s.last_refresh) < 30 * 6e4;
    $("#status").innerHTML = `<span class="dot ${fresh ? "live" : ""}"></span>${s.last_refresh ? `Odds ${ago(s.last_refresh)}` : "No odds yet"}`;
    $("#status").title = `${s.counts.games.toLocaleString()} games, ${s.counts.odds_snapshots.toLocaleString()} price snapshots, ${s.counts.player_games.toLocaleString()} player box scores`;
  } catch { $("#status").innerHTML = `<span class="dot"></span>Server unreachable`; }
}

// ---------------------------------------------------------------- search
let suggestTimer, suggestSeq = 0, options = [];
const q = $("#q"), list = $("#suggest");

function closeSuggest() { list.hidden = true; q.setAttribute("aria-expanded", "false"); q.removeAttribute("aria-activedescendant"); }
function openSuggest(html, opts) {
  options = opts;
  list.innerHTML = html;
  list.hidden = false;
  q.setAttribute("aria-expanded", "true");
  select(opts.length ? 0 : -1);
  $$("[role=option]", list).forEach((li, i) => {
    li.addEventListener("mousedown", (e) => { e.preventDefault(); go(i); });
    li.addEventListener("mousemove", () => select(i));
  });
}
function select(i) {
  $$("[role=option]", list).forEach((li, j) => li.setAttribute("aria-selected", String(i === j)));
  const li = $$("[role=option]", list)[i];
  if (li) { q.setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); }
  list.dataset.sel = i;
}
function go(i) {
  const o = options[i];
  if (!o) return;
  closeSuggest();
  q.blur();
  location.hash = o.href;
}

function option(id, href, left, main, sub, side) {
  return { html: `<li role="option" id="opt-${id}" aria-selected="false">${left}<div class="opt-main"><b>${main}</b>${sub ? `<small>${sub}</small>` : ""}</div><span class="opt-side">${side || ""}</span></li>`, href };
}

function gameOption(g, i) {
  const s = g.sport, upcoming = g.when === "upcoming";
  const score = upcoming ? when(g.start_time) : `${g.away} ${g.away_score}–${g.home_score} ${g.home}`;
  return option(`g${i}`, `game/${g.game_id}`, `<span class="pair">${mark(s, g.away)}${mark(s, g.home)}</span>`,
    `${esc(nick(s, g.away))} at ${esc(nick(s, g.home))}`, upcoming ? "Upcoming" : `Final, ${shortDate(g.start_time)}`, esc(score));
}

async function suggest() {
  const text = q.value.trim(), seq = ++suggestSeq;
  if (text.length < 2) {
    const items = state.home?.slice(0, 6) || [];
    if (!items.length) return closeSuggest();
    const opts = items.map((it, i) => gameOption({ ...it.game, sport: it.sport, when: "upcoming" }, i));
    return openSuggest(`<li class="group" role="presentation">Coming up</li>${opts.map((o) => o.html).join("")}`, opts);
  }
  let r;
  try { r = await api(`/api/search?q=${encodeURIComponent(text)}&sport=${state.sport}`); } catch { return; }
  if (seq !== suggestSeq) return;  // a newer keystroke already answered
  const sport = r.matchup?.sport || r.teams[0]?.sport || state.sport;
  await ensureTeams(sport);
  const opts = [], groups = [];
  if (r.matchup) {
    const { a, b } = r.matchup;
    opts.push(option("m", `matchup/${sport}/${a}/${b}`, `<span class="pair">${mark(sport, a)}${mark(sport, b)}</span>`,
      `${esc(team(sport, a).name)} vs ${esc(team(sport, b).name)}`, "Full matchup: model, market, form, head-to-head", "Open"));
    groups.push(["Matchup", 1]);
  } else if (r.teams.length) {
    r.teams.forEach((t, i) => opts.push(option(`t${i}`, `team/${t.sport}/${t.team}`, mark(t.sport, t.team), esc(t.name), sportInfo(t.sport).name, "Team")));
    groups.push(["Teams", r.teams.length]);
  }
  const up = r.games.filter((g) => g.when === "upcoming").slice(0, 4), past = r.games.filter((g) => g.when === "recent").slice(0, 4);
  up.forEach((g, i) => opts.push(gameOption(g, `u${i}`)));
  if (up.length) groups.push(["Upcoming", up.length]);
  past.forEach((g, i) => opts.push(gameOption(g, `r${i}`)));
  if (past.length) groups.push(["Recent results", past.length]);
  if (!opts.length) {
    return openSuggest(`<li class="none" role="presentation">No team matches “${esc(text)}”. Try a city, a nickname or two teams, like ${esc(q.placeholder)}.</li>`, []);
  }
  let html = "", k = 0;
  for (const [label, n] of groups) { html += `<li class="group" role="presentation">${label}</li>` + opts.slice(k, k + n).map((o) => o.html).join(""); k += n; }
  openSuggest(html, opts);
}

q.addEventListener("input", () => { clearTimeout(suggestTimer); suggestTimer = setTimeout(suggest, 120); });
q.addEventListener("focus", suggest);
q.addEventListener("blur", () => setTimeout(closeSuggest, 120));
q.addEventListener("keydown", (e) => {
  const n = options.length, i = Number(list.dataset.sel ?? -1);
  if (e.key === "ArrowDown" && n) { e.preventDefault(); if (list.hidden) suggest(); else select((i + 1) % n); }
  else if (e.key === "ArrowUp" && n) { e.preventDefault(); select((i - 1 + n) % n); }
  else if (e.key === "Escape") { closeSuggest(); }
});
$("#omnibox").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearTimeout(suggestTimer);
  if (list.hidden || !options.length) await suggest();
  go(Math.max(0, Number(list.dataset.sel ?? 0)));
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "/" || e.metaKey || e.ctrlKey || /input|textarea/i.test(document.activeElement?.tagName)) return;
  e.preventDefault();
  if (state.view !== "home") location.hash = "";
  setTimeout(() => q.focus(), 0);
});

// ---------------------------------------------------------------- home
function fairLine(it) {
  const sm = it.score_markets, g = it.game;
  if (sm.kind !== "normal") return `${(sm.exp_away + sm.exp_home).toFixed(1)} goals expected`;
  const fav = sm.fair_spread <= 0 ? g.home : g.away;
  return `Fair line ${esc(fav)} ${line(-Math.abs(sm.fair_spread))}`;
}
function tag(it) {
  const m = it.market;
  if (m.fair_home == null) return `<span class="tag">No odds yet</span>`;
  if (m.pick && m.warning) return `<span class="tag flag">Large gap</span>`;
  if (m.pick) return `<span class="tag pick">${esc(it.game[m.pick])} ${signed(m.sides[m.pick].ev)} EV</span>`;
  return `<span class="tag">Pass</span>`;
}
function tile(it) {
  const g = it.game, s = it.sport, p = it.p_home, [ca, ch] = pairColors(s, g.away, g.home);
  const row = (side, prob) => `<div class="tile-team ${prob >= 0.5 ? "fav" : ""}">${mark(s, g[side])}
      <span><b>${esc(g[side])}</b><span class="nm">${esc(nick(s, g[side]))}</span></span><span class="p">${C(prob, "pct0")}</span></div>`;
  return `<a class="tile" href="#game/${g.game_id}" aria-label="${esc(it.away_name)} at ${esc(it.home_name)}, ${when(g.start_time)}">
    <div class="tile-head"><span>${when(g.start_time)}</span>${tag(it)}</div>
    ${row("away", 1 - p)}${row("home", p)}
    <div class="duel" aria-hidden="true"><i style="background:${ca};flex-grow:1" data-g="${(1 - p).toFixed(3)}"></i><i style="background:${ch};flex-grow:1" data-g="${p.toFixed(3)}"></i></div>
    <div class="tile-foot"><span>${fairLine(it)}</span><span>${it.market.fair_home != null ? `Market ${pct(it.market.fair_home, 0)} ${esc(g.home)}` : esc(g.venue || "")}</span></div>
  </a>`;
}

async function loadHome() {
  syncPlaceholders();
  const sport = state.sport;
  $("#tiles").innerHTML = Array.from({ length: 6 }, () => `<div class="tile"><span class="skeleton" style="width:40%;margin-bottom:16px"></span><span class="skeleton" style="margin-bottom:10px"></span><span class="skeleton" style="margin-bottom:18px"></span><span class="skeleton" style="width:60%"></span></div>`).join("");
  if (!$("#engine").dataset.sport || $("#engine").dataset.sport !== sport) $("#engine").innerHTML = "";
  await ensureTeams(sport);
  const [items, bt] = await Promise.all([api(`/api/tonight?sport=${sport}`).catch(() => null), api(`/api/backtest?sport=${sport}`).catch(() => null)]);
  if (sport !== state.sport || state.view !== "home") return;
  state.home = items || [];
  if (items == null) $("#tiles").innerHTML = `<p class="warning">Couldn't load upcoming games. Check that the server is running, then reload.</p>`;
  else if (!items.length) $("#tiles").innerHTML = `<div class="panel"><p class="empty">No ${esc(sportInfo().name)} games in the next four days. Search any two teams to price a meeting as if it were played tonight.</p></div>`;
  else $("#tiles").innerHTML = items.slice(0, 8).map(tile).join("");
  $("#tonight-title").textContent = items?.length && dayLabel(items[0].game.start_time)[0] === "Tonight" ? "Tonight and next" : "Coming up";
  $("#quick").innerHTML = (items || []).slice(0, 4).map((it) => `<a class="chip" href="#game/${it.game.game_id}">${mark(sport, it.game.away)}${esc(it.game.away)} <span class="vs">at</span> ${mark(sport, it.game.home)}${esc(it.game.home)}</a>`).join("");
  renderEngine(bt && !bt.error ? bt : null);
  animate($("#view-home"));
}

function renderEngine(bt) {
  const s = state.status, c = s?.counts || {}, names = MODEL_NAMES();
  let wide = `<a class="wide" href="#models"><div class="head">${ICON.models}<h3>Model ensemble</h3></div>
    <p>Elo ratings with margin of victory, a points-margin model and a logistic regression on rest, form and lineups,
      stacked into one probability. Every number below comes from a walk-forward test on games the models never saw.</p>`;
  if (bt) {
    const ms = Object.entries(bt.models), lo = 0.5, hi = Math.max(...ms.map(([, m]) => m.accuracy));
    wide += `<div class="members">${ms.map(([k, m]) => `<div class="${k === "ensemble" ? "best" : ""}"><span>${esc(names[k] || k)}</span>
        <span class="track"><i style="width:0" data-w="${Math.max(2, ((m.accuracy - lo) / (hi - lo)) * 100).toFixed(1)}%"></i></span><span>${pct(m.accuracy)}</span></div>`).join("")}</div>
      <div class="stat"><div><b class="accent">${C(bt.models.ensemble.accuracy, "pct1")}</b><small>winners picked out of sample</small></div>
        <div><b>${C(bt.models.ensemble.log_loss, "d4")}</b><small>log loss, coin flip 0.6931</small></div>
        <div><b>${C(bt.n_games)}</b><small>games tested</small></div></div>`;
  } else wide += `<div class="stat"><div><b>–</b><small>no backtest yet: choose Retrain models in the Model lab</small></div></div>`;
  wide += `</a>`;
  const card = (href, icon, title, text, stats) => `<a href="${href}"><div class="head">${icon}<h3>${title}</h3></div><p>${text}</p>
    <div class="stat">${stats.map(([v, l]) => `<div><b>${C(v)}</b><small>${l}</small></div>`).join("")}</div></a>`;
  $("#engine").dataset.sport = state.sport;
  $("#engine").innerHTML = wide +
    card("#board", ICON.market, "Market scan", "Every sportsbook price is de-vigged, outliers dropped, and set against Oddity's number.", [[c.odds_snapshots, "price snapshots"]]) +
    card("#research", ICON.research, "Research agents", "Claude agents read injury reports and news, then a contrarian argues the other side.", [[c.research_runs, "research memos"]]) +
    card("#journal", ICON.journal, "Paper journal", "Each prediction is written down before tip-off and settled after, with closing line value.", [[c.predictions, "predictions logged"], [c.settlements, "settled"]]) +
    card("#models", ICON.data, "Box scores", "Player box scores drive the lineup model: who is missing tonight, and how much he usually adds.", [[c.games, "games"], [c.player_games, "player lines"]]);
}

// ---------------------------------------------------------------- the price strip (board)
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
  const m = item.market, t = (k) => item.game[k];
  if (m.fair_home == null) return `<b>No odds yet</b>Prices usually post on game day`;
  const best = m.sides.home.ev > m.sides.away.ev ? "home" : "away";
  let html = m.pick
    ? `<b class="pick">${esc(t(m.pick))} at ${m.sides[m.pick].dec.toFixed(2)}</b>EV <span class="num">${signed(m.sides[m.pick].ev)}</span>, stake <span class="num">${money(m.stake)}</span>`
    : `<b>Pass</b>Best EV <span class="num">${signed(m.sides[best].ev)}</span> on ${esc(t(best))}`;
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

// Plain-language reasons behind a lean, from the same features the models used.
function reasons(it, side) {
  const f = it.features, g = it.game, opp = side === "home" ? "away" : "home", out = [];
  const elo = (f[`elo_${side}`] - f[`elo_${opp}`]) + (side === "home" ? f.home_adv : -f.home_adv);
  const where = isNBA(it.sport) ? "home court" : "home ice";
  out.push(elo >= 0 ? `Elo rates ${esc(g[side])} ${Math.round(elo)} points stronger, ${where} included`
    : it.market.sides ? `${esc(g[side])} is the underdog by ${Math.round(-elo)} Elo points, but the price pays more than that risk`
    : `Elo alone favours ${esc(g[opp])} by ${Math.round(-elo)} points, ${where} included; the other models disagree`);
  if (f[`b2b_${opp}`] && !f[`b2b_${side}`]) out.push(`${esc(g[opp])} is on the second night of a back-to-back`);
  else if (f[`dense_${opp}`] && !f[`dense_${side}`]) out.push(`${esc(g[opp])} is playing a third game in four nights`);
  const lineup = (f[`avail_${side}`] || 0) - (f[`avail_${opp}`] || 0);
  const missing = (it.lineup_notes?.[opp] || []).filter((n) => n.impact < 0).map((n) => esc(n.name));
  if (lineup > 3) out.push(`Lineups favour ${esc(g[side])} by ${lineup.toFixed(1)} Game Score points tonight${missing.length ? ` (${esc(g[opp])} without ${missing.slice(0, 2).join(" and ")})` : ""}`);
  const s = it.market.sides?.[side];
  out.push(s ? `Oddity gives ${esc(g[side])} ${pct(s.p)}; the market's fair price is ${pct(s.fair)}`
    : `Oddity gives ${esc(g[side])} ${pct(side === "home" ? it.p_home : 1 - it.p_home)}`);
  return out;
}

// ---------------------------------------------------------------- dossier
async function loadDossier(params) {
  const box = $("#dossier");
  box.innerHTML = `<div class="faceoff"><span class="skeleton" style="width:30%;margin:0 auto 32px"></span>
    <div class="fo-row"><span class="skeleton" style="height:88px"></span><span></span><span class="skeleton" style="height:88px"></span></div>
    <span class="skeleton" style="height:12px;margin-top:40px"></span></div>`;
  const qs = params.game_id ? `game_id=${params.game_id}` : `sport=${params.sport}&a=${encodeURIComponent(params.a)}&b=${encodeURIComponent(params.b)}`;
  let d;
  try { d = await api(`/api/matchup?${qs}`); }
  catch (e) { box.innerHTML = `<p class="warning">Couldn't build this matchup: ${esc(e.message)}</p>`; return; }
  await ensureTeams(d.sport);
  if (state.view !== "game") return;
  box.innerHTML = dossier(d);
  state.dossier = d;
  $("[data-log-bet]", box)?.addEventListener("click", () => openBet({ game: { ...d.game, sport: d.sport }, prediction: d.prediction }));
  $$(".research-this", box).forEach((b) => b.addEventListener("click", () => startResearch(d.game.game_id ? { game_id: d.game.game_id, sport: d.sport } : { query: `${d.game.away_name} at ${d.game.home_name}`, sport: d.sport })));
  animate(box);
}

function dossier(d) {
  const s = d.sport, g = d.game, it = d.prediction, H = d.home, A = d.away;
  const [ca, ch] = pairColors(s, g.away, g.home);
  const final = ["FINAL", "OFF"].includes(g.state) && g.home_score != null;
  const venue = it?.game?.venue;
  const meta = final ? `Final, ${new Date(g.start_time).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" })}`
    : g.start_time ? `${new Date(g.start_time).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}, ${clock(g.start_time)}${venue ? `, ${esc(venue)}` : ""}`
    : `No game scheduled. Priced as if played tonight in ${esc(g.home_name.split(" ").slice(0, -1).join(" ") || g.home_name)}`;
  const side = (P, k) => `<a class="fo-team ${k}" href="#team/${s}/${P.team}">${mark(s, P.team, "xl")}
      <div><h2>${esc(P.name)}</h2><p>${rec(P.record)}, ${P.rank ? `Elo #${P.rank}` : "unranked"}, ${esc(P.streak)}</p><p>${form(P.last10.slice(0, 5).reverse())}</p></div></a>`;
  const mid = final
    ? `<div class="score"><span class="${g.away_score < g.home_score ? "lose" : ""}">${g.away_score}</span>–<span class="${g.home_score < g.away_score ? "lose" : ""}">${g.home_score}</span></div><div class="when">Final</div>`
    : `<div class="at">at</div>${g.start_time ? `<div class="tip">${clock(g.start_time)}</div><div class="when">${dayLabel(g.start_time)[0].length > 9 ? shortDate(g.start_time) : dayLabel(g.start_time)[0]}</div>` : `<div class="when">Hypothetical</div>`}`;

  let meter = "", keys = "";
  if (it) {
    const p = it.p_home, fair = it.market.fair_home, sm = it.score_markets;
    meter = `<div class="meter">
        <div class="meter-nums"><div><b class="${p > 0.5 ? "dim" : ""}">${C(1 - p, "pct1")}</b><span>${esc(nick(s, g.away))} win</span></div>
          <div><b class="${p < 0.5 ? "dim" : ""}">${C(p, "pct1")}</b><span>${esc(nick(s, g.home))} win</span></div></div>
        <div class="meter-bar" role="img" aria-label="Oddity: ${esc(g.away)} ${pct(1 - p)}, ${esc(g.home)} ${pct(p)}${fair != null ? `. Market: ${esc(g.home)} ${pct(fair)}` : ""}">
          <i style="background:${ca};flex-grow:1" data-g="${(1 - p).toFixed(4)}"></i><i style="background:${ch};flex-grow:1" data-g="${p.toFixed(4)}"></i>
          ${fair != null ? `<span class="mkt" style="left:${((1 - fair) * 100).toFixed(2)}%"></span>` : ""}</div>
        <div class="meter-legend"><span>Oddity's ensemble</span>${fair != null ? `<span><i></i>Market, vig removed: ${esc(g.home)} ${pct(fair)}</span>` : `<span>No sportsbook prices yet</span>`}</div>
      </div>`;
    const m = it.market, best = m.sides ? (m.sides.home.ev > m.sides.away.ev ? "home" : "away") : null;
    const k = (label, value, cls = "") => `<div><dt>${label}</dt><dd class="${cls}">${value}</dd></div>`;
    keys = `<dl class="keyrow">${sm.kind === "normal"
      ? k("Fair spread", `${esc(sm.fair_spread <= 0 ? g.home : g.away)} ${line(-Math.abs(sm.fair_spread))}${m.lines?.spread != null ? `<small>books ${esc(g.home)} ${line(m.lines.spread)}</small>` : ""}`) +
        k("Expected score", `${C(sm.exp_away, "d1")}–${C(sm.exp_home, "d1")}`) +
        k("Projected total", `${C(sm.total ?? sm.exp_home + sm.exp_away, "d1")}${m.lines?.total != null ? `<small>books ${m.lines.total}</small>` : ""}`)
      : k("Expected goals", `${C(sm.exp_away, "d2")}–${C(sm.exp_home, "d2")}`) +
        k("Total goals", C(sm.exp_home + sm.exp_away, "d2")) +
        k("Tied after 60", C(sm.reg_tie, "pct0"))}
      ${best ? k(m.pick ? "Pick EV" : "Best EV", `${C(m.sides[m.pick || best].ev, "spct")}<small>${esc(g[m.pick || best])}</small>`, m.pick && !m.warning ? "accent" : "")
        : k("Market", "No odds yet")}</dl>`;
  }

  const left = [], right = [];
  if (it) {
    left.push(verdictCard(it, d));
    left.push(membersCard(it));
    left.push(it.score_markets.kind === "normal" ? marginPanel(it.score_markets, it.market, it.game) : poissonPanel(it.score_markets, it.game));
    left.push(marketCard(it, d));
    const lu = lineupCard(it);
    if (lu) left.push(lu);
  } else {
    left.push(calledCard(d));
    if (d.box_score) left.push(boxCard(d, ca, ch));
  }
  right.push(tapeCard(s, A, H, ca, ch));
  right.push(`<div class="card"><h3>Last 10 games</h3><div class="two">${[A, H].map((P) =>
    `<div><h4>${mark(s, P.team)}${esc(nick(s, P.team))} <small>${rec(P.last10_record)}</small></h4>${gameList(s, P.last10.slice(0, 10), P.team)}</div>`).join("")}</div></div>`);
  right.push(h2hCard(d));
  right.push(researchCard(d));

  return `<nav class="crumbs" aria-label="Breadcrumb"><a href="#">Search</a>${ICON.right}<span>${esc(g.away_name)} at ${esc(g.home_name)}</span></nav>
    <section class="faceoff" style="--away-c:${ca};--home-c:${ch}" aria-label="Face-off">
      <p class="fo-meta">${meta}</p>
      <div class="fo-row">${side(A, "away")}<div class="fo-mid">${mid}</div>${side(H, "home")}</div>
      ${meter}${keys}
    </section>
    <div class="dossier-grid"><div class="stack">${left.join("")}</div><div class="stack">${right.join("")}</div></div>`;
}

// Finished games: what Oddity wrote down before tip-off, and the box score.
function calledCard(d) {
  const g = d.game, j = d.journal, homeWon = g.home_score > g.away_score;
  const winner = homeWon ? g.home_name : g.away_name;
  if (!j) return `<div class="card"><h3>Before tip-off</h3><p class="lede" style="margin:0">${esc(winner)} won ${Math.max(g.home_score, g.away_score)}–${Math.min(g.home_score, g.away_score)}.
    Oddity didn't journal this game: it writes predictions down only while the server is running.</p>${myBetsBlock(d)}</div>`;
  const fav = j.p_home >= 0.5 ? "home" : "away", right = (fav === "home") === homeWon, pf = fav === "home" ? j.p_home : 1 - j.p_home;
  const pick = j.pick ? `${esc(g[j.pick])} at ${j.pick_dec.toFixed(2)}` : "No bet";
  return `<div class="card verdict-card"><div><p class="k">Oddity before tip-off, ${new Date(j.made_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</p>
      <p class="big">${esc(g[fav])} ${pct(pf)} <span class="tag ${right ? "win" : "loss"}" style="vertical-align:4px">${right ? "called it" : "missed"}</span></p>
      <ul><li>The market had ${esc(g.home)} at ${pct(j.fair_home)} after removing the vig</li>
        <li>${j.pick ? `Paper bet: ${pick}${j.pnl != null ? `, ${j.pnl >= 0 ? "won" : "lost"} ${money(Math.abs(j.pnl))}` : ""}${j.clv != null ? `, closing line value ${signed(j.clv)}` : ""}` : "No bet: the gap didn't clear the vig"}</li></ul>
      <div class="actions"><a class="btn" href="#journal">Open the journal</a></div>${myBetsBlock(d)}</div></div>`;
}

function boxCard(d, ca, ch) {
  const g = d.game, b = d.box_score, A = b.away, H = b.home;
  const pctOf = (m, a) => (a ? m / a : 0);
  const rows = [
    ["Field goals", `${A.fieldGoalsMade}-${A.fieldGoalsAttempted}`, `${H.fieldGoalsMade}-${H.fieldGoalsAttempted}`, pctOf(A.fieldGoalsMade, A.fieldGoalsAttempted), pctOf(H.fieldGoalsMade, H.fieldGoalsAttempted)],
    ["Three pointers", `${A.threePointFieldGoalsMade}-${A.threePointFieldGoalsAttempted}`, `${H.threePointFieldGoalsMade}-${H.threePointFieldGoalsAttempted}`, pctOf(A.threePointFieldGoalsMade, A.threePointFieldGoalsAttempted), pctOf(H.threePointFieldGoalsMade, H.threePointFieldGoalsAttempted)],
    ["Free throws", `${A.freeThrowsMade}-${A.freeThrowsAttempted}`, `${H.freeThrowsMade}-${H.freeThrowsAttempted}`, pctOf(A.freeThrowsMade, A.freeThrowsAttempted), pctOf(H.freeThrowsMade, H.freeThrowsAttempted)],
    ["Rebounds", A.rebounds, H.rebounds, A.rebounds, H.rebounds],
    ["Assists", A.assists, H.assists, A.assists, H.assists],
  ].filter((r) => r[3] != null && r[4] != null);
  const fmt = (v) => (typeof v === "number" ? String(Math.round(v)) : String(v).replace(/\.0\b/g, ""));
  return `<div class="card"><h3>Box score <small>team totals</small></h3>
    <div class="tape-head"><span class="side">${mark(d.sport, g.away)}${esc(g.away)}</span><span class="side home">${esc(g.home)}${mark(d.sport, g.home)}</span></div>
    ${rows.map(([label, av, hv, a, h]) => {
      const hi = Math.max(a, h) || 1, sh = (v) => 20 + 80 * (v / hi);
      const v = (k, val, raw, w, better, c) => `<span class="v ${k} ${better ? "better" : ""}" style="--tc:${c}">${fmt(val)}${raw < 1 && raw > 0 ? ` <small>${pct(raw, 0)}</small>` : ""}<span class="bar"><i style="width:0" data-w="${w.toFixed(0)}%"></i></span></span>`;
      return `<div class="tape-row">${v("away", av, a, sh(a), a > h, ca)}<span class="lbl">${label}</span>${v("home", hv, h, sh(h), h > a, ch)}</div>`;
    }).join("")}</div>`;
}

const form = (rows) => `<span class="form" aria-label="Recent results: ${rows.map((r) => (r.won ? "win" : "loss")).join(", ")}">${rows.map((r) => `<i class="${r.won ? "w" : "l"}">${r.won ? "W" : "L"}</i>`).join("")}</span>`;

function gameList(s, rows, abbr) {
  if (!rows.length) return `<p class="empty">No games this season yet</p>`;
  return `<ul class="games">${rows.map((r) => `<li><a href="#game/${r.game_id}"><span class="d">${shortDate(r.date)}</span>${mark(s, r.opp)}
      <span class="vs">${r.home ? "vs" : "at"} <b>${esc(r.opp)}</b></span><span class="r"><b class="${r.won ? "w" : "l"}">${r.won ? "W" : "L"}</b>${r.us}–${r.them}${r.ot ? " OT" : ""}</span></a></li>`).join("")}</ul>`;
}

function verdictCard(it, d) {
  const m = it.market, g = it.game, lean = it.p_home >= 0.5 ? "home" : "away";
  const side = m.pick || lean, name = side === "home" ? it.home_name : it.away_name;
  let head, ticket = "", flag = "";
  if (m.fair_home == null) head = `<p class="k">No sportsbook prices yet</p><p class="big">Oddity leans ${esc(name)}</p>`;
  else if (m.pick) {
    const s = m.sides[m.pick];
    head = `<p class="k k-row">Value pick${m.warning ? ` <span class="tag flag">Large gap</span>` : ""}</p><p class="big pick">${esc(name)} at ${s.dec.toFixed(2)}</p>`;
    ticket = `<aside class="ticket" aria-label="Paper ticket"><dl>
        <dt>Best price</dt><dd>${s.dec.toFixed(2)}</dd><dt>Book</dt><dd>${esc(s.book)}</dd>
        <dt>Edge</dt><dd>${signed(s.edge)}</dd><dt>Expected value</dt><dd class="big">${signed(s.ev)}</dd>
        <dt>Paper stake</dt><dd>${money(m.stake)}</dd></dl></aside>`;
    if (m.warning) flag = `<p class="flagline">${ICON.flag}<span><b>Research before trusting this.</b> Oddity is ${Math.abs(s.edge * 100).toFixed(1)} points away from the market. A gap that big usually means the books know something the model doesn't, like a late injury or lineup change.</span></p>`;
  } else head = `<p class="k">Pass</p><p class="big">No edge after the vig</p>`;
  return `<div class="card verdict-card"><div>${head}
      <ul>${reasons(it, side).map((r) => `<li>${r}</li>`).join("")}</ul>
      ${flag}
      <div class="actions">${d.game.game_id ? `<button class="btn btn-primary" data-log-bet>Log a paper bet</button>` : ""}<button class="btn research-this">Research this game</button></div>
      ${myBetsBlock(d)}
    </div>${ticket}</div>`;
}

// Your bets on this game, each one a click away from the edit dialog.
function myBetsBlock(d) {
  const rows = d.my_bets || [];
  if (!rows.length) return "";
  return `<div class="mybets"><h4>Your bets on this game</h4><ul>${rows.map((b) => `<li>${mark(d.sport, b[b.side])}
      <span class="grow"><b>${esc(b[b.side])} at ${b.price.toFixed(2)}</b>, ${money(b.stake)}${b.note ? `, ${esc(b.note)}` : ""}</span>
      ${b.status !== "pending" ? `<span class="tag ${b.status === "won" ? "win" : "loss"}">${b.status} ${money(b.pnl)}</span>` : ""}
      <button class="icon-btn" data-edit-bet="${b.id}" aria-label="Edit bet on ${esc(b[b.side])}">${ICON.edit}</button></li>`).join("")}</ul></div>`;
}

function membersCard(it) {
  const names = MODEL_NAMES(it.sport), g = it.game;
  const rows = [["elo", it.elo], ["score", it.score], ["logistic", it.logistic], ["ensemble", it.p_home]];
  return `<div class="card"><h3>How each model sees it <small>${esc(g.home)} win probability</small></h3><div class="members-list">
    ${rows.map(([k, p]) => `<div class="${k === "ensemble" ? "ens" : ""}"><span>${esc(names[k])}</span><span class="track"><i style="width:0" data-w="${(p * 100).toFixed(1)}%"></i></span><span>${pct(p)}</span></div>`).join("")}
    </div><p class="note">The ensemble is a stacked blend, trained on which model was right more often out of sample.</p></div>`;
}

function marketCard(it, d) {
  const m = it.market, g = it.game;
  if (!m.books?.length) return `<div class="card"><h3>Market</h3><p class="empty">No sportsbook prices yet. They usually appear on game day, and Oddity snapshots them every 15 minutes while the server runs.</p></div>`;
  const books = `<table class="data"><tr><th>Book</th><th>${esc(g.away)}</th><th>${esc(g.home)}</th><th>Margin</th><th>Fair ${esc(g.home)}</th></tr>
      ${m.books.map((b) => {
        const ih = 1 / b.home_dec, ia = 1 / b.away_dec;
        return `<tr><td>${esc(b.book)}</td><td>${b.away_dec.toFixed(2)}</td><td>${b.home_dec.toFixed(2)}</td><td>${pct(ih + ia - 1)}</td><td>${pct(ih / (ih + ia))}</td></tr>`;
      }).join("")}</table>
      ${m.ignored_books?.length ? `<p class="note">Ignored as likely bad data (far from the other books): ${m.ignored_books.map(esc).join(", ")}</p>` : ""}`;
  const sides = m.sides ? `<table class="data" style="margin-bottom:16px"><tr><th>Side</th><th>Oddity</th><th>Market</th><th>Edge</th><th>Best price</th><th>EV</th></tr>
      ${["away", "home"].map((k) => { const x = m.sides[k];
        return `<tr><td>${esc(g[k])}</td><td>${pct(x.p)}</td><td>${pct(x.fair)}</td><td class="${x.edge > 0 ? "pos" : "neg"}">${signed(x.edge)}</td>
          <td>${x.dec.toFixed(2)} <small>${esc(x.book)}</small></td><td class="${x.ev > 0 ? "pos" : "neg"}">${signed(x.ev)}</td></tr>`; }).join("")}</table>` : "";
  return `<div class="card"><h3>Oddity vs the market</h3>${sides}${priceHistory(d.odds_history, it.p_home, g)}${books}</div>`;
}

// Line movement: the market's fair home probability at each snapshot, against Oddity's number.
function priceHistory(rows, p, g) {
  const by = new Map();
  for (const r of rows) {
    const k = r.captured_at.slice(0, 16), ih = 1 / r.home_dec, ia = 1 / r.away_dec;
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(ih / (ih + ia));
  }
  const pts_ = [...by].map(([k, v]) => [new Date(k + "Z").getTime(), v.reduce((a, b) => a + b, 0) / v.length]);
  if (pts_.length < 2) return "";
  const W = 560, H = 160, L = 40, R = 12, T = 12, B = 34;
  const t0 = pts_[0][0], t1 = pts_.at(-1)[0];
  const vals = [...pts_.map((x) => x[1]), p], lo = Math.max(0, Math.min(...vals) - 0.03), hi = Math.min(1, Math.max(...vals) + 0.03);
  const x = (t) => L + ((t - t0) / (t1 - t0 || 1)) * (W - L - R), y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const mono = `font-family="Geist Mono, monospace" font-size="11" fill="#8a8a92"`;
  const ticks = [lo, (lo + hi) / 2, hi];
  return `<div class="hist" style="margin-bottom:16px"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Market fair probability for ${esc(g.home)} over time, from ${pct(pts_[0][1])} to ${pct(pts_.at(-1)[1])}">
    ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="rgba(237,237,239,0.06)"/><text x="${L - 8}" y="${y(t) + 4}" ${mono} text-anchor="end">${Math.round(t * 100)}%</text>`).join("")}
    <line x1="${L}" x2="${W - R}" y1="${y(p)}" y2="${y(p)}" stroke="#ff7a33" stroke-width="1.5" stroke-dasharray="4 4"/>
    <polyline points="${pts_.map(([t, v]) => `${x(t).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}" fill="none" stroke="#ededef" stroke-width="1.5" stroke-linejoin="round"/>
    <circle cx="${x(t1)}" cy="${y(pts_.at(-1)[1])}" r="3" fill="#ededef"/>
    <text x="${L}" y="${H - 6}" ${mono}>${shortDate(new Date(t0).toISOString())}</text><text x="${W - R}" y="${H - 6}" ${mono} text-anchor="end">${ago(new Date(t1).toISOString())}</text>
  </svg><div class="k"><span><i></i>Market fair ${esc(g.home)}</span><span><i class="o"></i>Oddity ${pct(p)}</span><span>${pts_.length} snapshots</span></div></div>`;
}

function lineupCard(it) {
  const g = it.game;
  const rows = ["away", "home"].flatMap((side) => (it.lineup_notes?.[side] || []).map((n) =>
    `<tr><td>${esc(n.name)} <small>${esc(g[side])}</small></td><td>${pct(n.usual_availability, 0)}</td><td>${pct(n.plays, 0)}</td><td class="${n.impact < 0 ? "neg" : "pos"}">${pts(n.impact)}</td></tr>`)).join("");
  if (!rows) return "";
  return `<div class="card"><h3>Lineup changes</h3><table class="data"><tr><th>Player</th><th>Usually plays</th><th>Tonight</th><th>Impact</th></tr>${rows}</table>
    <p class="note">Impact is in Game Score points per game, from the injury report. It is already in Oddity's number.</p></div>`;
}

function tapeCard(s, A, H, ca, ch) {
  const unit = isNBA(s) ? "Points" : "Goals", dp = isNBA(s) ? 1 : 2;
  const winp = (r) => (r[0] + r[1] ? r[0] / (r[0] + r[1]) : 0);
  const rows = [
    ["Record", rec(A.record), rec(H.record), winp(A.record), winp(H.record), 1],
    ["Road / home", rec(A.away_record), rec(H.home_record), winp(A.away_record), winp(H.home_record), 1],
    ["Last 10", rec(A.last10_record), rec(H.last10_record), winp(A.last10_record), winp(H.last10_record), 1],
    [`${unit} for`, A.ppg.toFixed(dp), H.ppg.toFixed(dp), A.ppg, H.ppg, 1],
    [`${unit} against`, A.opp_ppg.toFixed(dp), H.opp_ppg.toFixed(dp), A.opp_ppg, H.opp_ppg, -1],
    ["Avg margin", pts(A.margin), pts(H.margin), A.margin, H.margin, 1],
    ["Elo", A.elo?.toFixed(0) ?? "–", H.elo?.toFixed(0) ?? "–", A.elo ?? 0, H.elo ?? 0, 1],
    ["Elo rank", A.rank ? `#${A.rank}` : "–", H.rank ? `#${H.rank}` : "–", A.rank ?? 99, H.rank ?? 99, -1],
    ["Streak", A.streak, H.streak, null, null, 0],
  ];
  const body = rows.map(([label, av, hv, a, h, dir]) => {
    let wa = 0, wh = 0, ba = false, bh = false;
    if (dir) {
      const lo = Math.min(a, h), hi = Math.max(a, h), span = hi - lo || 1;
      // Bars show the gap, not the absolute size: the leader fills more, the trailer less.
      const share = (v) => 35 + 65 * (dir > 0 ? (v - lo) / span : (hi - v) / span);
      wa = a === h ? 60 : share(a); wh = a === h ? 60 : share(h);
      ba = dir > 0 ? a > h : a < h; bh = dir > 0 ? h > a : h < a;
    }
    const v = (k, val, w, better, c) => `<span class="v ${k} ${better ? "better" : ""}" style="--tc:${c}">${val}${dir ? `<span class="bar"><i style="width:0" data-w="${w.toFixed(0)}%"></i></span>` : ""}</span>`;
    return `<div class="tape-row">${v("away", av, wa, ba, ca)}<span class="lbl">${label}</span>${v("home", hv, wh, bh, ch)}</div>`;
  }).join("");
  return `<div class="card"><h3>Tale of the tape <small>this season</small></h3>
    <div class="tape-head"><span class="side">${mark(s, A.team)}${esc(nick(s, A.team))}</span><span class="side home">${esc(nick(s, H.team))}${mark(s, H.team)}</span></div>
    <div class="tape">${body}</div></div>`;
}

function h2hCard(d) {
  const s = d.sport, g = d.game;
  if (!d.h2h.length) return `<div class="card"><h3>Head to head</h3><p class="empty">These teams haven't met in the seasons Oddity has loaded.</p></div>`;
  const wins = { [g.home]: 0, [g.away]: 0 };
  for (const x of d.h2h) wins[x.home_score > x.away_score ? x.home : x.away] = (wins[x.home_score > x.away_score ? x.home : x.away] || 0) + 1;
  const lead = wins[g.home] === wins[g.away] ? "Even" : `${esc(wins[g.home] > wins[g.away] ? g.home : g.away)} leads`;
  return `<div class="card"><h3>Head to head <small>last ${d.h2h.length} meetings</small></h3>
    <div class="h2h-sum"><span>${mark(s, g.away)} <b>${wins[g.away] || 0}</b></span><span>${lead}</span><span><b>${wins[g.home] || 0}</b> ${mark(s, g.home)}</span></div>
    <ul class="games h2h">${d.h2h.map((x) => {
      const hw = x.home_score > x.away_score, w = hw ? x.home : x.away;
      return `<li><a href="#game/${x.game_id}"><span class="d">${new Date(x.start_time).toLocaleDateString([], { month: "short" })} ’${String(new Date(x.start_time).getFullYear()).slice(2)}</span>${mark(s, w)}
        <span class="vs"><b>${esc(w)}</b> won ${hw ? "at home" : "on the road"}</span><span class="r">${esc(x.away)} ${x.away_score}–${x.home_score} ${esc(x.home)}</span></a></li>`;
    }).join("")}</ul></div>`;
}

function researchCard(d) {
  const runs = d.research_runs || [];
  return `<div class="card"><h3>Research</h3>
    ${runs.length ? `<ul class="games">${runs.map((r) => `<li><a href="#research" data-run="${r.run_id}"><span class="d">${shortDate(r.created_at)}</span><span></span>
        <span class="vs">Research memo</span><span class="r">${esc(r.status)}</span></a></li>`).join("")}</ul>`
      : `<p class="empty">No research on this game yet. Agents read the injury report, news and betting coverage, then argue against the lean.</p>`}
    <div class="actions"><button class="btn research-this">Run research</button></div></div>`;
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-run]");
  if (a) { e.preventDefault(); location.hash = "research"; setTimeout(() => pollRun(a.dataset.run), 0); }
});

// NBA: the final margin is roughly normal around the expected margin.
function marginPanel(sm, m, g) {
  const mu = sm.margin, sd = sm.margin_sd, spread = m.lines?.spread, total = m.lines?.total;
  const rows = Object.entries(sm.spreads).map(([sp, p]) => {
    const v = Number(sp);
    return `<tr><td>${esc(g.home)} ${line(v)} <small>${v < 0 ? `wins by ${Math.ceil(-v)}+` : `loses by ${Math.floor(v)} or less`}</small></td><td>${pct(p)}</td></tr>`;
  }).join("");
  const totals = Object.entries(sm.over).map(([t, p]) => `<tr><td>Over ${t}</td><td>${pct(p)}</td></tr>`).join("");
  const posted = [];
  if (spread != null) posted.push(`<tr class="best"><td>${esc(g.home)} ${line(spread)} <small>posted spread</small></td><td>${pct(phi((mu + spread) / sd))}</td></tr>`);
  if (total != null && sm.total != null) posted.push(`<tr class="best"><td>Over ${total} <small>posted total</small></td><td>${pct(1 - phi((total - sm.total) / sm.total_sd))}</td></tr>`);
  return `
    <div class="card">
      <h3>Final margin <small>Expected ${esc(g.away)} ${sm.exp_away.toFixed(1)}, ${esc(g.home)} ${sm.exp_home.toFixed(1)}</small></h3>
      <div class="curve">${marginCurve(mu, sd, spread, g)}</div>
      <p class="note">Likely final margins. Oddity's fair line is ${esc(g.home)} ${line(sm.fair_spread)}${spread != null ? `, the books have ${line(spread)}` : ""}.
        The shaded side covers the ${spread != null ? "posted" : "fair"} spread.</p>
      <table class="data" style="margin-top:16px"><tr><th>Market</th><th>Oddity</th></tr>${posted.join("") || `<tr><td colspan="2" class="empty-row" style="padding:12px">No posted spread or total yet</td></tr>`}</table>
      <details class="more"><summary>${ICON.right}All alternate lines</summary>
        <table class="data"><tr><th>Market</th><th>Oddity</th></tr>${rows}${totals}</table></details>
    </div>`;
}

function marginCurve(mu, sd, spread, g) {
  const W = 560, H = 180, L = 12, R = 12, T = 16, B = 32, span = 30;
  const x = (v) => L + ((v + span) / (2 * span)) * (W - L - R);
  const pdf = (v) => Math.exp(-0.5 * ((v - mu) / sd) ** 2);
  const y = (v) => H - B - pdf(v) * (H - T - B);
  const p_ = [];
  for (let v = -span; v <= span; v += 0.5) p_.push([x(v), y(v)]);
  const cut = spread != null ? -spread : Math.round(mu * 2) / 2;  // home must win by more than this
  const cover = p_.filter(([px]) => px >= x(cut));
  const area = `M${x(cut)},${H - B} ` + cover.map(([a, b]) => `L${a},${b}`).join(" ") + ` L${x(span)},${H - B} Z`;
  const mono = `font-size="11" font-family="Geist Mono, monospace" fill="#8a8a92"`;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Distribution of the final margin, centred on ${esc(g.home)} ${line(-mu)}">
    <path d="${area}" fill="rgba(255,122,51,0.1)"/>
    <path d="M${p_.map(([a, b]) => `${a},${b}`).join(" L")}" fill="none" stroke="#ededef" stroke-width="1.5"/>
    <line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="rgba(237,237,239,0.14)"/>
    <line x1="${x(0)}" x2="${x(0)}" y1="${T}" y2="${H - B}" stroke="rgba(237,237,239,0.14)" stroke-dasharray="3 3"/>
    <line x1="${x(mu)}" x2="${x(mu)}" y1="${y(mu)}" y2="${H - B}" stroke="#ff7a33" stroke-width="2"/>
    ${spread != null ? `<line x1="${x(cut)}" x2="${x(cut)}" y1="${T}" y2="${H - B}" stroke="#ededef" stroke-width="1.5"/>` : ""}
    ${[-20, -10, 0, 10, 20].map((t) => `<text x="${x(t)}" y="${H - B + 18}" ${mono} text-anchor="middle">${t === 0 ? "tie" : t > 0 ? `${esc(g.home)} +${t}` : `${esc(g.away)} +${-t}`}</text>`).join("")}
  </svg>`;
}

// NHL: Poisson grid of regulation scores.
function poissonPanel(sm, g) {
  const grid = sm.grid, max = Math.max(...grid.flat());
  let cells = `<span class="ax">${esc(g.home)}</span>` + grid[0].map((_, j) => `<span class="ax">${j}</span>`).join("");
  grid.forEach((row, i) => {
    cells += `<span class="ax">${i}</span>` + row.map((p, j) => {
      const a = p / max, rgb = i > j ? "255,122,51" : i < j ? "237,237,239" : "138,138,146";
      return `<span style="background:rgba(${rgb},${(0.04 + a * (i === j ? 0.3 : i > j ? 0.55 : 0.3)).toFixed(2)})" title="${esc(g.home)} ${i}, ${esc(g.away)} ${j}: ${pct(p)}">${(p * 100).toFixed(0)}</span>`;
    }).join("");
  });
  return `
    <div class="card">
      <h3>Regulation scores <small>Expected ${esc(g.away)} ${sm.exp_away.toFixed(2)}, ${esc(g.home)} ${sm.exp_home.toFixed(2)}</small></h3>
      <div class="grid-wrap" style="grid-template-columns:repeat(${grid.length + 1},minmax(0,1fr))">${cells}</div>
      <p class="note">Chance (%) of each regulation score. Rows are ${esc(g.home)} goals, columns ${esc(g.away)} goals.
        Orange cells are ${esc(g.home)} wins, light cells ${esc(g.away)} wins, grey go to overtime.</p>
      <table class="data" style="margin-top:16px"><tr><th>Market</th><th>Oddity</th></tr>
        <tr><td>${esc(g.home)} wins in regulation</td><td>${pct(sm.reg_home)}</td></tr>
        <tr><td>Tied after 60 minutes</td><td>${pct(sm.reg_tie)}</td></tr>
        <tr><td>${esc(g.home)} −1.5</td><td>${pct(sm.spreads["-1.5"])}</td></tr>
        <tr><td>${esc(g.home)} +1.5</td><td>${pct(sm.spreads["+1.5"])}</td></tr>
        ${Object.entries(sm.over).map(([t, p]) => `<tr><td>Over ${t} goals</td><td>${pct(p)}</td></tr>`).join("")}</table>
    </div>`;
}

// ---------------------------------------------------------------- team page
async function loadTeam({ sport, abbr }) {
  const box = $("#team-page");
  box.innerHTML = `<div class="team-hero"><span class="skeleton" style="width:88px;height:88px;border-radius:50%"></span><div style="flex:1"><span class="skeleton" style="width:40%;height:28px;margin-bottom:10px"></span><span class="skeleton" style="width:30%"></span></div></div>`;
  let P;
  try { [P] = await Promise.all([api(`/api/team?sport=${sport}&abbr=${encodeURIComponent(abbr)}`), ensureTeams(sport)]); }
  catch (e) { box.innerHTML = `<p class="warning">${esc(e.message)}</p>`; return; }
  if (state.view !== "team") return;
  const c = visible(P.brand), unit = isNBA(sport) ? "Points" : "Goals", dp = isNBA(sport) ? "d1" : "d2";
  const winp = P.games ? P.record[0] / P.games : null;
  box.innerHTML = `<nav class="crumbs" aria-label="Breadcrumb"><a href="#">Search</a>${ICON.right}<span>${esc(P.name)}</span></nav>
    <section class="team-hero" style="--tc:${c}">${mark(sport, P.team, "xl")}
      <div><h1>${esc(P.name)}</h1><p><span>${sportInfo(sport).name}, ${P.rank ? `Elo #${P.rank} of ${P.teams_ranked}` : "not yet rated"}</span>${form(P.last10.slice(0, 10).reverse())}</p></div>
      <div class="actions"><button class="btn" id="compare">Compare with another team</button></div>
    </section>
    <dl class="figures">
      <div><dt>Record</dt><dd>${C(P.record[0])}–${C(P.record[1])}</dd><small>${winp == null ? "no games yet" : `${pct(winp, 1)} this season, ${esc(P.streak)}`}</small></div>
      <div><dt>Home and road</dt><dd>${rec(P.home_record)}</dd><small>${rec(P.away_record)} on the road</small></div>
      <div><dt>${unit} per game</dt><dd>${C(P.ppg, dp)}</dd><small>${P.opp_ppg.toFixed(dp === "d1" ? 1 : 2)} allowed, ${pts(P.margin)} margin</small></div>
      <div><dt>Elo rating</dt><dd class="accent">${C(P.elo, "d1")}</dd><small>1500 is league average</small></div>
    </dl>
    <div class="split">
      <div class="card"><h3>Next games</h3>${P.next.length ? `<ul class="games">${P.next.map((g) => {
        const home = g.home === P.team, opp = home ? g.away : g.home;
        return `<li><a href="#game/${g.game_id}"><span class="d">${shortDate(g.start_time)}</span>${mark(sport, opp)}<span class="vs">${home ? "vs" : "at"} <b>${esc(team(sport, opp).name)}</b></span><span class="r">${clock(g.start_time)}</span></a></li>`;
      }).join("")}</ul>` : `<p class="empty">Nothing scheduled</p>`}</div>
      <div class="card"><h3>Last 10 games <small>${rec(P.last10_record)}</small></h3>${gameList(sport, P.last10, P.team)}</div>
    </div>`;
  $("#compare").addEventListener("click", () => { location.hash = ""; setTimeout(() => { q.value = `${nick(sport, P.team)} vs `; q.focus(); }, 50); });
  animate(box);
}

// ---------------------------------------------------------------- board
async function loadBoard() {
  $("#board-title").textContent = `${sportInfo().name} board`;
  $("#spotlight").hidden = true;
  $("#board-figures").innerHTML = ["Games", "With prices", "Value picks", "Largest gap"]
    .map((l) => `<div><dt>${l}</dt><dd><span class="skeleton" style="width:48px;height:28px"></span></dd></div>`).join("");
  $("#board").innerHTML = `<ol class="board">${Array.from({ length: 4 }, () => `<li><div class="game-row">
      <span class="skeleton" style="width:48px"></span><span class="skeleton" style="width:70%"></span>
      <span class="skeleton" style="height:28px"></span><span class="skeleton" style="width:60%"></span><span></span></div></li>`).join("")}</ol>`;
  try {
    const [items] = await Promise.all([api(`/api/slate?sport=${state.sport}&days=2`), ensureTeams(state.sport)]);
    state.items = items;
    boardFigures(items);
    spotlight(items);
    renderBoard();
    animate($("#view-board"));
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
    fig("Games", C(items.length), "in the next two days"),
    fig("With prices", C(priced.length), priced.length < items.length ? `${items.length - priced.length} waiting on the books` : "every game is priced"),
    fig("Value picks", C(clean.length), picks.length ? `${picks.length - clean.length} more flagged for research${clean.length ? `, ${money(stake)} staked` : ""}` : "nothing clears the bar", clean.length ? "accent" : ""),
    fig("Largest gap", big == null ? "–" : C(big, "spct"), "Oddity vs the market"),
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
      <h2>${mark(it.sport, g[side], "lg")}${esc(name)}</h2>
      <p class="sub">${esc(it.away_name)} at ${esc(it.home_name)}, ${when(g.start_time)}</p>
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
        <a class="btn" href="#game/${g.game_id}">Open matchup</a>
        <button class="btn btn-primary" data-research="${g.game_id}">Research</button>
      </div>
    </aside>`;
  $("[data-research]", box).addEventListener("click", () => startResearch({ game_id: g.game_id, sport: state.sport }));
}

function gameRow(it) {
  const g = it.game, s = it.sport;
  return `<li><a class="game-row" href="#game/${g.game_id}">
      <span class="time"><b>${clock(g.start_time)}</b>${state.sort === "edge" ? shortDate(g.start_time) : ""}</span>
      <span class="teams">
        <span class="team">${mark(s, g.away)}<span class="abbr">${esc(g.away)}</span><span class="nm">${esc(it.away_name)}</span></span>
        <span class="team">${mark(s, g.home)}<span class="abbr">${esc(g.home)}</span><span class="nm">${esc(it.home_name)}</span></span>
      </span>
      <span>${strip(it)}</span>
      <span class="verdict">${verdict(it)}</span>
      ${ICON.right}
      ${lineupLine(it)}
    </a></li>`;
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
      `<h2 class="day">${label}<small>${date}${date ? ", " : ""}${rows.length} ${rows.length === 1 ? "game" : "games"}</small></h2>
       <ol class="board">${rows.map(gameRow).join("")}</ol>`).join("");
  }
}

segmented($('[aria-label="Show"]'), (b) => { state.filter = b.dataset.filter; renderBoard(); });
segmented($('[aria-label="Sort by"]'), (b) => { state.sort = b.dataset.sort; renderBoard(); });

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
  const out = []; let open = false;
  for (const ln of text.split("\n")) {
    const h = ln.match(/^(#{1,3})\s+(.*)/), li = ln.match(/^\s*[-*]\s+(.*)/);
    if (!li && open) { out.push("</ul>"); open = false; }
    if (h) out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`);
    else if (li) { if (!open) { out.push("<ul>"); open = true; } out.push(`<li>${inline(li[1])}</li>`); }
    else if (ln.trim()) out.push(`<p>${inline(ln)}</p>`);
  }
  if (open) out.push("</ul>");
  return out.join("");
}

async function loadResearch() {
  loadRuns();
  if ($("#report").dataset.run) return;
  if (!state.items.length || state.items[0]?.sport !== state.sport) {
    state.items = await api(`/api/slate?sport=${state.sport}&days=2`).catch(() => []);
  }
  await ensureTeams(state.sport);
  const picks = [...state.items].sort((a, b) => bestEdge(b) - bestEdge(a)).slice(0, 4);
  $("#report").innerHTML = `<div class="start">
      <h2>Start with tonight's biggest gaps</h2>
      <p>Where Oddity and the market disagree most is where research pays off.</p>
      ${picks.length ? `<div class="suggestions">${picks.map((it) =>
        `<button class="chip" data-game="${it.game.game_id}">${mark(it.sport, it.game.away)}${esc(it.game.away)} <span class="vs">at</span> ${mark(it.sport, it.game.home)}${esc(it.game.home)}${it.market.fair_home != null ? ` <span class="num">${signed(bestEdge(it), 0)}</span>` : ""}</button>`).join("")}</div>`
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
  $("#report").dataset.run = "pending";
  $("#report").innerHTML = `<div class="start"><h2>Starting research</h2><ul class="steps"><li><span class="ring"></span>Finding the game and the model's numbers</li></ul></div>`;
  if (location.hash !== "#research") location.hash = "research"; else show("research");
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
  const text = $("#research-q").value.trim();
  if (!text) { $("#research-q").focus(); return; }
  startResearch({ query: text, sport: state.sport });
});

async function loadRuns() {
  try {
    const runs = await api("/api/research");
    const label = { done: "done", unavailable: "data only", error: "stopped", running: "running" };
    $("#runs").innerHTML = runs.length ? runs.map((r) => `<li><button data-id="${r.run_id}" aria-current="${String(Number($("#report").dataset.run) === r.run_id)}">${esc(r.query)}
        <small>${esc((r.sport || "").toUpperCase())}, ${shortDate(r.created_at)}, ${esc(label[r.status] || r.status)}</small></button></li>`).join("")
      : `<li class="empty">No research yet</li>`;
    $$("#runs button").forEach((b) => b.addEventListener("click", () => pollRun(b.dataset.id)));
  } catch (e) { $("#runs").innerHTML = `<li class="empty">${esc(e.message)}</li>`; }
}

// ---------------------------------------------------------------- models
const MODEL_NAMES = (k = state.sport) => ({ baseline: "Baseline (home rate)", elo: "Elo ratings", score: isNBA(k) ? "Points margin" : "Poisson goals",
  logistic: "Logistic regression", ensemble: "Ensemble" });
const FEATURE_NAMES = { intercept: "Baseline (intercept)", elo_diff: "Elo gap, home court included", rating_diff: "Scoring-rate gap",
  rest_diff: "Rest gap", b2b_home: "Home on a back-to-back", b2b_away: "Away on a back-to-back", dense_home: "Home: 3 games in 4 nights",
  dense_away: "Away: 3 games in 4 nights", road_trip_away: "Away road-trip length", form_diff: "Recent form gap", neutral: "Neutral site",
  avail_diff: "Lineup availability gap" };

async function loadModels() {
  const s = state.sport;
  let bt, st, ratings;
  try {
    [bt, st, ratings] = await Promise.all([api(`/api/backtest?sport=${s}`), api("/api/status"), api(`/api/ratings?sport=${s}`).catch(() => []), ensureTeams(s)]);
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
    fig("Winners picked", C(ens.accuracy, "pct1"), `vs ${pct(base.accuracy)} always picking home`, "accent"),
    fig("Log loss", C(ens.log_loss, "d4"), `coin flip 0.6931, baseline ${base.log_loss.toFixed(4)}`),
    fig("Games tested", C(bt.n_games), "never seen during training"),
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
    ratings.map((r, i) => `<tr><td><a class="tm link" href="#team/${s}/${r.team}"><span class="num" style="color:var(--muted);width:20px">${i + 1}</span>${mark(s, r.team)}${esc(r.name)}</a></td><td>${r.elo.toFixed(0)}</td>
      <td>${r.gf.toFixed(dp)}</td><td>${r.ga.toFixed(dp)}</td><td>${esc(r.form)}</td></tr>`).join("");
  animate($("#view-models"));
}

function calibrationChart(bins) {
  const W = 640, H = 320, L = 48, R = 16, T = 16, B = 40;
  const lo = Math.max(0, Math.floor(Math.min(...bins.map((b) => Math.min(b.predicted, b.actual))) * 10) / 10);
  const hi = Math.min(1, Math.ceil(Math.max(...bins.map((b) => Math.max(b.predicted, b.actual))) * 10) / 10);
  const x = (v) => L + ((v - lo) / (hi - lo)) * (W - L - R), y = (v) => H - B - ((v - lo) / (hi - lo)) * (H - T - B);
  const maxN = Math.max(...bins.map((b) => b.n));
  const ticks = []; for (let t = lo; t <= hi + 1e-9; t += 0.1) ticks.push(Math.round(t * 10) / 10);
  const mono = `font-family="Geist Mono, monospace" font-size="11" fill="#8a8a92"`;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Calibration: predicted versus actual home win rate">
    ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="rgba(237,237,239,0.06)"/>
      <text x="${x(t)}" y="${H - B + 18}" ${mono} text-anchor="middle">${Math.round(t * 100)}%</text>
      <text x="${L - 8}" y="${y(t) + 4}" ${mono} text-anchor="end">${Math.round(t * 100)}%</text>`).join("")}
    <line x1="${x(lo)}" y1="${y(lo)}" x2="${x(hi)}" y2="${y(hi)}" stroke="#8a8a92" stroke-dasharray="4 4"/>
    ${bins.map((b) => `<circle cx="${x(b.predicted)}" cy="${y(Math.min(Math.max(b.actual, lo), hi))}" r="${3 + 7 * Math.sqrt(b.n / maxN)}" fill="#ff7a33" fill-opacity="0.85" stroke="#18181a" stroke-width="1.5">
      <title>Predicted ${pct(b.predicted)}, actual ${pct(b.actual)} (${b.n} games)</title></circle>`).join("")}
    <text x="${(W + L - R) / 2}" y="${H - 6}" font-size="12" text-anchor="middle" fill="#a3a3a9">Predicted home win</text>
  </svg>`;
}

$("#train-btn").addEventListener("click", (e) => busy(e.currentTarget, "Training", async () => {
  const r = await api(`/api/train?sport=${state.sport}`, { method: "POST" });
  await loadModels();
  toast(`Trained ${r.version}`);
}));

// ---------------------------------------------------------------- journal
async function loadJournal() {
  let j, mine;
  try { [j, mine] = await Promise.all([api(`/api/journal?sport=${state.sport}`), api(`/api/bets?sport=${state.sport}`), ensureTeams(state.sport)]); }
  catch (e) { toast(e.message, "error"); return; }
  state.mybets = mine.rows;
  renderMine(mine);
  const p = j.paper, mm = j.model_vs_market, s = state.sport;
  const fig = (label, value, note, cls = "") => `<div><dt>${label}</dt><dd class="${cls}">${value}</dd><small>${note}</small></div>`;
  $("#perf").innerHTML = [
    fig("Predictions", C(j.predictions), `${j.settled} settled`),
    fig("Paper profit", p.bets ? C(p.pnl, "money") : "–", p.bets ? `${p.bets} bets, ${signed(p.roi)} on stake` : "no bets settled yet", p.pnl > 0 ? "accent" : ""),
    fig("Closing line value", p.avg_clv == null ? "–" : C(p.avg_clv, "spct"), "average vs the closing price", p.avg_clv > 0 ? "accent" : ""),
    fig("Log loss", mm.n ? C(mm.model_log_loss, "d4") : "–", mm.n ? `market ${mm.market_log_loss} on the same ${mm.n} games` : "needs settled games with prices"),
  ].join("");
  const result = (r) => {
    if (r.home_won == null) return `<span class="pill">pending</span>`;
    const score = `${r.away_score}–${r.home_score}${r.last_period && r.last_period !== "REG" ? " " + esc(r.last_period) : ""}`;
    if (!r.pick) return score;
    const won = (r.pick === "home") === Boolean(r.home_won);
    return `${score} <span class="pill ${won ? "win" : "loss"}">${won ? "won" : "lost"}</span>`;
  };
  $("#journal").innerHTML = `<tr><th>Game</th><th>Predicted</th><th>Oddity home</th><th>Market</th><th>Pick</th><th>Result</th><th>P/L</th><th>CLV</th></tr>` +
    (j.rows.length ? j.rows.map((r) => `<tr><td><a class="tm link" href="#game/${r.game_id}">${mark(s, r.away)}${mark(s, r.home)}${esc(r.away)} at ${esc(r.home)}</a> <small>${shortDate(r.start_time)}</small></td>
      <td>${new Date(r.made_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</td>
      <td>${pct(r.p_home)}</td><td>${pct(r.fair_home)}</td>
      <td>${r.pick ? `${esc(r.pick === "home" ? r.home : r.away)} at ${r.pick_dec.toFixed(2)}` : "–"}</td>
      <td>${result(r)}</td>
      <td class="${r.pnl > 0 ? "pos" : r.pnl < 0 ? "neg" : ""}">${r.pnl == null ? "–" : money(r.pnl)}</td>
      <td class="${r.clv > 0 ? "pos" : r.clv < 0 ? "neg" : ""}">${r.clv == null ? "–" : signed(r.clv)}</td></tr>`).join("")
      : `<tr><td colspan="8" class="empty-row">No predictions yet. Leave the server running and every game is journaled before tip-off.</td></tr>`);
  animate($("#view-journal"));
}

function renderMine({ rows, summary: m }) {
  const s = state.sport;
  const fig = (label, value, note, cls = "") => `<div><dt>${label}</dt><dd class="${cls}">${value}</dd><small>${note}</small></div>`;
  $("#mine-figures").innerHTML = [
    fig("Bets", C(m.bets), m.bets ? `${m.settled} settled, ${m.pending} pending` : "log one from any matchup"),
    fig("Record", m.settled ? `${m.wins}–${m.settled - m.wins}` : "–", m.settled ? `${pct(m.wins / m.settled, 0)} hit rate` : "no results yet"),
    fig("Paper profit", m.settled ? C(m.pnl, "money") : "–", m.staked ? `${signed(m.roi)} on ${money(m.staked)} staked` : "nothing settled yet", m.pnl > 0 ? "accent" : ""),
    fig("Closing line value", m.avg_clv == null ? "–" : C(m.avg_clv, "spct"), "average vs the closing price", m.avg_clv > 0 ? "accent" : ""),
  ].join("");
  $("#mine-note").textContent = m.late ? `${m.late} logged after tip-off, not counted` : "";
  const res = (b) => {
    const score = b.home_score != null ? `${b.away_score}–${b.home_score} ` : "";
    return b.status === "pending" ? `<span class="pill">pending</span>` : `${score}<span class="pill ${b.status === "won" ? "win" : "loss"}">${b.status}</span>`;
  };
  $("#mine").innerHTML = `<tr><th>Game</th><th>Bet</th><th>Stake</th><th>Result</th><th>P/L</th><th>CLV</th><th>Note</th><th><span class="sr-only">Edit</span></th></tr>` +
    (rows.length ? rows.map((b) => `<tr><td><a class="tm link" href="#game/${b.game_id}">${esc(b.away)} at ${esc(b.home)}</a> <small>${shortDate(b.start_time)}</small></td>
      <td><span class="bet">${mark(s, b[b.side])}${esc(b[b.side])} at ${b.price.toFixed(2)}</span>${b.late ? ` <span class="tag">after tip-off</span>` : ""}</td>
      <td>${money(b.stake)}</td><td>${res(b)}</td>
      <td class="${b.pnl > 0 ? "pos" : b.pnl < 0 ? "neg" : ""}">${b.pnl == null ? "–" : money(b.pnl)}</td>
      <td class="${b.clv > 0 ? "pos" : b.clv < 0 ? "neg" : ""}">${b.clv == null ? "–" : signed(b.clv)}</td>
      <td class="note-cell">${esc(b.note) || `<small>–</small>`}</td>
      <td><button class="icon-btn" data-edit-bet="${b.id}" aria-label="Edit bet: ${esc(b[b.side])} at ${b.price.toFixed(2)}">${ICON.edit}</button></td></tr>`).join("")
      : `<tr><td colspan="8" class="empty-row">No bets yet. Open any matchup and choose Log a paper bet, or use Log a bet above.</td></tr>`);
}

// ---------------------------------------------------------------- the bet dialog
const dlg = $("#bet-dialog");
const bet = { mode: "new", id: null, game: null, side: "home", prediction: null, games: [] };
const toDecimal = (v) => {
  const x = Number(String(v).trim().replace(/^\+/, ""));
  if (!Number.isFinite(x)) return null;
  if (Math.abs(x) >= 100) return 1 + (x > 0 ? x / 100 : 100 / -x);
  return x > 1 ? x : null;
};

function renderSides() {
  const g = bet.game, s = g.sport;
  $("#bet-side").innerHTML = ["away", "home"].map((k) =>
    `<button type="button" role="radio" aria-checked="${bet.side === k}" data-side="${k}">${mark(s, g[k])}${esc(g[k])} <small>${k}</small></button>`).join("");
  $$("#bet-side button").forEach((b) => b.addEventListener("click", () => {
    bet.side = b.dataset.side;
    $$("#bet-side button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    if (bet.mode === "new") prefillPrice();
    hint();
  }));
  $("#bet-sub").textContent = `${g.away_name || g.away} at ${g.home_name || g.home}${g.start_time ? `, ${when(g.start_time)}` : ""}`;
}

function prefillPrice() {
  const side = bet.prediction?.market?.sides?.[bet.side];
  $("#bet-price").value = side ? side.dec.toFixed(2) : "";
}

function hint() {
  const dec = toDecimal($("#bet-price").value), stake = Number($("#bet-stake").value);
  const p = bet.prediction ? (bet.side === "home" ? bet.prediction.p_home : 1 - bet.prediction.p_home) : null;
  if (!dec || !(stake > 0)) { $("#bet-hint").textContent = ""; return; }
  let text = `Pays <b>${money(stake * dec)}</b>, a profit of ${money(stake * (dec - 1))}.`;
  if (p != null) text += ` Oddity gives ${esc(bet.game[bet.side])} ${pct(p)}, so the expected value at this price is <b class="${p * dec - 1 > 0 ? "pos" : "neg"}">${signed(p * dec - 1)}</b>.`;
  $("#bet-hint").innerHTML = text;
}

async function openBet({ game = null, prediction = null, existing = null } = {}) {
  $("#bet-error").hidden = true;
  $$("#bet-form [aria-invalid]").forEach((x) => x.removeAttribute("aria-invalid"));
  bet.mode = existing ? "edit" : "new";
  bet.id = existing?.id ?? null;
  $("#bet-title").textContent = existing ? "Edit paper bet" : "Log a paper bet";
  $("#bet-delete").hidden = !existing;
  $("#bet-save span").textContent = existing ? "Save changes" : "Save bet";
  if (existing) {
    const s = existing.sport;
    await ensureTeams(s);
    bet.game = { game_id: existing.game_id, sport: s, home: existing.home, away: existing.away, start_time: existing.start_time,
                 home_name: team(s, existing.home).name, away_name: team(s, existing.away).name };
    bet.prediction = state.dossier?.game?.game_id === existing.game_id ? state.dossier.prediction : null;
    bet.side = existing.side;
    $("#bet-price").value = existing.price.toFixed(2);
    $("#bet-stake").value = existing.stake;
    $("#bet-note").value = existing.note || "";
    $("#bet-game-field").hidden = true;
  } else if (game) {
    bet.game = game; bet.prediction = prediction;
    bet.side = prediction?.market?.pick || (prediction && prediction.p_home < 0.5 ? "away" : "home");
    $("#bet-game-field").hidden = true;
    prefillPrice();
    $("#bet-stake").value = Math.round(prediction?.market?.stake || 10);
    $("#bet-note").value = "";
  } else {
    // From the journal: choose among the next few days of games.
    if (!state.home?.length || state.home[0].sport !== state.sport) state.home = await api(`/api/tonight?sport=${state.sport}`).catch(() => []);
    bet.games = state.home;
    if (!bet.games.length) { toast("No upcoming games to bet on. Open a matchup from search instead."); return; }
    $("#bet-game").innerHTML = bet.games.map((it, i) => `<option value="${i}">${esc(it.away_name)} at ${esc(it.home_name)}, ${when(it.game.start_time)}</option>`).join("");
    $("#bet-game-field").hidden = false;
    const pick = (i) => {
      const it = bet.games[i];
      bet.game = { ...it.game, sport: it.sport, home_name: it.home_name, away_name: it.away_name };
      bet.prediction = it;
      bet.side = it.market?.pick || (it.p_home < 0.5 ? "away" : "home");
      renderSides(); prefillPrice(); hint();
    };
    $("#bet-game").onchange = (e) => pick(Number(e.target.value));
    $("#bet-stake").value = 10; $("#bet-note").value = "";
    pick(0);
  }
  renderSides();
  hint();
  $("#bet-sub").hidden = !$("#bet-game-field").hidden;  // the picker already names the game
  dlg.showModal();
  $("#bet-price").focus();
}

["#bet-price", "#bet-stake"].forEach((id) => $(id).addEventListener("input", hint));
$("#bet-cancel").addEventListener("click", () => dlg.close());
dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });  // click outside to close

$("#bet-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const price = toDecimal($("#bet-price").value), stake = Number($("#bet-stake").value);
  const err = (msg, field) => { $("#bet-error").textContent = msg; $("#bet-error").hidden = false; field.setAttribute("aria-invalid", "true"); field.focus(); };
  $$("#bet-form [aria-invalid]").forEach((x) => x.removeAttribute("aria-invalid"));
  if (!price) return err("Enter odds above 1.00, like 1.91, or American odds like -110 or +150.", $("#bet-price"));
  if (!(stake > 0)) return err("Enter a stake above $0.", $("#bet-stake"));
  const body = { side: bet.side, price: Number(price.toFixed(4)), stake, note: $("#bet-note").value };
  await busy($("#bet-save"), "Saving", async () => {
    if (bet.mode === "edit") await api(`/api/bets/${bet.id}`, { method: "PATCH", body: JSON.stringify(body) });
    else await api("/api/bets", { method: "POST", body: JSON.stringify({ ...body, game_id: bet.game.game_id }) });
    dlg.close();
    toast(bet.mode === "edit" ? "Bet updated" : `Bet logged: ${bet.game[bet.side]} at ${price.toFixed(2)}`);
    refreshAfterBet();
  });
});

$("#bet-delete").addEventListener("click", async () => {
  if (!confirm("Delete this paper bet? This can't be undone.")) return;
  await busy($("#bet-delete"), "Deleting", async () => {
    await api(`/api/bets/${bet.id}`, { method: "DELETE" });
    dlg.close();
    toast("Bet deleted");
    refreshAfterBet();
  });
});

function refreshAfterBet() {
  if (state.view === "journal") loadJournal();
  else if (state.view === "game") route();
}

$("#log-bet-btn").addEventListener("click", () => openBet());
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-edit-bet]");
  if (!b) return;
  const id = Number(b.dataset.editBet);
  const existing = (state.mybets || []).find((x) => x.id === id) || (state.dossier?.my_bets || []).find((x) => x.id === id);
  if (existing) openBet({ existing });
});

// ---------------------------------------------------------------- start
(async () => {
  staticChrome();
  await loadStatus();
  setInterval(loadStatus, 60_000);
  syncPlaceholders();
  await ensureTeams(state.sport);
  route();
})();
