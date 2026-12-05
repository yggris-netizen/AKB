import { Bookmark, BookmarkCheck, ChevronLeft, ChevronRight, PanelLeftClose, PanelLeftOpen, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { LessonBar } from "../components/reader/LessonBar";
import { PageScan, PageText } from "../components/reader/PageView";
import { TocPanel } from "../components/reader/TocPanel";
import { TutorPanel } from "../components/reader/TutorPanel";
import { Segmented } from "../components/ui/controls";
import { api, errorText } from "../lib/api";
import { usePrefs, useT } from "../lib/prefs";
import { readerHref, rememberReader } from "../lib/router";
import type { PageOut, TocItem } from "../lib/types";
import type { Key } from "../lib/i18n";

type View = "scan" | "text";
const VIEW_KEY = "akb_reader_view";

// Формулы теряются в текстовом слое, поэтому по умолчанию показывается скан страницы.
function loadView(): View {
  try {
    return localStorage.getItem(VIEW_KEY) === "text" ? "text" : "scan";
  } catch {
    return "scan";
  }
}

export function ReaderPage({ bookId, page, lessonId }: { bookId: string; page: number; lessonId: string | null }) {
  const t = useT();
  const { prefs, update } = usePrefs();
  const [data, setData] = useState<PageOut | null>(null);
  const [error, setError] = useState("");
  const [toc, setToc] = useState<TocItem[]>([]);
  const [view, setViewState] = useState<View>(loadView);
  const [jump, setJump] = useState(String(page));
  const [marking, setMarking] = useState(false);

  const setView = (v: View) => {
    setViewState(v);
    try {
      localStorage.setItem(VIEW_KEY, v);
    } catch {
      /* не страшно */
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    api.toc(bookId, controller.signal).then((r) => setToc(r.items)).catch(() => setToc([]));
    return () => controller.abort();
  }, [bookId]);

  useEffect(() => {
    const controller = new AbortController();
    setJump(String(page));
    setError("");
    api
      .page(bookId, page, controller.signal)
      .then((p) => {
        setData(p);
        rememberReader(bookId, page);
      })
      .catch((e) => {
        if ((e as Error).name !== "AbortError") {
          setData(null);
          setError(errorText(e));
        }
      });
    return () => controller.abort();
  }, [bookId, page]);

  const count = data?.page_count ?? 0;
  const go = useCallback(
    (n: number) => {
      if (!Number.isFinite(n) || n < 1 || (count && n > count) || n === page) return;
      window.location.hash = readerHref(bookId, n, lessonId);
    },
    [bookId, count, page, lessonId],
  );

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (!e.altKey || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.key === "ArrowLeft") go(page - 1);
      if (e.key === "ArrowRight") go(page + 1);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, page]);

  async function toggleBookmark() {
    if (!data) return;
    setMarking(true);
    try {
      const state = await api.saveState(bookId, page, { bookmarked: !data.state.bookmarked });
      setData({ ...data, state });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setMarking(false);
    }
  }

  const warnings: Key[] = [];
  if (data) {
    if (data.is_toc_or_index) warnings.push("Страница похожа на оглавление, указатель или список литературы.");
    if (data.quality === "garbled") warnings.push("У текста этой страницы дефекты распознавания. Сверяйтесь со сканом.");
    if (data.quality === "empty") warnings.push("На странице почти нет текста: возможно, это рисунок или скан.");
    if (data.book.has_defects) warnings.push("У книги есть дефекты текстового слоя.");
  }

  return (
    <div className="reader" data-focus={prefs.focus_reading}>
      {!prefs.focus_reading && <TocPanel bookId={bookId} items={toc} page={page} lessonId={lessonId} />}

      <section aria-label={t("Страница книги")} className="min-w-0 px-5 pb-10">
        <div className="sticky top-14 z-10 -mx-5 border-b border-line bg-bg px-5 pt-4 pb-3 lg:top-0">
          <p className="text-sm">
            <a className="text-muted underline-offset-4 hover:text-fg hover:underline" href="#/">{t("Библиотека")}</a>
          </p>
          <h1 className="mt-1 line-clamp-2 font-serif text-xl leading-snug font-semibold" title={data?.book.title}>
            {data?.book.title ?? t("Книга")}
          </h1>
          {data?.chapter_title && <p className="mt-0.5 line-clamp-1 text-sm text-muted">{data.chapter_title}</p>}

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button type="button" className="btn btn-quiet btn-icon" aria-label={t(prefs.focus_reading ? "Показать оглавление" : "Скрыть оглавление (фокус на чтении)")} title={t(prefs.focus_reading ? "Показать оглавление" : "Фокус на чтении")} onClick={() => update({ focus_reading: !prefs.focus_reading })}>
              {prefs.focus_reading ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
            </button>
            <button type="button" className="btn" disabled={page <= 1} onClick={() => go(page - 1)} title="Alt+←">
              <ChevronLeft className="size-4" aria-hidden />
              {t("Назад")}
            </button>
            <form
              className="flex items-center gap-2 text-sm"
              onSubmit={(e) => {
                e.preventDefault();
                go(Number(jump));
              }}
            >
              <label className="sr-only" htmlFor="jump">{t("Номер страницы")}</label>
              <input id="jump" className="field w-[4.5rem] text-center tabular-nums" inputMode="numeric" value={jump} onChange={(e) => setJump(e.target.value.replace(/\D/g, ""))} onBlur={() => go(Number(jump))} />
              <span className="text-muted">{t("из {count}", { count: count || "…" })}</span>
            </form>
            <button type="button" className="btn" disabled={!count || page >= count} onClick={() => go(page + 1)} title="Alt+→">
              {t("Вперёд")}
              <ChevronRight className="size-4" aria-hidden />
            </button>
            <button type="button" className="btn" disabled={!data || marking} aria-pressed={data?.state.bookmarked ?? false} onClick={toggleBookmark}>
              {data?.state.bookmarked ? <BookmarkCheck className="size-4 text-accent" aria-hidden /> : <Bookmark className="size-4" aria-hidden />}
              {data?.state.bookmarked ? t("В закладках") : t("В закладки")}
            </button>
            <Segmented
              label={t("Вид страницы")}
              value={view}
              onChange={setView}
              options={[
                { value: "scan", label: t("Скан") },
                { value: "text", label: t("Текст") },
              ]}
            />
          </div>

          {lessonId && <LessonBar key={lessonId} lessonId={lessonId} bookId={bookId} page={page} />}

          {warnings.length > 0 && (
            <ul role="status" className="mt-3 grid gap-1 text-sm text-warn">
              {warnings.map((w) => (
                <li key={w} className="flex items-start gap-2">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                  {t(w)}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="mt-5">
          {error && (
            <div role="alert" className="max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
              <p className="font-medium">{t("Страница не открылась")}</p>
              <p className="mt-1 text-muted">{error}</p>
            </div>
          )}
          {data && (view === "scan" ? <PageScan bookId={bookId} page={page} title={data.book.title} /> : <PageText text={data.text} />)}
        </div>
      </section>

      {data ? (
        <TutorPanel bookId={bookId} page={page} note={data.state.note_md} />
      ) : (
        <section aria-label={t("Репетитор")} className="border-t border-line px-5 py-6 text-sm text-muted lg:border-t-0 lg:border-l">
          {error ? t("Репетитор недоступен, пока страница не открыта.") : t("Загрузка…")}
        </section>
      )}
    </div>
  );
}
