import { Bar, BarChart, CartesianGrid, LabelList, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

// Single-series charts use one validated categorical slot; text stays in text inks.
const SERIES = "#257de0";
const GRID = "#e2e8f0";
const AXIS = "#64748b";
const tick = { fill: AXIS, fontSize: 12 };

function Tip({ active, payload, label, render }) {
  if (!active || !payload?.length) return null;
  return <div className="card px-3 py-2 text-xs text-ink-800 shadow-md">{render(payload[0].payload, label)}</div>;
}

/** Score per iteration with the pass threshold. */
export function IterationScoreChart({ data, threshold = 85 }) {
  const rows = data.map((d) => ({ ...d, name: d.iteration === 0 ? "Baseline" : `Iter ${d.iteration}` }));
  return (
    <div className="h-64 w-full">
      <ResponsiveContainer>
        <LineChart data={rows} margin={{ top: 20, right: 24, bottom: 4, left: -8 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="name" tick={tick} axisLine={{ stroke: GRID }} tickLine={false} />
          <YAxis domain={[0, 100]} tick={tick} axisLine={false} tickLine={false} unit="%" width={48} />
          <ReferenceLine y={threshold} stroke={AXIS} strokeDasharray="4 4" label={{ value: `threshold ${threshold}%`, position: "insideTopRight", fill: AXIS, fontSize: 11 }} />
          <Tooltip
            cursor={{ stroke: AXIS, strokeDasharray: "3 3" }}
            content={
              <Tip
                render={(d) => (
                  <>
                    <div className="font-medium">{d.name}</div>
                    <div>
                      Score {d.score}% ({d.passed}/{d.total})
                    </div>
                    {d.label && <div className="text-ink-500">{d.label}</div>}
                  </>
                )}
              />
            }
          />
          <Line type="monotone" dataKey="score" stroke={SERIES} strokeWidth={2} dot={{ r: 4, fill: SERIES, stroke: "#fff", strokeWidth: 2 }} activeDot={{ r: 6 }}>
            <LabelList dataKey="score" position="top" formatter={(v) => `${v}%`} style={{ fill: "#0f172a", fontSize: 11 }} />
          </Line>
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

const CLASS_LABEL = { retrieval_miss: "Retrieval miss", prompt_defect: "Prompt defect", hallucination: "Hallucination", wrong_refusal: "Wrong refusal" };

/** Failure counts per category (one series, category on the axis). */
export function FailureClassChart({ counts }) {
  const rows = Object.keys(CLASS_LABEL).map((k) => ({ cls: k, name: CLASS_LABEL[k], count: counts?.[k] || 0 }));
  return (
    <div className="h-52 w-full">
      <ResponsiveContainer>
        <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 32, bottom: 4, left: 8 }} barCategoryGap={8}>
          <CartesianGrid stroke={GRID} horizontal={false} />
          <XAxis type="number" allowDecimals={false} tick={tick} axisLine={false} tickLine={false} />
          <YAxis type="category" dataKey="name" tick={tick} axisLine={false} tickLine={false} width={110} />
          <Tooltip cursor={{ fill: "#f1f5f9" }} content={<Tip render={(d) => `${d.name}: ${d.count} failing case(s)`} />} />
          <Bar dataKey="count" fill={SERIES} radius={[0, 4, 4, 0]} maxBarSize={22}>
            <LabelList dataKey="count" position="right" style={{ fill: "#0f172a", fontSize: 12 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Prompt tournament: score per candidate prompt. */
export function TournamentChart({ candidates }) {
  // Recharts spreads each data row onto the SVG shape, so a row field named `style`
  // (the candidate's prompt style) would become an invalid React `style` prop.
  const rows = (candidates || []).map((c) => ({ variant: c.style, score: c.score, passed: c.passed, total: c.total }));
  return (
    <div className="h-48 w-full">
      <ResponsiveContainer>
        <BarChart data={rows} margin={{ top: 20, right: 16, bottom: 4, left: -8 }} barCategoryGap="30%">
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="variant" tick={tick} axisLine={{ stroke: GRID }} tickLine={false} />
          <YAxis domain={[0, 100]} unit="%" tick={tick} axisLine={false} tickLine={false} width={48} />
          <Tooltip cursor={{ fill: "#f1f5f9" }} content={<Tip render={(d) => `${d.variant}: ${d.score}% (${d.passed}/${d.total})`} />} />
          <Bar dataKey="score" fill={SERIES} radius={[4, 4, 0, 0]} maxBarSize={56}>
            <LabelList dataKey="score" position="top" formatter={(v) => `${v}%`} style={{ fill: "#0f172a", fontSize: 12 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export { CLASS_LABEL };
