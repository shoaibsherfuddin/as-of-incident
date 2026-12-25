// @ts-check
import { drawTimeline } from "./timeline.js";

const $ = (id) => /** @type {any} */ (document.getElementById(id));
const main = /** @type {HTMLElement} */ (document.querySelector("main"));

/** What the page is showing. Rendering reads only from here. */
const state = { settings: null, at: 0, compare: false, selected: "", data: null };
let latest = 0;
let inFlight = new AbortController();

/** Build an element. Text always goes through textContent, so telemetry is never parsed as HTML. */
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

const iso = (ms) => new Date(ms).toISOString();

function clock(instant) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: state.settings.timezone, hour: "2-digit", minute: "2-digit", second: "2-digit",
  }).format(new Date(instant));
}

function dayOf(instant) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: state.settings.timezone, day: "numeric", month: "short",
  }).format(new Date(instant));
}

/** Clock time, with the date in front when it is not the case day. */
function when(instant) {
  const day = dayOf(instant);
  return day === dayOf(state.settings.start) ? clock(instant) : `${day} ${clock(instant)}`;
}

async function getJson(path, params, signal) {
  const response = await fetch(`${path}?${new URLSearchParams(params)}`, { signal });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error);
  return body;
}

/**
 * Move to a time. Each call supersedes the ones before it: an older reply that arrives late must
 * not be drawn, because it would show one moment's knowledge under another moment's clock.
 */
async function show(at) {
  const { start, end } = state.settings;
  state.at = Math.min(Math.max(at, start), end);
  const ticket = ++latest;
  inFlight.abort();
  inFlight = new AbortController();
  main.setAttribute("aria-busy", "true");
  $("scrubber").value = String((state.at - start) / 1000);
  $("scrubber").setAttribute("aria-valuetext", clock(state.at));

  try {
    const path = state.compare ? "/api/compare" : "/api/view";
    const body = await getJson(path, { at: iso(state.at) }, inFlight.signal);
    if (ticket !== latest) return;
    state.data = state.compare ? body : { as_of: body, hindsight: null };
    $("problem").hidden = true;
    render();
    history.replaceState(null, "", `#${clock(state.at)}`);
  } catch (error) {
    if (ticket !== latest) return;
    report(error);
  }
  main.setAttribute("aria-busy", "false");
}

function report(error) {
  const shown = state.data ? ` The page still shows ${$("clock").textContent}.` : "";
  $("problem-text").textContent = error instanceof TypeError
    ? `The local server did not answer.${shown}`
    : `The request failed: ${error.message}.${shown}`;
  $("problem").hidden = false;
}

async function step(direction) {
  try {
    const { at } = await getJson("/api/step", { at: iso(state.at), direction });
    if (at) await show(Date.parse(at));
    else $("change-heading").textContent = `No ${direction} change in this case window.`;
  } catch (error) {
    report(error);
  }
}

/**
 * Split conclusions by how the moment compares with what is known now. Hindsight goes by event
 * time, so it can lack something that was never withdrawn: a row from a fast clock is in its future.
 */
function groups() {
  const known = state.data.as_of.conclusions;
  if (!state.data.hindsight) return [{ id: "known", title: "", items: known }];
  const later = state.data.hindsight.conclusions;
  const has = (list, c) => list.some((x) => x.id === c.id);
  const lasted = (c) => state.data.final.includes(c.id);
  return [
    { id: "not-yet", title: "Not known yet",
      items: later.filter((c) => !has(known, c)) },
    { id: "known", title: "Known, and still holds", items: known.filter(lasted) },
    { id: "not-lasting", title: "Believed, but later withdrawn",
      items: known.filter((c) => !lasted(c)) },
  ];
}

function render() {
  const { as_of: now, hindsight } = state.data;
  const time = clock(now.at);
  $("question").textContent = hindsight ? "Then and in hindsight:" : "What was known at";
  $("clock").textContent = time;
  $("export").href = `/api/handoff?${new URLSearchParams({ at: now.at, format: "md" })}`;
  for (const node of document.querySelectorAll(".hindsight-only")) {
    /** @type {HTMLElement} */ (node).hidden = !hindsight;
  }

  const shown = groups();
  const all = shown.flatMap((g) => g.items);
  if (!all.some((c) => c.id === state.selected)) state.selected = "";
  const cited = new Set(all.find((c) => c.id === state.selected)?.support ?? []);

  renderChange(now.last_change);
  renderConclusions(shown, time);

  const events = mergeEvents(now, hindsight);
  renderRecords(inReadingOrder(events, cited), now, cited, time);
  drawTimeline($("timeline"), {
    events: events.map((e) => ({ ...e, cited: e.rows.some((r) => cited.has(r)) })),
    start: state.settings.start, end: state.settings.end, now: Date.parse(now.at), clock,
    dimmed: cited.size > 0,
  });
  const earlier = events.filter((e) => Date.parse(e.event_time) < state.settings.start).length;
  $("earlier").textContent = earlier ? `${earlier} older records are at the end of the table` : "";
}

/**
 * Hindsight can add whole events and also later versions of events already seen. Anything known at
 * the time but absent from hindsight, such as a row from a fast clock, is kept as well.
 */
function mergeEvents(now, hindsight) {
  const known = new Set(now.events.map((e) => e.key));
  const merged = new Map(now.events.map((e) => [e.key, e]));
  for (const e of hindsight?.events ?? []) merged.set(e.key, e);
  return [...merged.values()]
    .map((e) => ({ ...e, pending: !known.has(e.key), rows: e.versions.flatMap((v) => v.delivery_ids) }))
    .sort((a, b) => Date.parse(a.event_time) - Date.parse(b.event_time));
}

/** Cited rows first, then the case window, then older background. Each part stays in time order. */
function inReadingOrder(events, cited) {
  const rank = (e) => e.rows.some((r) => cited.has(r)) ? 0
    : Date.parse(e.event_time) >= state.settings.start ? 1 : 2;
  return [...events].sort((a, b) => rank(a) - rank(b));
}

function renderChange(change) {
  const list = $("change");
  list.replaceChildren();
  if (!change) {
    $("change-heading").textContent = "Nothing has moved a conclusion yet in this window.";
    return;
  }
  $("change-heading").textContent = `Last change, at ${clock(change.to)}`;
  for (const e of [...change.events_added, ...change.events_updated]) {
    const again = change.events_updated.includes(e) ? "Another delivery of" : "Received";
    list.append(el("li", {}, `${again} ${e.key}, about something that happened at ${when(e.event_time)}`));
  }
  const add = (word, items) => items.forEach((c) =>
    list.append(el("li", {}, el("strong", { textContent: `${word} ` }), c.statement)));
  add("New:", change.added);
  add("Withdrawn:", change.withdrawn);
  add("Now contested or revised:", change.changed.map((c) => c.after));
}

function renderConclusions(shown, time) {
  const box = $("conclusions");
  const focused = document.activeElement?.getAttribute("data-id");
  box.replaceChildren();
  for (const group of shown) {
    const section = el("div", { id: group.id });
    if (group.title) section.append(el("h3", { textContent: group.title }));
    if (!group.items.length) {
      section.append(el("p", { className: "empty", textContent: group.title
        ? "None." : `No conclusion had enough evidence at ${time}.` }));
    } else {
      section.append(el("ul", {}, ...group.items.map((c) => conclusion(c))));
    }
    box.append(section);
  }
  if (focused) box.querySelector(`[data-id="${CSS.escape(focused)}"]`)?.focus();
}

function conclusion(c) {
  const since = c.known_since ? `Known from ${when(c.known_since)}` : "Never known in this case";
  const events = [...state.data.as_of.events, ...(state.data.hindsight?.events ?? [])];
  const suspect = events.some((e) => e.clock_suspect
    && e.versions.some((v) => v.delivery_ids.some((d) => c.support.includes(d))));
  const button = el("button", { type: "button", className: "conclusion" },
    el("span", { className: "statement", textContent: c.statement }),
    el("span", { className: "meta" },
      c.status === "contested" ? el("strong", { textContent: "Contested. " }) : "",
      `${since}. Rests on ${c.support.length} ${c.support.length === 1 ? "row" : "rows"}`,
      suspect ? ", including one stamped after it arrived, so its source clock is suspect" : ""));
  button.setAttribute("aria-pressed", String(c.id === state.selected));
  button.setAttribute("data-id", c.id);
  button.addEventListener("click", () => {
    state.selected = c.id === state.selected ? "" : c.id;
    render();
  });
  return el("li", {}, button);
}

function renderRecords(events, now, cited, time) {
  const box = $("records");
  if (!events.length && !now.quarantined.length) {
    box.replaceChildren(el("p", { className: "empty", textContent: `No records had arrived by ${time}.` }));
    return;
  }
  const cell = (label, ...content) => {
    const td = el("td", {}, ...content);
    td.setAttribute("data-label", label);
    return td;
  };
  const body = el("tbody");
  for (const e of events) {
    for (const v of e.versions) {
      const notes = [];
      const pending = Date.parse(v.first_available) > Date.parse(now.at);
      if (pending) notes.push("not yet received");
      if (e.versions.length > 1) notes.push(`versions disagree on ${e.conflicting_fields.join(", ")}`);
      if (v.delivery_ids.length > 1) notes.push(`delivered ${v.delivery_ids.length} times`);
      if (e.clock_suspect) notes.push("stamped after it arrived, so the source clock is suspect");
      const row = el("tr", {},
        cell("Happened", when(v.event_time)),
        cell("Arrived", when(v.first_available)),
        cell("Event", `${e.source} `, el("span", { className: "id", textContent: e.event_id })),
        cell("Details", el("span", { textContent: Object.entries(v.data).map(([k, x]) => `${k}: ${x}`).join(", ") }),
          ...notes.map((n) => el("span", { className: "note", textContent: n }))));
      row.classList.toggle("cited", v.delivery_ids.some((d) => cited.has(d)));
      row.classList.toggle("pending", pending);
      body.append(row);
    }
  }
  const head = el("thead", {}, el("tr", {}, ...["Happened", "Arrived", "Event", "Details"].map((t) =>
    el("th", { scope: "col", textContent: t }))));
  const parts = [el("table", {}, head, body)];
  if (now.quarantined.length) {
    parts.push(el("h3", { textContent: "Set aside as unreadable" }), el("ul", { className: "plain" },
      ...now.quarantined.map((q) => el("li", { textContent: `${q.delivery_id}, arrived ${when(q.available_at)}: ${q.reason}` }))));
  }
  box.replaceChildren(...parts);
}

function timeFromHash() {
  const match = /^#(\d\d):(\d\d):(\d\d)$/.exec(location.hash);
  if (!match) return state.settings.start;
  // The window is under a day long, so walk forward from its start to the requested clock time.
  const seconds = ([h, m, s]) => Number(h) * 3600 + Number(m) * 60 + Number(s);
  const gap = seconds(match.slice(1)) - seconds(clock(state.settings.start).split(":"));
  return state.settings.start + ((gap + 86400) % 86400) * 1000;
}

async function start() {
  try {
    const settings = await getJson("/api/case", {});
    state.settings = { ...settings, start: Date.parse(settings.window_start), end: Date.parse(settings.window_end) };
    document.title = `${settings.title} | as-of-incident`;
    $("title").textContent = settings.title;
    $("zone").textContent = `Times are ${settings.timezone}, ${dayOf(state.settings.start)}. Fictional data.`;
    $("scrubber").max = String((state.settings.end - state.settings.start) / 1000);
    await show(timeFromHash());
  } catch (error) {
    report(error);
    main.setAttribute("aria-busy", "false");
  }
}

$("scrubber").addEventListener("input", (event) =>
  show(state.settings.start + Number(event.target.value) * 1000));
$("previous").addEventListener("click", () => step("previous"));
$("next").addEventListener("click", () => step("next"));
$("compare").addEventListener("change", (event) => {
  state.compare = event.target.checked;
  show(state.at);
});
$("retry").addEventListener("click", () => (state.settings ? show(state.at) : start()));
window.addEventListener("resize", () => state.data && render());
window.addEventListener("hashchange", () => state.settings && show(timeFromHash()));
start();
