// @ts-check
/**
 * Each record is a line between two clocks: a hollow ring where it happened and a solid dot where
 * it arrived. In an as-of view every dot sits left of the cursor. With hindsight switched on, any
 * line that crosses the cursor is something that had happened and that nobody had yet.
 */

const NS = "http://www.w3.org/2000/svg";
const LANES = [["email", "Email"], ["signin", "Sign-in"], ["endpoint", "Endpoint"]];
const ROW = 13;

function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
  node.append(...children);
  return node;
}

/** Give each record the first row in its lane where it does not touch the one before it. */
function pack(events, x) {
  const ends = [];
  return events.map((e) => {
    const from = Math.min(x(e.happened), x(e.arrived));
    const to = Math.max(x(e.happened), x(e.arrived));
    let row = ends.findIndex((end) => end + 10 < from);
    if (row === -1) row = ends.length;
    ends[row] = to;
    return { ...e, row };
  });
}

export function drawTimeline(box, { events, start, end, now, clock, dimmed }) {
  const width = Math.max(box.clientWidth, 280);
  const narrow = width < 560;
  const left = narrow ? 8 : 76;
  const x = (t) => left + ((Math.min(Math.max(t, start), end) - start) / (end - start)) * (width - left - 14);

  const inWindow = events
    .map((e) => ({ ...e, happened: Date.parse(e.event_time), arrived: Date.parse(e.first_available) }))
    .filter((e) => e.happened >= start);
  const marks = svg("g", { class: dimmed ? "dimmed" : "" });
  const frame = svg("g");
  let y = 30;
  for (const [source, name] of LANES) {
    const lane = pack(inWindow.filter((e) => e.source === source), x);
    // A fixed minimum keeps the chart from jumping while scrubbing.
    const rows = Math.max(3, ...lane.map((e) => e.row + 1));
    if (narrow) y += 14;
    frame.append(
      svg("line", { class: "rule", x1: left, x2: width, y1: y - (narrow ? 20 : 8), y2: y - (narrow ? 20 : 8) }),
      svg("text", { class: "lane", x: narrow ? left : 0, y: narrow ? y - 7 : y + 7 }, name));
    for (const e of lane) marks.append(mark(e, x, y + e.row * ROW + 4, clock));
    y += rows * ROW + 12;
  }

  const minutes = narrow ? 30 : 15;
  for (let t = Math.ceil(start / (minutes * 60000)) * minutes * 60000; t <= end; t += minutes * 60000) {
    const edge = x(t) > width - 30 ? "end" : x(t) < left + 14 ? "start" : "middle";
    frame.append(svg("line", { class: "tick", x1: x(t), x2: x(t), y1: 18, y2: y - 8 }),
      svg("text", { class: "axis", x: x(t), y: y + 8, "text-anchor": edge }, clock(t).slice(0, 5)));
  }

  const side = x(now) > width - 70 ? "end" : x(now) < left + 34 ? "start" : "middle";
  const cursor = svg("g", { class: "cursor" },
    svg("line", { x1: x(now), x2: x(now), y1: 16, y2: y - 8 }),
    svg("text", { x: x(now), y: 11, "text-anchor": side }, clock(now)));
  const chart = svg("svg", {
    viewBox: `0 0 ${width} ${y + 14}`, width, height: y + 14, role: "img",
    "aria-label": `Records by source, from when each happened to when it arrived. Cursor at ${clock(now)}. The records table lists the same data.`,
  }, frame, cursor, marks);
  box.replaceChildren(chart);
}

function mark(e, x, y, clock) {
  const state = `${e.pending ? " pending" : ""}${e.cited ? " cited" : ""}`;
  const a = x(e.happened);
  const b = x(e.arrived);
  const title = svg("title", {},
    `${e.key}\nhappened ${clock(e.happened)}, arrived ${clock(e.arrived)}${e.clock_suspect ? "\nsource clock suspect" : ""}`);
  return svg("g", { class: `mark${state}` }, title,
    svg("rect", { class: "hit", x: Math.min(a, b) - 8, y: y - 6, width: Math.abs(b - a) + 16, height: ROW }),
    svg("path", { class: `lag${state}`, d: `M${a} ${y}H${b}` }),
    svg("circle", { class: `ring${state}`, cx: a, cy: y, r: 3 }),
    svg("circle", { class: `dot${state}`, cx: b, cy: y, r: 4 }));
}
