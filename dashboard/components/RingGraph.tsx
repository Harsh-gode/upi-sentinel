"use client";

import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, SimulationNodeDatum } from "d3-force";
import { useMemo, useState } from "react";
import { fmtINR, RingDetail } from "@/lib/api";

const W = 820;
const H = 520;
const COLORS: Record<string, string> = { mule: "#f43f5e", cashout: "#a78bfa", victim: "#38bdf8" };

interface Node extends SimulationNodeDatum {
  id: string;
  role: string;
  received: number;
  r: number;
}
interface Link {
  source: Node;
  target: Node;
  kind: "money" | "device";
  amount: number;
  count: number;
}

/** Force-directed picture of one fraud ring: who paid whom, and which accounts share a phone. */
export default function RingGraph({ ring }: { ring: RingDetail }) {
  const [hover, setHover] = useState<Node | null>(null);

  const { nodes, links } = useMemo(() => {
    const maxRecv = Math.max(1, ...ring.graph.nodes.map((n) => n.received));
    const nodes: Node[] = ring.graph.nodes.map((n) => ({
      ...n,
      r: n.role === "victim" ? 6 : 10 + 14 * Math.sqrt(n.received / maxRecv),
    }));
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const links: Link[] = ring.graph.links
      .filter((l) => byId.has(l.source) && byId.has(l.target))
      .map((l) => ({ ...l, source: byId.get(l.source)!, target: byId.get(l.target)! }));

    forceSimulation(nodes)
      .force("link", forceLink<Node, Link>(links).distance((l) => (l.kind === "device" ? 60 : l.source.role === "victim" ? 90 : 130)).strength(0.5))
      .force("charge", forceManyBody().strength(-520))
      .force("center", forceCenter(W / 2, H / 2))
      .force("collide", forceCollide<Node>((n) => n.r + 6))
      .stop()
      .tick(320);

    // zoom to fit: rescale the finished layout into the drawing area
    const pad = 40;
    const xs = nodes.map((n) => n.x ?? 0), ys = nodes.map((n) => n.y ?? 0);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const scale = Math.min((W - 2 * pad) / Math.max(x1 - x0, 1), (H - 2 * pad) / Math.max(y1 - y0, 1), 2.2);
    const ox = (W - (x1 - x0) * scale) / 2, oy = (H - (y1 - y0) * scale) / 2;
    for (const n of nodes) {
      n.x = ox + ((n.x ?? 0) - x0) * scale;
      n.y = oy + ((n.y ?? 0) - y0) * scale;
    }
    return { nodes, links };
  }, [ring]);

  const maxAmt = Math.max(1, ...links.map((l) => l.amount));

  return (
    <div className="graph-wrap">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`Graph of ring ${ring.ring_id}`}>
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="#64748b" />
          </marker>
        </defs>
        {links.map((l, i) => {
          const sx = l.source.x!, sy = l.source.y!, tx = l.target.x!, ty = l.target.y!;
          const len = Math.hypot(tx - sx, ty - sy) || 1;
          const ex = tx - ((tx - sx) / len) * (l.target.r + 3);
          const ey = ty - ((ty - sy) / len) * (l.target.r + 3);
          const active = hover && (hover.id === l.source.id || hover.id === l.target.id);
          return l.kind === "device" ? (
            <line key={i} x1={sx} y1={sy} x2={tx} y2={ty} stroke="#a78bfa" strokeDasharray="4 4" strokeWidth={1.5} opacity={hover && !active ? 0.15 : 0.7} />
          ) : (
            <line key={i} x1={sx} y1={sy} x2={ex} y2={ey} stroke={active ? "#e2e8f0" : "#64748b"} strokeWidth={1 + 3 * (l.amount / maxAmt)}
              opacity={hover && !active ? 0.12 : 0.75} markerEnd="url(#arrow)" />
          );
        })}
        {nodes.map((n) => (
          <g key={n.id} transform={`translate(${n.x},${n.y})`} onMouseEnter={() => setHover(n)} onMouseLeave={() => setHover(null)} style={{ cursor: "pointer" }}>
            <circle r={n.r} fill={COLORS[n.role] ?? "#94a3b8"} fillOpacity={n.role === "victim" ? 0.55 : 0.9}
              stroke={hover?.id === n.id ? "#fff" : "#0a0f1c"} strokeWidth={2} />
            {n.role !== "victim" && (
              <text y={n.r + 13} textAnchor="middle" fontSize={10.5} fill="#cbd5e1" fontFamily="ui-monospace, monospace">{n.id}</text>
            )}
          </g>
        ))}
      </svg>
      {hover && (
        <div className="tooltip" style={{ left: `${(hover.x! / W) * 100}%`, top: `${(hover.y! / H) * 100}%`, transform: "translate(14px, -50%)" }}>
          <div className="mono" style={{ fontWeight: 700 }}>{hover.id}</div>
          <div className="muted">{hover.role}</div>
          {hover.role !== "victim" && <div>Received {fmtINR(hover.received)}</div>}
        </div>
      )}
    </div>
  );
}
