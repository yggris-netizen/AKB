import { useEffect, useState } from "react";
import { api, errorText } from "../../lib/api";
import { usePrefs } from "../../lib/prefs";
import type { QaItem } from "../../lib/types";
import { Markdown } from "../Markdown";
import { ProviderMeta } from "./Provider";

export function AskTab({ bookId, page }: { bookId: string; page: number }) {
  const { prefs } = usePrefs();
  const [history, setHistory] = useState<QaItem[]>([]);
  const [question, setQuestion] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api.qa(bookId, page, controller.signal).then(setHistory).catch((e) => {
      if ((e as Error).name !== "AbortError") setError(errorText(e));
    });
    return () => controller.abort();
  }, [bookId, page]);

  async function send() {
    if (!question.trim() || running) return;
    setRunning(true);
    setError("");
    try {
      const out = await api.ask({ book_id: bookId, page_num: page, question, local_only: prefs.local_only });
      setHistory(out.history);
      setQuestion("");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="grid gap-4">
      <div className="grid gap-2">
        <label htmlFor="ask" className="text-sm">Вопрос по этой странице</label>
        <textarea
          id="ask"
          className="field"
          rows={3}
          value={question}
          placeholder="Например: почему шаг берётся с минусом?"
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send();
          }}
        />
        <div className="flex items-center gap-3">
          <button type="button" className="btn btn-primary" disabled={!question.trim() || running} onClick={send}>
            {running ? "Ждём ответ…" : "Спросить"}
          </button>
          <span className="text-xs text-muted">Ctrl+Enter отправляет</span>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-line bg-surface p-3 text-sm">
          <p className="font-medium">Ответ не получен</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}

      {history.length === 0 && !error && (
        <p className="text-sm text-muted">Вопросов по этой странице пока нет.</p>
      )}

      <ol className="grid gap-6">
        {[...history].reverse().map((item) => (
          <li key={item.id} className="grid gap-2 border-t border-line pt-4">
            <p className="font-serif font-semibold">{item.question}</p>
            <Markdown>{item.answer_md}</Markdown>
            <ProviderMeta result={{ cached: false, provider: item.provider, model_name: item.model_name }} />
          </li>
        ))}
      </ol>
    </div>
  );
}
