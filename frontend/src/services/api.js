import axios from "axios";

// The frontend talks ONLY to the main backend (/api, proxied by Vite in dev).
const http = axios.create({ baseURL: import.meta.env.VITE_API_BASE || "/api", timeout: 120000 });

const token = import.meta.env.VITE_API_TOKEN;
if (token) http.defaults.headers.common.Authorization = `Bearer ${token}`;

export function errorMessage(err) {
  const d = err?.response?.data;
  if (d?.errors?.length) return d.errors.map((e) => `${e.field}: ${e.message}`).join("; ");
  if (typeof d?.detail === "string") return d.detail;
  if (err?.code === "ERR_NETWORK") return "Cannot reach the ForgeAI API. Is the backend running on port 8000?";
  return err?.message || "Unexpected error";
}

const get = (url, config) => http.get(url, config).then((r) => r.data);
const post = (url, body, config) => http.post(url, body, config).then((r) => r.data);

export const api = {
  health: () => get("/health"),
  dashboard: () => get("/dashboard/stats"),
  tools: () => get("/tools"),
  agents: () => get("/agents"),
  syncAgents: () => post("/agents/sync"),
  agent: (id) => get(`/agents/${id}`),
  configuration: (id) => get(`/agents/${id}/configuration`),
  createAgent: (brief, name) => post("/agents/create", { brief, name: name || null }),
  uploadDocuments: (id, files, onProgress) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    return post(`/agents/${id}/upload-documents`, fd, {
      onUploadProgress: (e) => onProgress && e.total && onProgress(Math.round((100 * e.loaded) / e.total)),
    });
  },
  deleteDocument: (id, docId) => http.delete(`/agents/${id}/documents/${docId}`),
  start: (id, unattended) => post(`/agents/${id}/start`, { unattended }),
  status: (id) => get(`/agents/${id}/status`),
  answers: (id, answers) => post(`/agents/${id}/answers`, { answers }),
  approve: (id, requirements) => post(`/agents/${id}/approve`, { requirements }),
  resume: (id) => post(`/agents/${id}/resume`),
  chat: (id, message, history) => post(`/agents/${id}/chat`, { message, history }),
  evaluation: (id) => get(`/evaluations/${id}`),
  scorecard: (id) => get(`/evaluations/${id}/scorecard`),
  iterations: (id) => get(`/evaluations/${id}/iterations`),
  report: (id) => get(`/reports/${id}`),
  downloadUrl: (id, artifact) => `${http.defaults.baseURL}/reports/${id}/download?artifact=${artifact}`,
  download: async (id, artifact) => {
    const r = await http.get(`/reports/${id}/download`, { params: { artifact }, responseType: "blob" });
    const cd = r.headers["content-disposition"] || "";
    const name = (cd.match(/filename="([^"]+)"/) || [])[1] || `${id}_${artifact}`;
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  },
};
