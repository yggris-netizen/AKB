export type Theme = "dark" | "light" | "sepia";
export type Mode = "simple" | "formulas_code" | "self_check";
export type Style = "concise" | "analogies" | "rigorous";

export interface Prefs {
  theme: Theme;
  font_family: "sans" | "serif" | "mono";
  font_size: number;
  line_height: number;
  text_max_width: number;
  split: "65/35" | "55/45" | "50/50";
  focus_reading: boolean;
  button_size: number;
  border_width: number;
  field_height: number;
  hide_toc_in_search: boolean;
  default_mode: Mode;
  default_style: Style | null;
  show_provider: boolean;
  local_only: boolean;
  voice_model: VoiceModel;
  voice_language: VoiceLanguage;
  ui_language: "ru" | "en";
}

export type VoiceModel = "base" | "small" | "medium";
export type VoiceLanguage = "ru" | "en" | "auto";

export interface Book {
  book_id: string;
  title: string;
  authors: string;
  year: number | null;
  language: string;
  quality_status: string;
  has_defects: boolean;
  bookmarks: number;
  notes: number;
}

export interface BookList {
  total: number;
  limit: number;
  offset: number;
  items: Book[];
}

export interface TocItem {
  level: number;
  title: string;
  page: number;
}

export interface PageState {
  note_md: string;
  bookmarked: boolean;
  updated_at: string | null;
}

export interface PageOut {
  book: Book;
  page_num: number;
  page_count: number;
  chapter_title: string;
  text: string;
  prev_tail: string;
  next_head: string;
  quality: string;
  is_toc_or_index: boolean;
  state: PageState;
}

export interface TutorOut {
  content: string;
  provider: string;
  model_name: string;
  cached: boolean;
  updated_at: string | null;
  skipped: string[];
  pages: number[];
  mode: string | null;
  style: string | null;
}

export interface QaItem {
  id: number;
  question: string;
  answer_md: string;
  provider: string;
  model_name: string;
  created_at: string;
}

export interface AskOut {
  answer: TutorOut;
  history: QaItem[];
}

export interface SearchHit {
  book_id: string;
  book_title: string;
  author: string;
  page_num: number;
  chapter_title: string;
  snippet: string;
  score: number;
  is_toc_or_index: boolean;
}

export interface SearchOut {
  hits: SearchHit[];
  vector_used: boolean;
  hidden: number;
}

export interface Marked {
  book_id: string;
  book_title: string;
  authors: string;
  page_num: number;
  bookmarked: boolean;
  note_md: string;
  updated_at: string | null;
}

export interface Reading {
  book_code: string;
  book_name: string;
  book_id: string | null;
  page_from: number;
  page_to: number;
  kind: string;
}

export interface LessonProgress {
  read: number;
  pages: number;
  graded: number;
  questions: number;
  score: number;
  hours: number;
  practice_done: boolean;
  verdict: string;
  updated: string | null;
}

export interface Lesson {
  id: string;
  group: string;
  title: string;
  hours: number;
  practice: string;
  questions: number;
  readings: Reading[];
  progress: LessonProgress | null;
}

export interface Overview {
  version: string | null;
  has_program: boolean;
  has_progress: boolean;
  lessons: Lesson[];
}

export type Grade = "верно" | "частично" | "неверно";

export interface Question {
  index: number;
  text: string;
  reference: string;
  pages: string;
  note: string;
}

export interface LessonState {
  read: string[];
  answers: Record<string, string>;
  grades: Record<string, Grade>;
  hours: number;
  practice_done: boolean;
  notes: string;
  updated: string | null;
}

export interface LessonDetail {
  lesson: Lesson;
  questions: Question[];
  state: LessonState;
}

export interface LessonChanges {
  pages?: Record<string, boolean>;
  answers?: Record<string, string>;
  grades?: Record<string, Grade | null>;
  hours?: number;
  practice_done?: boolean;
  notes?: string;
}

export interface ProgramInfo {
  id: string;
  title: string;
  domain: string;
  level: string;
  status: string; // active | draft | archived
  created_at: string | null;
  available: boolean;
  active: boolean;
}

export interface Programs {
  active: string;
  items: ProgramInfo[];
}

export interface StagedFile {
  sha256: string;
  original_name: string;
  size: number;
  uploaded_at: string;
  status: string; // ready | duplicate | needs_ocr | unreadable | sent_to_inbox | rejected
  route: string;
  reason: string;
  pages: number;
  text_ratio: number;
  facts: Record<string, unknown>;
  duplicate_of: { book_id: string; title: string; authors: string } | null;
  inbox_name: string | null;
}

export interface GoldenEntry {
  id: string;
  title: string;
  authors: string;
  language: string;
  role: string; // core | deepening | reference
  topic: string;
  why: string;
  status: string; // in_base | open_check | need_get
  license_note: string;
  book_id: string | null;
  base_title: string | null;
  base_authors: string | null;
  check?: string;
  source?: string;
  source_url?: string;
}

export interface GoldenList {
  id: string;
  title: string;
  audience: string;
  note: string;
  status: string; // draft | reviewed
  summary: { in_base: number; open_check: number; need_get: number; total: number };
  entries: GoldenEntry[];
}

export interface GoldenItem {
  id: string;
  title: string;
  status: string;
  total: number;
  in_base: number;
}

export interface GoldenCandidate {
  id: string;
  title: string;
  original_title: string;
  authors: string;
  year: number | null;
  language: string;
  role: string;
  topic: string;
  why: string;
  check: string;
  source: string;
  source_url: string;
  check_note: string;
  found_title: string;
  found_year: number | null;
  in_base: boolean;
  book_id: string | null;
  base_title: string | null;
}

export interface GoldenGenerated {
  topic: string;
  level: string;
  provider: string;
  cloud: boolean;
  dropped: number;
  cloud_left: number;
  summary: { confirmed: number; weak: number; not_found: number; unchecked: number; in_base: number };
  entries: GoldenCandidate[];
}

export interface GoldenUsage {
  limit: number;
  used: number;
  left: number;
}

export interface DraftReading {
  book: string;
  from: number;
  to: number;
  kind: string;
}

export interface DraftLesson {
  id: string;
  group: string;
  title: string;
  hours: number;
  readings: DraftReading[];
  practice: string;
  questions: { text: string }[];
}

export interface DraftProgram {
  version: string;
  status: string;
  topic: string;
  level: string;
  books: Record<string, string[]>;
  lessons: DraftLesson[];
  [key: string]: unknown;
}

export interface ProgramPreview {
  program: DraftProgram;
  warnings: string[];
  provider: string;
  cloud: boolean;
  cloud_left: number;
  summary: { lessons: number; readings: number; from_search: number };
}

export interface SavedProgram {
  id: string;
  title: string;
  status: string;
  lessons: number;
}

// Состояние загрузки книги в базу: этапы, процент, оценка остатка (eta, секунды, null если неизвестна).
export interface LoadState {
  status: string; // running | done | failed
  stage: string;
  message: string;
  book_id: string;
  percent: number;
  elapsed: number;
  eta: number | null;
  stage_index: number;
  stages_total: number;
  stages: { name: string; state: "done" | "running" | "failed" | "pending"; seconds: number | null }[];
  log: { t: number; event: string; stage?: string; message?: string }[];
}

// Приём PDF (pdfflow), черновик: ответы /api/v1/intake.
export interface IntakeJob {
  job_id: string;
  sha256: string | null; // тот же, что у загруженного файла
  label: string;
  status: string;
  reason: string;
  created_at: string;
  updated_at: string;
  package_status: string | null; // ready | blocked | null
  blockers: string[];
  warnings: number;
  title: string | null;
  in_base: string | null; // book_id, если файл уже есть в базе
  removable: boolean; // можно перенести в карантин
  load: LoadState | null; // загрузка в базу
}

export interface LoadPlan {
  ok: boolean;
  problems: string[];
  book_id: string | null;
  sha256: string | null;
  resume: boolean;
  title: string;
  authors: string[];
  year: number | null;
  language: string;
  pages: number | null;
  backup_mb: number;
  free_mb: number;
}

export interface IntakePackage {
  status: string;
  blockers: { code: string; message: string }[];
  warnings: string[];
}

export interface IntakeDetail {
  draft: boolean;
  job: IntakeJob;
  stages: Record<string, unknown>;
  package: IntakePackage | null;
  package_error: string | null;
  metadata: Record<string, { value?: unknown; source?: string; confidence?: string }>;
  metadata_error: string | null;
  overrides: {
    metadata?: Record<string, unknown>;
    structure?: Record<string, unknown>;
    package?: Record<string, unknown>;
  };
}
