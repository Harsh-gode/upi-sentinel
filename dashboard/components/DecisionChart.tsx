"use client";

import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { TimelinePoint } from "@/lib/api";

const hourLabel = (t: string) => {
  const d = new Date(t.replace(" ", "T"));
  return `${d.getDate()}/${d.getMonth() + 1} ${String(d.getHours()).padStart(2, "0")}:00`;
};

/** Flagged payments (REVIEW / BLOCK) per hour of transaction time. */
export default function DecisionChart({ data }: { data: TimelinePoint[] }) {
  if (!data.length) return <div className="empty">Start the live stream to see traffic.</div>;
  return (
    <ResponsiveContainer width="100%" height={330}>
      <AreaChart data={data} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
        <defs>
          <linearGradient id="gBlock" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#f43f5e" stopOpacity={0.5} />
            <stop offset="100%" stopColor="#f43f5e" stopOpacity={0.02} />
          </linearGradient>
          <linearGradient id="gReview" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#fbbf24" stopOpacity={0.45} />
            <stop offset="100%" stopColor="#fbbf24" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke="#233049" strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="time" tickFormatter={hourLabel} stroke="#5d6984" fontSize={11} minTickGap={40} />
        <YAxis stroke="#5d6984" fontSize={11} allowDecimals={false} />
        <Tooltip
          contentStyle={{ background: "#0b1120", border: "1px solid #233049", borderRadius: 8, fontSize: 12 }}
          labelFormatter={(l) => hourLabel(String(l))}
        />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Area type="monotone" dataKey="REVIEW" stackId="1" stroke="#fbbf24" fill="url(#gReview)" strokeWidth={2} />
        <Area type="monotone" dataKey="BLOCK" stackId="1" stroke="#f43f5e" fill="url(#gBlock)" strokeWidth={2} />
      </AreaChart>
    </ResponsiveContainer>
  );
}
