import { AlertTriangle, CheckCircle2, CircleSlash, MinusCircle } from "lucide-react";

const S = {
  supported: { icon: CheckCircle2, cls: "text-emerald-700", label: "Supported" },
  partial: { icon: MinusCircle, cls: "text-amber-700", label: "Partial" },
  unsupported: { icon: CircleSlash, cls: "text-red-700", label: "Unsupported" },
};

export default function GroundabilityTable({ report }) {
  if (!report) return null;
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-700">{report.summary}</p>
      {report.injection_warnings?.length > 0 && (
        <div className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <div>
            Instruction-like text found in {report.injection_warnings.map((w) => w.document).join(", ")}. It is treated as untrusted data and cannot override the agent's
            instructions.
          </div>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-ink-200 text-left text-xs text-ink-500">
              <th className="py-2 pr-3 font-medium">Requested topic</th>
              <th className="py-2 pr-3 font-medium">Status</th>
              <th className="py-2 pr-3 font-medium">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {report.topics.map((t) => {
              const s = S[t.status] || S.unsupported;
              const Icon = s.icon;
              return (
                <tr key={t.topic} className="border-b border-ink-100 align-top">
                  <td className="py-2.5 pr-3 font-medium text-ink-900">{t.topic}</td>
                  <td className={`py-2.5 pr-3 whitespace-nowrap ${s.cls}`}>
                    <span className="inline-flex items-center gap-1">
                      <Icon className="h-4 w-4" /> {s.label}
                    </span>
                  </td>
                  <td className="py-2.5 pr-3 text-xs text-ink-600">
                    {t.evidence?.length ? (
                      t.evidence.slice(0, 2).map((e, i) => (
                        <div key={i} className="mb-1">
                          <span className="font-medium text-ink-700">
                            {e.document}
                            {e.page ? ` p.${e.page}` : ""}
                          </span>{" "}
                          {e.verified ? <span className="text-emerald-700">(verified)</span> : <span className="text-red-700">(unverified)</span>} — “{e.quote}”
                        </div>
                      ))
                    ) : (
                      <span className="text-ink-400">no evidence</span>
                    )}
                    {t.note && <div className="mt-0.5 text-ink-500">{t.note}</div>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
