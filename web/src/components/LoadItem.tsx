import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../lib/api";
import { serverText, type T } from "../lib/i18n";
import { useT } from "../lib/prefs";
import { readerHref } from "../lib/router";
import type { IntakeJob, LoadPlan, LoadState } from "../lib/types";


function stageText(stage: string, t: T): string {
  switch (stage) {
    case "backup": return t("бэкап базы");
    case "copy": return t("копия в библиотеку");
    case "extract": return t("извлечение текста");
    case "enrich": return t("тема и уровень");
    case "store": return t("запись в базу");
    case "index": return t("индексация");
    default: return stage;
  }
}

function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

function logLine(entry: LoadState["log"][number], t: T): string {
  const time = new Date(entry.t * 1000).toLocaleTimeString();
  if (entry.event === "stage") return `${time}  ${t("Этап: {stage}", { stage: stageText(entry.stage ?? "", t) })}`;
  if (entry.event === "done") return `${time}  ${t("Загружена в базу")}`;
  return `${time}  ${t("Ошибка на стадии «{stage}»: {message}", { stage: stageText(entry.stage ?? "", t), message: serverText(entry.message ?? "") })}`;
}

function notify(title: string, body: string) {
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "granted") new Notification(title, { body });
  } catch {
    /* уведомления недоступны: страница и так показывает результат */
  }
}

function Progress({ load }: { load: LoadState }) {
  const t = useT();
  const [, setNow] = useState(0);
  const seen = useRef({ key: "", at: Date.now() });
  const key = `${load.elapsed}:${load.percent}`;
  if (seen.current.key !== key) seen.current = { key, at: Date.now() };
  useEffect(() => {
    const id = window.setInterval(() => setNow((n) => n + 1), 1000);
    return () => window.clearInterval(id);
  }, []);
  const skew = Math.floor((Date.now() - seen.current.at) / 1000);
  const elapsed = load.elapsed + skew;
  const eta = load.eta === null ? null : Math.max(0, load.eta - skew);
  return (
    <div role="status" className="mt-3">
      <div className="flex items-baseline justify-between gap-4">
        <p className="num text-3xl font-semibold">{load.percent}%</p>
        <p className="num text-xs text-muted">
          {t("прошло {time}", { time: clock(elapsed) })}
          {eta !== null && <>{" · "}{t("осталось ≈ {time}", { time: clock(eta) })}</>}
        </p>
      </div>
      <div className="progress mt-2" aria-hidden><span style={{ width: `${load.percent}%` }} /></div>
      <p className="num mt-1 text-xs text-muted">
        {t("Этап {n} из {total}", { n: load.stage_index, total: load.stages_total })}{" · "}{stageText(load.stage, t)}
      </p>
      <StageList load={load} />
    </div>
  );
}

function StageList({ load }: { load: LoadState }) {
  const t = useT();
  return (
    <ol className="mt-3 grid gap-1 text-sm sm:grid-cols-2">
      {(load.stages ?? []).map((row) => (
        <li key={row.name} className={`flex items-center justify-between gap-3 ${row.state === "pending" ? "text-muted" : ""}`}>
          <span>
            <span aria-hidden className="num mr-2 inline-block w-4 text-center">{row.state === "done" ? "✓" : row.state === "running" ? "›" : row.state === "failed" ? "✕" : "·"}</span>
            {stageText(row.name, t)}
          </span>
          <span className="num text-xs text-muted">{row.seconds === null ? "" : clock(row.seconds)}</span>
        </li>
      ))}
    </ol>
  );
}

function Journal({ load }: { load: LoadState }) {
  const t = useT();
  if (!load.log?.length) return null;
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer text-muted">{t("Журнал загрузки")}</summary>
      <pre className="num mt-2 overflow-x-auto whitespace-pre-wrap text-xs text-muted">{load.log.map((e) => logLine(e, t)).join("\n")}</pre>
    </details>
  );
}

export function LoadItem({ job, onChanged }: { job: IntakeJob; onChanged: () => void }) {
  const t = useT();
  const [plan, setPlan] = useState<LoadPlan | null>(null);
  const [rights, setRights] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = job.load;
  const running = load?.status === "running";
  const done = load?.status === "done";
  const previous = useRef(load?.status);
  useEffect(() => {
    if (previous.current === "running" && load?.status === "done") notify(t("Книга загружена в базу"), job.title ?? job.label);
    if (previous.current === "running" && load?.status === "failed") notify(t("Загрузка не удалась"), job.title ?? job.label);
    previous.current = load?.status;
  }, [load?.status, job.title, job.label, t]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="border-t border-line py-4 first:border-t-0">
      <h3 className="font-serif text-lg font-semibold break-all">{job.title ?? job.label}</h3>
      {running && load && <Progress load={load} />}
      {done && load && (
        <div className="mt-1">
          <p className="text-sm">
            {t("Загружена в базу")}{" · "}
            <span className="num text-muted">{clock(load.elapsed ?? 0)}</span>{" · "}
            <a className="underline" href={readerHref(load.book_id, 1)}>{t("Открыть книгу")}</a>
          </p>
          <Journal load={load} />
        </div>
      )}
      {!load && job.in_base && <p className="mt-1 text-sm text-muted">{t("уже в базе")}</p>}
      {load?.status === "failed" && (
        <div className="mt-1">
          <p role="alert" className="text-sm">{t("Ошибка на стадии «{stage}»: {message}", { stage: stageText(load.stage, t), message: serverText(load.message) })}</p>
          <StageList load={load} />
          <Journal load={load} />
        </div>
      )}
      {running && load && <Journal load={load} />}

      {!running && !done && !(job.in_base && !load) && (
        <button type="button" className="btn mt-3" disabled={busy} onClick={() => void run(async () => { setRights(false); setPlan(await api.loadPlan(job.job_id)); })}>
          {t("Пробный прогон")}
        </button>
      )}
      {plan && !running && !done && (
        <div className="mt-3 rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">{plan.title}</p>
          <p className="text-muted">
            {[plan.authors.join(", "), plan.year, plan.language, plan.pages ? t("{pages} стр.", { pages: plan.pages }) : ""].filter(Boolean).join(" · ")}
          </p>
          <p className="mt-1 text-muted">{t("Бэкап перед загрузкой: {mb} МБ, свободно: {free} МБ", { mb: plan.backup_mb, free: plan.free_mb })}</p>
          {plan.problems.length > 0 ? (
            <ul className="mt-2 list-disc pl-5">{plan.problems.map((p) => <li key={p}>{serverText(p)}</li>)}</ul>
          ) : (
            <>
              <label className="mt-3 flex cursor-pointer items-center gap-2">
                <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={rights} onChange={(e) => setRights(e.target.checked)} />
                {t("Подтверждаю права на загрузку и обработку этого материала")}
              </label>
              <button
                type="button"
                className="btn btn-primary mt-3"
                disabled={!rights || busy}
                onClick={() => void run(async () => {
                  try {
                    if (typeof Notification !== "undefined" && Notification.permission === "default") void Notification.requestPermission();
                  } catch {
                    /* без уведомлений */
                  }
                  await api.loadBook(job.job_id, plan.sha256 ?? "");
                  setPlan(null);
                  onChanged();
                })}
              >
                {t("Загрузить в базу")}
              </button>
            </>
          )}
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-sm">{error}</p>}
    </li>
  );
}
