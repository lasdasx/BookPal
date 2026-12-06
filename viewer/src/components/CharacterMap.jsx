import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from "d3-force";
import { useEffect, useMemo, useRef, useState } from "react";

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Everyone the reader has met, and the relationships in force at the bookmark. Positions carry over from one
 * bookmark to the next. When two people turn out to be one, the one who disappears glides into the other.
 * A person dragged somewhere stays there (d3's fx/fy) until double-clicked. */
export default function CharacterMap({ data, selectedId, pair, highlight, onPick }) {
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

  useEffect(() => {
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
  }, [data]);

  const nodes = [...nodesRef.current.values()].filter((n) => Number.isFinite(n.x));
  // The view holds still during a drag, so the person stays under the pointer.
  const box = useViewBox(nodes, dragging);
  // Map units per screen pixel, so names stay readable however far the map is zoomed out to fit.
  const svg = useRef(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width || 800));
    ro.observe(svg.current);
    return () => ro.disconnect();
  }, []);
  const [, , bw, bh] = box.split(" ").map(Number);
  const height = svg.current?.clientHeight || width;
  const unitsPerPx = Math.max(bw / width, bh / height);
  const textScale = Math.min(1.8, Math.max(1, unitsPerPx));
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
  const dimmed = onPath.ids.size > 0;

  return (
    <svg className="map" ref={svg} viewBox={box} style={{ "--k": textScale }} preserveAspectRatio="xMidYMid meet" role="group"
         aria-label={`Character map: ${nodes.length} people`}>
      <g className="links">
        {links.map((l) => {
          const key = [l.source.id, l.target.id].sort().join("|");
          const lit = onPath.steps.has(key);
          const showLabel = lit || focus.has(l.source.id) || focus.has(l.target.id);
          if (!Number.isFinite(l.source.x) || !Number.isFinite(l.target.x)) return null;
          return (
            <g key={key} className={lit ? "link lit" : dimmed ? "link dim" : "link"}>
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
          const cls = ["node"];
          if (n.id === selectedId || pair.some((p) => p?.id === n.id)) cls.push("chosen");
          if (dimmed && !onPath.ids.has(n.id)) cls.push("dim");
          if (onPath.ids.has(n.id)) cls.push("lit");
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
              <circle r={radius(n) + 9} className="hit" />
              {merged.has(n.id) && <circle r={radius(n) + 6} className="pulse" />}
              <circle r={radius(n)} className="dot" />
              <text y={radius(n) + 15} className="name">{n.name}</text>
            </g>
          );
        })}
      </g>
      <g className="ghosts" aria-hidden="true">
        {ghosts.map((g) => <Ghost key={g.key} ghost={g} target={nodesRef.current.get(g.into)} />)}
      </g>
    </svg>
  );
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
