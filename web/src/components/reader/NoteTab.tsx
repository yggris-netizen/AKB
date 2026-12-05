import { Download } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../../lib/api";
import { useT } from "../../lib/prefs";

export function NoteTab({ bookId, page, initial }: { bookId: string; page: number; initial: string }) {
  const t = useT();
  const [text, setText] = useState(initial);
  const [status, setStatus] = useState<"saved" | "dirty" | "saving" | "error">("saved");
  const [error, setError] = useState("");
  const saved = useRef(initial);
  const latest = useRef(initial);
  const timer = useRef<number | undefined>(undefined);

  async function save() {
    window.clearTimeout(timer.current);
    if (latest.current === saved.current) return;
    const value = latest.current;
    setStatus("saving");
    try {
      await api.saveState(bookId, page, { note_md: value });
      saved.current = value;
      setStatus(latest.current === value ? "saved" : "dirty");
    } catch (e) {
      setStatus("error");
      setError(errorText(e));
    }
  }

  // При уходе со страницы несохранённая заметка отправляется в фоне.
  const flush = useRef(save);
  flush.current = save;
  useEffect(() => {
    return () => {
      void flush.current();
    };
  }, []);

  async function download() {
    try {
      const blob = await api.exportMd(bookId, page);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = t("konspekt_стр{page}.md", { page });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(errorText(e));
    }
  }

  const label = { saved: t("Сохранено"), dirty: t("Есть несохранённые изменения"), saving: t("Сохраняется…"), error: t("Не сохранено") }[status];

  return (
    <div className="grid gap-3">
      <label htmlFor="note" className="text-sm">
        {t("Моя заметка к странице")}
        <span className="block text-xs text-muted">{t("Заметка остаётся у вас и в модель не отправляется.")}</span>
      </label>
      <textarea
        id="note"
        className="field"
        rows={8}
        value={text}
        placeholder={t("Что важно запомнить, что осталось непонятным")}
        onChange={(e) => {
          setText(e.target.value);
          latest.current = e.target.value;
          setStatus("dirty");
          window.clearTimeout(timer.current);
          timer.current = window.setTimeout(save, 1200);
        }}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save();
        }}
      />
      <p className="text-xs text-muted" aria-live="polite">{label}</p>
      {error && <p role="alert" className="text-sm text-warn">{error}</p>}
      <div>
        <button type="button" className="btn" onClick={download}>
          <Download className="size-4" aria-hidden />
          {t("Скачать конспект (.md)")}
        </button>
      </div>
    </div>
  );
}
