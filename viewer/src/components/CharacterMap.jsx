import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from "d3-force";
import { useEffect, useMemo, useRef, useState } from "react";

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Everyone the reader has met, and the relationships in force at the bookmark. Positions carry over from one
 * bookmark to the next. When two people turn out to be one, the one who disappears glides into the other.
 * A person dragged somewhere stays there (d3's fx/fy) until double-clicked. */
export default function CharacterMap({ data, selectedId, pair, highlight, marks = null, onPick, onClear = () => {}, onMark = () => {}, children = null }) {
  const nodesRef = useRef(new Map());   // person id -> the simulation's node object (keeps x, y between bookmarks)
  const [links, setLinks] = useState([]);
  const [ghosts, setGhosts] = useState([]);
  const [merged, setMerged] = useState(new Set());
  const [hover, setHover] = useState(null);
  const [, setFrame] = useState(0);
  const simRef = useRef(null);
  const drag = useRef(null);            // the drag in progress: {node, pointerId, startX, startY, moved}
  const dragged = useRef(false);        // the click that ends a drag does not also pick the person
  const [dragging, setDragging] = useState(false);
  // The reader's zoom and pan, on top of the view that fits everyone: k times closer, and shifted by (x, y) map units.
  const [zoom, setZoom] = useState({ k: 1, x: 0, y: 0 });
  const zoomed = zoom.k !== 1 || zoom.x !== 0 || zoom.y !== 0;
  const panning = useRef(null);
  const panned = useRef(false);   // the click that ends a pan is not a click on the background
  const [placed, setPlaced] = useState(() => new Map());   // fact marks the reader dragged: key -> {x, y}; they stay put

  // A selected person's places and things are nodes of the layout for as long as they are selected, so they move,
  // drag and pin like everyone else. Their links to the person are drawn (and named) like any relationship.
  const pocketKey = marks?.around ? `${marks.around}:${marks.entities.map((e) => e.id).join(",")}` : "";
  const full = useMemo(() => {
    if (!pocketKey) return data;
    const have = new Set(data.nodes.map((n) => n.id));
    const extra = [marks.self, ...marks.entities].filter((e) => e && !have.has(e.id) && have.add(e.id))
      .map((e) => ({ id: e.id, name: e.name, type: e.type, revealed_at: 0, members: [e.id] }));
    const edges = marks.links.filter((l) => have.has(l.a) && have.has(l.b)).map((l) => ({ from: l.a, to: l.b, type: l.type }));
    return { ...data, nodes: [...data.nodes, ...extra], edges: [...data.edges, ...edges] };
  }, [data, pocketKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const data = full;
    const prev = nodesRef.current;
    const prevByMember = new Map();
    for (const n of prev.values()) for (const m of n.members) prevByMember.set(m, n);
    const next = new Map();
    for (const d of data.nodes) {
      let n = prev.get(d.id);
      if (!n) {
        // A person split off again (bookmark moved back) starts where they were merged; a newcomer starts
        // beside someone they are linked to.
        const from = d.members.map((m) => prevByMember.get(m)).find(Boolean)
          ?? data.edges.map((e) => (e.from === d.id ? prev.get(e.to) : e.to === d.id ? prev.get(e.from) : null)).find(Boolean);
        n = from ? { x: from.x + (Math.random() - 0.5) * 30, y: from.y + (Math.random() - 0.5) * 30 } : {};
      }
      next.set(d.id, Object.assign(n, d));
    }

    const absorbed = [];
    for (const old of prev.values()) {
      if (next.has(old.id)) continue;
      const into = data.nodes.find((d) => d.members.includes(old.id));
      if (into) absorbed.push({ key: `${old.id}>${into.id}`, name: old.name, x: old.x, y: old.y, into: into.id });
    }
    nodesRef.current = next;

    // One line per pair of people, carrying every relationship between them.
    const pairs = new Map();
    for (const e of data.edges) {
      const key = [e.from, e.to].sort().join("|");
      if (!pairs.has(key)) pairs.set(key, { source: e.from, target: e.to, types: [] });
      if (!pairs.get(key).types.includes(e.type)) pairs.get(key).types.push(e.type);
    }
    const simLinks = [...pairs.values()];
    const degree = new Map();
    for (const l of simLinks) for (const id of [l.source, l.target]) degree.set(id, (degree.get(id) ?? 0) + 1);
    for (const n of next.values()) n.degree = degree.get(n.id) ?? 0;

    const sim = forceSimulation([...next.values()])
      .force("link", forceLink(simLinks).id((d) => d.id).distance(135).strength(0.25))
      .force("charge", forceManyBody().strength(-480).distanceMax(320))
      .force("x", forceX(0).strength((d) => (d.degree ? 0.04 : 0.16)))
      .force("y", forceY(0).strength((d) => (d.degree ? 0.06 : 0.2)))
      .force("collide", forceCollide((d) => radius(d) + 26))
      .alpha(prev.size ? 0.45 : 1);
    setLinks(simLinks);
    if (reducedMotion()) {
      sim.stop();
      sim.tick(300);
      setFrame((f) => f + 1);
    }
    sim.on("tick", () => setFrame((f) => f + 1)); // with reduced motion, only a drag restarts it
    simRef.current = sim;

    let timer;
    if (absorbed.length && prev.size && !reducedMotion()) {
      setGhosts(absorbed);
      setMerged(new Set(absorbed.map((a) => a.into)));
      timer = setTimeout(() => { setGhosts([]); setMerged(new Set()); }, 2600);
    }
    return () => { sim.stop(); clearTimeout(timer); };
  }, [full]);

  const nodes = [...nodesRef.current.values()].filter((n) => Number.isFinite(n.x));
  // The view holds still during a drag, so the person stays under the pointer.
  const fit = useViewBox(nodes, dragging || zoomed);   // a zoomed map holds still while the people settle
  const [fx, fy, fw, fh] = fit.split(" ").map(Number);
  const view = [fx + (fw - fw / zoom.k) / 2 + zoom.x, fy + (fh - fh / zoom.k) / 2 + zoom.y, fw / zoom.k, fh / zoom.k];
  const box = view.map((v) => v.toFixed(1)).join(" ");
  // Map units per screen pixel, so names stay readable however far the map is zoomed out to fit.
  const svg = useRef(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width || 800));
    ro.observe(svg.current);
    return () => ro.disconnect();
  }, []);
  const height = svg.current?.clientHeight || width;
  const unitsPerPx = Math.max(fw / width, fh / height);   // of the view that fits everyone
  // Names keep the same size on screen as the reader zooms: zooming in spreads the people out around them,
  // zooming out does not shrink them to nothing.
  const textScale = Math.min(1.8, Math.max(1, unitsPerPx)) / zoom.k;
  // A person's dot grows only with the square root of the zoom, so zoomed in it does not smother its neighbours and
  // zoomed out it stays a dot to click; markers and line widths keep their size on screen (`u` is one screen unit).
  const rad = (n) => radius(n) / Math.sqrt(zoom.k), u = 1 / zoom.k;
  const onPath = useMemo(() => {
    const ids = new Set(), steps = new Set();
    for (const path of highlight ?? []) {
      path.forEach((id, i) => {
        ids.add(id);
        if (i) steps.add([path[i - 1], id].sort().join("|"));
      });
    }
    return { ids, steps };
  }, [highlight]);
  const focus = new Set([selectedId, hover, ...pair.map((p) => p?.id)].filter(Boolean));

  // The map point under the pointer for a given view (the svg is letterboxed to keep its proportions).
  const mapAt = (vb, e, rect) => {
    const s = Math.min(rect.width / vb[2], rect.height / vb[3]);
    return { s, x: vb[0] + (e.clientX - rect.left - (rect.width - vb[2] * s) / 2) / s,
             y: vb[1] + (e.clientY - rect.top - (rect.height - vb[3] * s) / 2) / s };
  };
  /** Zoom by `factor`, keeping the point at `e` (or the middle of the map) where it is on screen. */
  const zoomBy = (factor, e = null) => { cancelAnimationFrame(glide.current.frame); setZoom((z) => {
    const k = Math.min(8, Math.max(0.4, z.k * factor));
    if (k === z.k) return z;
    const rect = svg.current.getBoundingClientRect();
    const at = e ?? { clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2 };
    const was = [fx + (fw - fw / z.k) / 2 + z.x, fy + (fh - fh / z.k) / 2 + z.y, fw / z.k, fh / z.k];
    const p = mapAt(was, at, rect);
    const w = fw / k, h = fh / k, s = Math.min(rect.width / w, rect.height / h);
    const vx = p.x - (at.clientX - rect.left - (rect.width - w * s) / 2) / s;
    const vy = p.y - (at.clientY - rect.top - (rect.height - h * s) / 2) / s;
    return { k, x: vx - fx - (fw - w) / 2, y: vy - fy - (fh - h) / 2 };
  }); };
  useEffect(() => {   // the wheel zooms; it must not also scroll the page
    const el = svg.current;
    const wheel = (e) => { e.preventDefault(); zoomBy(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), e); };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  });
  const toMap = (e) => new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.current.getScreenCTM().inverse());
  const dragStart = (e, n) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { node: n, pointerId: e.pointerId, startX: e.clientX, startY: e.clientY, moved: false };
  };
  const dragMove = (e) => {
    const d = drag.current;
    if (!d || d.pointerId !== e.pointerId) return;
    if (!d.moved) {
      if (Math.hypot(e.clientX - d.startX, e.clientY - d.startY) < 4) return; // a click, not a drag (yet)
      d.moved = true;
      setDragging(true);
      simRef.current?.alphaTarget(0.3).restart();
    }
    const p = toMap(e);
    d.node.fx = p.x;
    d.node.fy = p.y;
  };
  const dragEnd = (e) => {
    const d = drag.current;
    if (!d || d.pointerId !== e.pointerId) return;
    drag.current = null;
    if (!d.moved) return;
    dragged.current = true;
    setDragging(false);
    simRef.current?.alphaTarget(0);
  };
  const release = (n) => {
    n.fx = n.fy = null;
    simRef.current?.alpha(0.3).restart();
  };
  const overlay = connectionOverlay(nodes, highlight, marks);
  // Dragged marks belong to the person or connection they were dragged for: another one starts fresh.
  const scope = marks ? (marks.around ?? `connection:${highlight?.[0]?.join(",") ?? ""}`) : "";
  useEffect(() => setPlaced(new Map()), [scope]);
  // A selected person with something to show around them: they and the people they are linked to stand out, and
  // the rest of the map steps back, so the dashed lines and squares can be read.
  const lit = useMemo(() => {
    const around = overlay?.around;
    if (!around) return onPath;
    const ids = new Set([around]), steps = new Set();
    for (const l of links) {
      if (l.source.id !== around && l.target.id !== around) continue;
      ids.add(l.source.id); ids.add(l.target.id);
      steps.add([l.source.id, l.target.id].sort().join("|"));
    }
    for (const f of marks.facts) for (const id of f.about) ids.add(id);
    return { ids, steps };
  }, [onPath, overlay?.around, links, marks]); // eslint-disable-line react-hooks/exhaustive-deps
  const dimmed = lit.ids.size > 0;
  // With a person's facts on the map, their relationship names would sit on top of the diamonds: the panel lists
  // them, so the map names a relationship only for the node under the pointer.
  const factsShown = !!overlay?.around && overlay.facts.length > 0;

  // Selecting a person glides the map to them, the people and places they are linked to and their facts, once the
  // layout has made room for them; letting go glides back to everyone, unless the reader has zoomed since.
  const latest = useRef(null);
  latest.current = { nodes, overlay, lit, fit: [fx, fy, fw, fh], zoom };
  const glide = useRef({ frame: 0, auto: null });
  const glideTo = (target) => {
    cancelAnimationFrame(glide.current.frame);
    const from = latest.current.zoom, t0 = performance.now(), ms = reducedMotion() ? 0 : 450;
    const step = (now) => {
      const t = ms ? Math.min(1, (now - t0) / ms) : 1, e = t * t * (3 - 2 * t);
      const z = { k: from.k * Math.pow(target.k / from.k, e), x: from.x + (target.x - from.x) * e, y: from.y + (target.y - from.y) * e };
      setZoom(z);
      if (t < 1) glide.current.frame = requestAnimationFrame(step);
      else glide.current.auto = target;
    };
    glide.current.frame = requestAnimationFrame(step);
  };
  const around = overlay?.around ?? null;
  // Run the layout again: animated, or (with reduced motion) at once.
  const settle = (sim, alpha) => {
    if (!reducedMotion()) return sim.alpha(alpha).restart();
    sim.alpha(alpha).stop();
    sim.tick(200);
    setFrame((f) => f + 1);
  };
  // While someone is selected, what they are linked to gathers round them (out to FOCUS map units) and everyone else
  // stands back (beyond CLEAR), so the view can come in close on them alone; letting go lets the map spread out again. A node the reader pinned stays put.
  useEffect(() => {
    const sim = simRef.current;
    if (!sim) return;
    if (!around) {
      if (sim.force("focus")) { sim.force("focus", null); settle(sim, 0.3); }
      return;
    }
    sim.force("focus", (alpha) => {
      const me = nodesRef.current.get(around), ids = latest.current.lit.ids;
      if (!me) return;
      for (const n of nodesRef.current.values()) {
        if (n === me) continue;
        const dx = n.x - me.x, dy = n.y - me.y, d = Math.hypot(dx, dy) || 1;
        if (ids.has(n.id)) {
          if (d > FOCUS) { const f = ((d - FOCUS) / d) * alpha * 0.35; n.vx -= dx * f; n.vy -= dy * f; }
        } else if (d < CLEAR) { const f = ((CLEAR - d) / d) * alpha * 0.35; n.vx += dx * f; n.vy += dy * f; }
      }
    });
    settle(sim, 0.6);
  }, [around, full]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const { auto } = glide.current;
    if (!around) {
      const z = latest.current.zoom;
      if (auto && z.k === auto.k && z.x === auto.x && z.y === auto.y) glideTo({ k: 1, x: 0, y: 0 });
      glide.current.auto = null;
      return;
    }
    const timer = setTimeout(() => {
      const { nodes, overlay, lit, fit: [fx, fy, fw, fh] } = latest.current;
      // Centred on the person, close enough to read: their facts and the nearer three quarters of what they are
      // linked to fill the view, and the lines to the farthest few run off its edge.
      const me = nodes.find((n) => n.id === around);
      if (!me) return;
      const pts = [...nodes.filter((n) => lit.ids.has(n.id) && n !== me), ...(overlay?.facts ?? [])];
      const dist = pts.map((p) => Math.hypot(p.x - me.x, p.y - me.y)).sort((a, b) => a - b);
      const reach = Math.max(140, dist.length ? dist[Math.floor((dist.length - 1) * 0.75)] : 0) + 50;
      const k = Math.min(4, Math.max(1.6, Math.min(fw, fh) / (2 * reach)));
      glideTo({ k, x: me.x - (fx + fw / 2), y: me.y - (fy + fh / 2) });
    }, reducedMotion() ? 0 : 1100);
    return () => clearTimeout(timer);
  }, [around]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => cancelAnimationFrame(glide.current.frame), []);

  return (
    <div className="map-box">
    <svg className="map" ref={svg} viewBox={box} style={{ "--k": textScale }} preserveAspectRatio="xMidYMid meet" role="group"
         aria-label={`Character map: ${nodes.length} people`}
         onPointerDown={(e) => {   // dragging the empty background pans
           if (e.target !== e.currentTarget || e.button !== 0) return;
           e.currentTarget.setPointerCapture(e.pointerId);
           panned.current = false;
           panning.current = { id: e.pointerId, x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, s: mapAt(view, e, svg.current.getBoundingClientRect()).s };
         }}
         onPointerMove={(e) => {
           const d = panning.current;
           if (!d || d.id !== e.pointerId) return;
           if (Math.hypot(e.clientX - d.sx, e.clientY - d.sy) > 4) panned.current = true;
           const dx = (e.clientX - d.x) / d.s, dy = (e.clientY - d.y) / d.s;
           d.x = e.clientX; d.y = e.clientY;
           cancelAnimationFrame(glide.current.frame);
           setZoom((z) => ({ ...z, x: z.x - dx, y: z.y - dy }));
         }}
         onPointerUp={(e) => { if (panning.current?.id === e.pointerId) panning.current = null; }}
         onPointerCancel={() => { panning.current = null; }}
         onClick={(e) => { if (e.target === e.currentTarget && !panned.current) onClear(); }}   // empty space: let go of the person
         onDoubleClick={(e) => { if (e.target === e.currentTarget) zoomBy(1.8, e); }}>
      <g className="links">
        {links.map((l) => {
          const key = [l.source.id, l.target.id].sort().join("|");
          const isLit = lit.steps.has(key);
          const showLabel = factsShown ? hover != null && (l.source.id === hover || l.target.id === hover)
            : isLit || focus.has(l.source.id) || focus.has(l.target.id);
          if (!Number.isFinite(l.source.x) || !Number.isFinite(l.target.x)) return null;
          return (
            <g key={key} className={isLit ? "link lit" : dimmed ? "link dim" : "link"}>
              <line x1={l.source.x} y1={l.source.y} x2={l.target.x} y2={l.target.y} />
              {showLabel && (
                <text x={(l.source.x + l.target.x) / 2} y={(l.source.y + l.target.y) / 2 - 5} className="link-label">
                  {l.types.join(", ")}
                </text>
              )}
            </g>
          );
        })}
      </g>
      <g className="nodes">
        {nodes.map((n) => {
          const cls = ["node", `t-${n.type}`];
          if (n.id === selectedId || pair.some((p) => p?.id === n.id)) cls.push("chosen");
          if (dimmed && !lit.ids.has(n.id)) cls.push("dim");
          if (lit.ids.has(n.id)) cls.push("lit");
          if (merged.has(n.id)) cls.push("merged");
          if (n.fx != null) cls.push("pinned");
          if (drag.current?.moved && drag.current.node === n) cls.push("dragging");
          return (
            <g key={n.id} className={cls.join(" ")} transform={`translate(${n.x},${n.y})`}
               role="button" tabIndex={0} aria-label={n.name}
               onClick={() => {
                 if (dragged.current) dragged.current = false;
                 else onPick({ id: n.id, name: n.name });
               }}
               onDoubleClick={() => release(n)}
               onPointerDown={(e) => dragStart(e, n)} onPointerMove={dragMove}
               onPointerUp={dragEnd} onPointerCancel={dragEnd}
               onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onPick({ id: n.id, name: n.name }))}
               onPointerEnter={() => setHover(n.id)} onPointerLeave={() => setHover(null)}>
              <circle r={rad(n) + 9 * u} className="hit" />
              {merged.has(n.id) && <circle r={rad(n) + 6 * u} className="pulse" />}
              <Shape type={n.type} r={rad(n)} />
              <text y={rad(n) + 15 * u} className="name">{n.name}</text>
            </g>
          );
        })}
      </g>
      {/* Over the people, so a fact can always be reached, moved and clicked. */}
      {overlay && <Overlay overlay={overlay} u={u} onMark={onMark} placed={placed} toMap={toMap} onDragging={setDragging}
                           onPlace={(key, p) => setPlaced((m) => new Map(m).set(key, { x: p.x, y: p.y }))}
                           onRelease={(key) => setPlaced((m) => { const n = new Map(m); n.delete(key); return n; })} />}
      <g className="ghosts" aria-hidden="true">
        {ghosts.map((g) => <Ghost key={g.key} ghost={g} target={nodesRef.current.get(g.into)} />)}
      </g>
    </svg>
    {children}
    <div className="zoom" role="group" aria-label="Zoom the map">
      <button type="button" onClick={() => zoomBy(1.4)} aria-label="Zoom in" title="Zoom in">+</button>
      <button type="button" onClick={() => zoomBy(1 / 1.4)} aria-label="Zoom out" title="Zoom out">−</button>
      <button type="button" onClick={() => { cancelAnimationFrame(glide.current.frame); setZoom({ k: 1, x: 0, y: 0 }); }} disabled={!zoomed} aria-label="Fit everyone on screen"
              title="Fit everyone on screen">⤢</button>
    </div>
    </div>
  );
}

const SHORT = 30;
const FOCUS = 170;   // how close a selected person's links gather round them, in map units
const CLEAR = 320;   // how far everyone else stands back from them
const short = (text, n = SHORT) => (text.length <= n ? text : text.slice(0, n - 1).replace(/\s+\S*$/, "") + "…");

/** Where the extras of a connection go. The map has a node only for each character, so a place on the path is
 * put on the line between the people either side of it, and a fact is a mark halfway between the two people it
 * links. For a selected person (`marks.around`), every fact about them is a mark: between them and the other
 * person it is also about, or in a ring around them when it is only about them. Nothing here joins the force
 * layout: it is drawn for as long as the person or connection is shown. */
function connectionOverlay(nodes, highlight, marks) {
  if (!marks || (!marks.around && highlight?.length !== 1)) return null;
  if (!marks.entities.length && !marks.facts.length && !marks.links.length) return null;
  const at = new Map(nodes.map((n) => [n.id, { x: n.x, y: n.y }]));
  if (marks.around) return personFacts(at, marks);
  const path = highlight[0];
  const names = new Map(marks.entities.map((e) => [e.id, e.name]));
  const places = [];
  for (let i = 0; i < path.length; i++) {
    if (!names.has(path[i]) || at.has(path[i])) continue;
    let j = i;
    while (j < path.length && names.has(path[j])) j++;
    const before = at.get(path[i - 1]), after = at.get(path[j]);   // the people either side of this run of places
    for (let k = i; k < j; k++) {
      const f = (k - i + 1) / (j - i + 1);
      const p = before && after ? { x: before.x + (after.x - before.x) * f, y: before.y + (after.y - before.y) * f }
        : (before ?? after) && { x: (before ?? after).x + (k - i + 1) * 60, y: (before ?? after).y + (k - i + 1) * 46 };
      if (p) { at.set(path[k], p); places.push({ id: path[k], name: names.get(path[k]), ...p }); }
    }
    i = j - 1;
  }
  const line = (a, b) => (at.has(a) && at.has(b) ? [at.get(a), at.get(b)] : null);
  const links = marks.links.map((l) => ({ ...l, ends: line(l.a, l.b) })).filter((l) => l.ends);
  const seen = new Map();
  const facts = marks.facts.map((f) => {
    const ends = line(f.a, f.b);
    if (!ends) return null;
    const key = [f.a, f.b].sort().join("|"), n = seen.get(key) ?? 0;
    seen.set(key, n + 1);
    const [p, q] = ends, len = Math.hypot(q.x - p.x, q.y - p.y) || 1;
    const shift = n * 26 * (n % 2 ? 1 : -1);        // two facts between the same people sit side by side
    return { ...f, ends, x: (p.x + q.x) / 2 - ((q.y - p.y) / len) * shift, y: (p.y + q.y) / 2 + ((q.x - p.x) / len) * shift };
  }).filter(Boolean);
  return { places, links, facts, around: null };
}

const RING = 14;   // facts to a ring around a person

/** Every fact about one person, each placed so it can be told apart: facts shared with another person fan out
 * across the line between them; the rest go round the person in rings. */
function personFacts(at, marks) {
  const centre = at.get(marks.around);
  if (!centre) return null;
  const groups = new Map(), alone = [];
  for (const f of marks.facts) {
    const other = f.about.find((id) => at.has(id));
    if (!other) { alone.push(f); continue; }
    if (!groups.has(other)) groups.set(other, []);
    groups.get(other).push(f);
  }
  const facts = [];
  for (const [other, list] of groups) {
    const q = at.get(other), len = Math.hypot(q.x - centre.x, q.y - centre.y) || 1;
    const ux = (q.x - centre.x) / len, uy = (q.y - centre.y) / len;
    list.forEach((f, k) => {
      const across = (k - (list.length - 1) / 2) * 15, along = 0.5 + (k % 2 ? 0.07 : -0.07);
      facts.push({ ...f, x: centre.x + ux * len * along - uy * across, y: centre.y + uy * len * along + ux * across,
                   ends: [centre, q, ...f.about.filter((id) => id !== other && at.has(id)).map((id) => at.get(id))] });
    });
  }
  alone.forEach((f, k) => {
    const ring = Math.floor(k / RING), onRing = Math.min(RING, alone.length - ring * RING);
    const angle = (2 * Math.PI * (k % RING)) / onRing + ring * 0.4, r = 58 + ring * 20;
    facts.push({ ...f, x: centre.x + r * Math.cos(angle), y: centre.y + r * Math.sin(angle),
                 ends: [centre, ...f.about.filter((id) => at.has(id)).map((id) => at.get(id))] });
  });
  return { places: [], links: [], facts, around: marks.around };
}

/** Facts (a diamond) and places (a square) on the lit connection, over the people so a fact can always be reached.
 * For a person, the facts are many: each is a small diamond joined to everyone it is about by a faint line, and the
 * one under the pointer draws its lines darker and its text. A fact can be dragged: it stays where it is left. */
function Overlay({ overlay, u = 1, onMark, placed, toMap, onDragging, onPlace, onRelease }) {
  const [hover, setHover] = useState(null);
  const grab = useRef(null);        // the drag in progress: {key, id, sx, sy, moved}
  const dragged = useRef(false);    // the click that ends a drag does not also open the passage
  const opening = useRef(null);     // a click waits a moment, so a double-click (let it go) does not also open the passage
  useEffect(() => () => clearTimeout(opening.current), []);
  const many = !!overlay.around;
  return (
    <g className={many ? "extras many" : "extras"}>
      {overlay.links.map((l, i) => {
        const [p, q] = l.ends;
        return (
          <g key={`l${i}`} className="mlink">
            <line x1={p.x} y1={p.y} x2={q.x} y2={q.y} />
            <text x={(p.x + q.x) / 2} y={(p.y + q.y) / 2 - 5} className="link-label">{l.type}</text>
          </g>
        );
      })}
      {overlay.facts.map((fact, i) => {
        const key = fact.id ?? `${fact.a}|${fact.b}|${i}`, mine = placed.get(key);
        const f = mine ? { ...fact, ...mine } : fact;           // where the reader left it, if they moved it
        const shown = !many || hover === i;   // its text
        const end = (e) => {
          const d = grab.current;
          if (!d || d.id !== e.pointerId) return;
          grab.current = null;
          if (d.moved) { dragged.current = true; onDragging(false); }
        };
        return (
          <g key={key} className={`mark fact${f.earlier ? " earlier" : ""}${hover === i ? " on" : ""}${mine ? " pinned" : ""}`} role="button" tabIndex={0}
             aria-label={`A fact: ${f.text}`}
             onClick={() => {
               if (dragged.current) { dragged.current = false; return; }
               clearTimeout(opening.current);
               opening.current = setTimeout(() => onMark(fact), 230);
             }}
             onDoubleClick={() => { clearTimeout(opening.current); onRelease(key); }}
             onPointerDown={(e) => {
               if (e.button !== 0) return;
               dragged.current = false;
               e.currentTarget.setPointerCapture(e.pointerId);
               grab.current = { key, id: e.pointerId, sx: e.clientX, sy: e.clientY, moved: false };
             }}
             onPointerMove={(e) => {
               const d = grab.current;
               if (!d || d.id !== e.pointerId || d.key !== key) return;
               if (!d.moved) {
                 if (Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 4) return;   // a click, not a drag (yet)
                 d.moved = true;
                 onDragging(true);
               }
               onPlace(key, toMap(e));
             }}
             onPointerUp={end} onPointerCancel={end}
             onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}
             onFocus={() => setHover(i)} onBlur={() => setHover(null)}
             onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onMark(fact))}>
            <title>{f.text} (click to read the passage)</title>
            {f.ends.map((e, k) => <line key={k} x1={e.x} y1={e.y} x2={f.x} y2={f.y} />)}
            <circle className="hit" cx={f.x} cy={f.y} r={(many ? 9 : 16) * u} />
            <rect className="gem" x={f.x - (many ? 4 : 7) * u} y={f.y - (many ? 4 : 7) * u} width={(many ? 8 : 14) * u} height={(many ? 8 : 14) * u}
                  transform={`rotate(45 ${f.x} ${f.y})`} />
            {shown && <text className="mark-label" x={f.x} y={f.y + (many ? -12 : 24) * u}>{short(f.text, many ? 70 : SHORT)}</text>}
          </g>
        );
      })}
      {overlay.places.map((p) => (
        <g key={p.id} className="mark place" transform={`translate(${p.x},${p.y})`}>
          <rect x={-6 * u} y={-6 * u} width={12 * u} height={12 * u} />
          <text y={22 * u} className="mark-label">{short(p.name)}</text>
        </g>
      ))}
    </g>
  );
}

/** People are dots; places, things, organisations and animals each have their own outline. */
export function Shape({ type, r }) {
  const hex = (k) => [0, 1, 2, 3, 4, 5].map((i) => `${(k * Math.cos((Math.PI / 3) * i)).toFixed(1)},${(k * Math.sin((Math.PI / 3) * i)).toFixed(1)}`).join(" ");
  if (type === "place") return <rect className="dot" x={-r * 0.9} y={-r * 0.9} width={r * 1.8} height={r * 1.8} />;
  if (type === "item") return <polygon className="dot" points={`0,${-r * 1.25} ${r * 1.1},${r * 0.85} ${-r * 1.1},${r * 0.85}`} />;
  if (type === "organisation") return <polygon className="dot" points={hex(r * 1.2)} />;
  if (type === "animal") return <><circle className="dot" r={r} /><circle className="ring" r={r + 3} /></>;
  return <circle className="dot" r={r} />;
}

function radius(n) {
  return 5 + Math.sqrt(n.degree ?? 0) * 2.6;
}

/** The person who turned out to be someone else, gliding into them and fading. */
function Ghost({ ghost, target }) {
  const [arrived, setArrived] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setArrived(true), 350);
    return () => clearTimeout(t);
  }, []);
  const at = arrived && target ? target : ghost;
  return (
    <g className={arrived ? "ghost arrived" : "ghost"} style={{ transform: `translate(${at.x}px, ${at.y}px)` }}>
      <circle r={9} />
      <text y={24}>{ghost.name}</text>
    </g>
  );
}

/** A viewBox around every node, with room for names, eased so the map does not jump. */
function useViewBox(nodes, frozen = false) {
  const current = useRef(null);
  if (!nodes.length) return "-200 -150 400 300";
  if (frozen && current.current) return current.current.map((v) => v.toFixed(1)).join(" ");
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const n of nodes) {
    x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x); y1 = Math.max(y1, n.y);
  }
  const pad = 70;
  const want = [x0 - pad, y0 - pad, Math.max(320, x1 - x0 + 2 * pad), Math.max(240, y1 - y0 + 2 * pad)];
  const c = current.current;
  current.current = c ? c.map((v, i) => v + (want[i] - v) * 0.15) : want;
  return current.current.map((v) => v.toFixed(1)).join(" ");
}
