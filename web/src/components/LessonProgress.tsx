import type { LessonProgress as Progress } from "../lib/types";

export function verdictClass(v: string): string {
  if (v.startsWith("пройдено")) return "text-accent";
  if (v.startsWith("повторить")) return "text-warn";
  return "text-muted";
}

export function LessonProgress({ progress }: { progress: Progress }) {
  const percent = progress.pages ? Math.round((100 * progress.read) / progress.pages) : 0;
  return (
    <div className="max-w-xl">
      <div
        role="progressbar"
        aria-label="Прочитано страниц"
        aria-valuemin={0}
        aria-valuemax={progress.pages}
        aria-valuenow={progress.read}
        className="h-1.5 overflow-hidden rounded-full bg-line"
      >
        <div className="h-full bg-accent" style={{ width: `${percent}%` }} />
      </div>
      <p className="mt-1.5 text-sm text-muted">
        Страниц: {progress.read} из {progress.pages}. Вопросов оценено: {progress.graded} из {progress.questions}, самооценка {progress.score}%. Часов: {progress.hours}.{" "}
        <span className={verdictClass(progress.verdict)}>{progress.verdict[0].toUpperCase() + progress.verdict.slice(1)}.</span>
      </p>
    </div>
  );
}
