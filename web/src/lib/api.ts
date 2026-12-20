import type { AskOut, BookList, GoldenCandidate, GoldenGenerated, GoldenItem, GoldenList, GoldenUsage, DraftProgram, ProgramPreview, SavedProgram, LessonChanges, LessonDetail, Marked, Mode, Overview, PageOut, PageState, Prefs, Programs, QaItem, SearchOut, IntakeDetail, IntakeJob, LoadPlan, StagedFile, Style, TocItem, TutorOut, VoiceLanguage, VoiceModel } from "./types";
import { serverText, tr, type Lang } from "./i18n";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";
const TOKEN_KEY = "akb_token";

export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setToken(value: string): void {
  try {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* без хранилища токен живёт до перезагрузки страницы */
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public details: string[] = []) {
    super(message);
  }
}

async function send(path: string, init: RequestInit = {}, signal?: AbortSignal): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("X-AKB-Token", token);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch(`${BASE}/api/v1${path}`, { ...init, headers, signal });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError(0, tr("Нет связи с API"));
  }
  if (!response.ok) {
    let detail = response.statusText;
    let details: string[] = [];
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (body.detail?.message) {
        detail = body.detail.message;
        details = Array.isArray(body.detail.errors) ? body.detail.errors : [];
      } else detail = JSON.stringify(body.detail);
    } catch {
      /* тело не JSON */
    }
    throw new ApiError(response.status, serverText(detail), details.map((d) => serverText(d)));
  }
  return response;
}

const json = async <T,>(path: string, init?: RequestInit, signal?: AbortSignal) =>
  (await send(path, init, signal)).json() as Promise<T>;

export interface BookQuery {
  q: string;
  language: string;
  excludeDefects: boolean;
  limit: number;
}

export const api = {
  books: (query: BookQuery, signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(query.limit) });
    if (query.q.trim()) params.set("q", query.q.trim());
    if (query.language) params.set("language", query.language);
    if (query.excludeDefects) params.set("exclude_defects", "true");
    return json<BookList>(`/books?${params}`, undefined, signal);
  },
  page: (bookId: string, page: number, signal?: AbortSignal) =>
    json<PageOut>(`/books/${encodeURIComponent(bookId)}/pages/${page}`, undefined, signal),
  coverBlob: async (bookId: string, signal?: AbortSignal) =>
    (await send(`/books/${encodeURIComponent(bookId)}/cover`, {}, signal)).blob(),
  toc: (bookId: string, signal?: AbortSignal) =>
    json<{ items: TocItem[] }>(`/books/${encodeURIComponent(bookId)}/toc`, undefined, signal),
  pageImage: async (bookId: string, page: number, signal?: AbortSignal) =>
    (await send(`/books/${encodeURIComponent(bookId)}/pages/${page}/pdf-page`, {}, signal)).blob(),
  cachedExplanation: async (bookId: string, page: number, mode: Mode, style: Style | null, language: Lang, signal?: AbortSignal) => {
    const params = `?language=${language}${style ? `&style=${style}` : ""}`;
    return json<TutorOut | null>(`/books/${encodeURIComponent(bookId)}/pages/${page}/explanations/${mode}${params}`, undefined, signal);
  },
  explain: (
    body: { book_id: string; page_num: number; mode: Mode; force_refresh: boolean; style_hint: Style | null; local_only: boolean; language: Lang },
    signal?: AbortSignal,
  ) => json<TutorOut>("/tutor/explain", { method: "POST", body: JSON.stringify(body) }, signal),
  ask: (body: { book_id: string; page_num: number; question: string; local_only: boolean; language: Lang }, signal?: AbortSignal) =>
    json<AskOut>("/tutor/ask", { method: "POST", body: JSON.stringify(body) }, signal),
  qa: (bookId: string, page: number, signal?: AbortSignal) =>
    json<QaItem[]>(`/books/${encodeURIComponent(bookId)}/pages/${page}/qa`, undefined, signal),
  saveState: (bookId: string, page: number, patch: { note_md?: string; bookmarked?: boolean }) =>
    json<PageState>(`/books/${encodeURIComponent(bookId)}/pages/${page}/state`, { method: "PUT", body: JSON.stringify(patch) }),
  exportMd: async (bookId: string, page: number) =>
    (await send(`/books/${encodeURIComponent(bookId)}/pages/${page}/export.md`)).blob(),
  search: (
    body: { query: string; language: string | null; book_id: string | null; exclude_toc_and_index: boolean; top_k: number },
    signal?: AbortSignal,
  ) => json<SearchOut>("/search", { method: "POST", body: JSON.stringify(body) }, signal),
  compare: (
    body: { query: string; items: { book_id: string; page_num: number }[]; local_only: boolean; language: Lang },
    signal?: AbortSignal,
  ) => json<TutorOut>("/tutor/compare", { method: "POST", body: JSON.stringify(body) }, signal),
  bookmarks: (bookId?: string, signal?: AbortSignal) =>
    json<Marked[]>(bookId ? `/bookmarks?book_id=${encodeURIComponent(bookId)}` : "/bookmarks", undefined, signal),
  programs: (signal?: AbortSignal) => json<Programs>("/programs", undefined, signal),
  activateProgram: (id: string) =>
    json<Programs>(`/programs/${encodeURIComponent(id)}/activate`, { method: "POST" }),
  deleteProgram: (id: string) =>
    json<Programs>(`/programs/${encodeURIComponent(id)}`, { method: "DELETE" }),
  overview: (signal?: AbortSignal) => json<Overview>("/learning/overview", undefined, signal),
  lesson: (id: string, signal?: AbortSignal) =>
    json<LessonDetail>(`/learning/lessons/${encodeURIComponent(id)}`, undefined, signal),
  saveLesson: (id: string, changes: LessonChanges) =>
    json<LessonDetail>(`/learning/lessons/${encodeURIComponent(id)}/state`, { method: "PUT", body: JSON.stringify(changes) }),
  report: (signal?: AbortSignal) => json<{ text: string }>("/learning/report", undefined, signal),
  voiceStatus: (signal?: AbortSignal) => json<{ installed: boolean }>("/voice", undefined, signal),
  transcribe: (audio: Blob, model: VoiceModel, language: VoiceLanguage) =>
    json<{ text: string }>(`/voice/transcribe?model=${model}&language=${language}`, {
      method: "POST",
      body: audio,
      headers: { "Content-Type": audio.type || "application/octet-stream" },
    }),
  goldenLists: (signal?: AbortSignal) => json<GoldenItem[]>("/golden", undefined, signal),
  golden: (id: string, signal?: AbortSignal) => json<GoldenList>(`/golden/${encodeURIComponent(id)}`, undefined, signal),
  deleteGolden: (id: string) => json<{ removed: string }>(`/golden/${encodeURIComponent(id)}`, { method: "DELETE" }),
  goldenUsage: (signal?: AbortSignal) => json<GoldenUsage>("/golden/usage", undefined, signal),
  generateGolden: (body: { topic: string; level: string; count: number }, signal?: AbortSignal) =>
    json<GoldenGenerated>("/golden/generate", { method: "POST", body: JSON.stringify(body) }, signal),
  saveGoldenDraft: (body: { topic: string; level: string; provider: string; entries: GoldenCandidate[] }) =>
    json<GoldenList>("/golden/drafts", { method: "POST", body: JSON.stringify(body) }),
  previewProgram: (body: { topic: string; level: string; lessons: number; book_ids: string[] }, signal?: AbortSignal) =>
    json<ProgramPreview>("/program-builder/preview", { method: "POST", body: JSON.stringify(body) }, signal),
  saveProgram: (body: { program_id: string; title: string; program: DraftProgram }) =>
    json<SavedProgram>("/program-builder/save", { method: "POST", body: JSON.stringify(body) }),
  manualUploads: (signal?: AbortSignal) => json<StagedFile[]>("/acquisition/manual", undefined, signal),
  uploadPdf: (file: File) =>
    json<StagedFile>(`/acquisition/manual/upload?filename=${encodeURIComponent(file.name)}`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/pdf" },
    }),
  rejectUpload: (sha: string) => json<StagedFile>(`/acquisition/manual/${sha}/reject`, { method: "POST" }),
  removeUpload: (sha: string) => json<{ removed: string }>(`/acquisition/manual/${sha}`, { method: "DELETE" }),
  sendToIntake: (sha: string) =>
    json<{ job_id: string; created: boolean }>(`/intake/from-upload/${sha}`, { method: "POST" }),
  loadPlan: (jobId: string) => json<LoadPlan>(`/intake/jobs/${encodeURIComponent(jobId)}/load-plan`),
  loadBook: (jobId: string, sha256: string) =>
    json<{ started: boolean }>(`/intake/jobs/${encodeURIComponent(jobId)}/load`, { method: "POST", body: JSON.stringify({ sha256, confirm: true }) }),
  intakeJobs: (signal?: AbortSignal) => json<IntakeJob[]>("/intake/jobs", undefined, signal),
  removeIntakeJob: (jobId: string) =>
    json<{ removed: string }>(`/intake/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" }),
  cleanupIntake: () => json<{ removed: string[] }>("/intake/jobs/cleanup", { method: "POST" }),
  intakeJob: (jobId: string, signal?: AbortSignal) => json<IntakeDetail>(`/intake/jobs/${encodeURIComponent(jobId)}`, undefined, signal),
  putIntakeOverride: (jobId: string, kind: "metadata" | "structure" | "package", body: Record<string, unknown>) =>
    json<{ saved: Record<string, unknown> }>(`/intake/jobs/${encodeURIComponent(jobId)}/override/${kind}`, { method: "PUT", body: JSON.stringify(body) }),
  runIntake: (jobId: string) => json<{ status: string }>(`/intake/jobs/${encodeURIComponent(jobId)}/run`, { method: "POST" }),
  prefs: () => json<Prefs>("/prefs"),
  savePrefs: (prefs: Prefs) => json<Prefs>("/prefs", { method: "PUT", body: JSON.stringify(prefs) }),
  resetPrefs: () => json<Prefs>("/prefs", { method: "DELETE" }),
};

export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0) return tr("Нет связи с API. Запустите сервер: python -m uvicorn akb.api:app");
    if (error.details.length) return `${error.message}: ${error.details.join("; ")}`;
    if (error.status === 401) return tr("Сервер просит токен. Введите его в настройках, раздел «Подключение».");
    return error.message;
  }
  return tr("Неизвестная ошибка");
}
