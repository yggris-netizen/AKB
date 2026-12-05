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
