import { Inbox, RefreshCw, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { isWorking, JobCard, jobStatusText } from "../components/IntakeJobCard";
import { LoadItem } from "../components/LoadItem";
import { api, errorText } from "../lib/api";
import { serverText, type T } from "../lib/i18n";
import { useT } from "../lib/prefs";
import type { IntakeJob, StagedFile } from "../lib/types";

function statusText(status: string, t: T): string {
  switch (status) {
    case "ready": return t("Можно принимать");
    case "duplicate": return t("Уже в базе");
    case "needs_ocr": return t("Скан: нужно распознавание");
    case "unreadable": return t("Не читается");
    case "sent_to_inbox": return t("Передан в inbox");
    case "rejected": return t("Отклонён");
    default: return status;
  }
}

function Step({ number, title, children }: { number: number; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={`step-${number}`} className="panel mt-6 p-6">
      <h2 id={`step-${number}`} className="mb-4 flex items-center gap-3 font-serif text-xl font-semibold">
        <span aria-hidden className="num inline-flex h-7 min-w-7 items-center justify-center rounded-md border border-line bg-raised px-1.5 text-sm text-accent">{`0${number}`}</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

interface ItemProps {
  item: StagedFile;
  onChanged: () => void;
  onSent: (jobId: string) => void;
  onError: (message: string) => void;
}

function UploadItem({ item, onChanged, onSent, onError }: ItemProps) {
  const t = useT();
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    try {
      await action();
      onChanged();
    } catch (e) {
      onError(`${item.original_name}: ${errorText(e)}`);
    } finally {
      setBusy(false);
    }
  }

  const ready = item.status === "ready";
  const removable = ["rejected", "duplicate", "needs_ocr", "unreadable"].includes(item.status);
  return (
    <li className="border-t border-line py-4 first:border-t-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-serif text-lg font-semibold break-all">{item.original_name}</h3>
        <p className="text-sm text-muted">
          {statusText(item.status, t)} · {t("{mb} МБ", { mb: (item.size / 1048576).toFixed(1) })} · {t("{pages} стр.", { pages: item.pages })}
        </p>
      </div>
      {item.status !== "sent_to_inbox" && <p className="mt-1 text-sm text-muted">{serverText(item.reason)}</p>}

      {item.status === "duplicate" && item.duplicate_of && (
        <p className="mt-2 text-sm">{t("Такая книга уже есть в базе: {title}.", { title: item.duplicate_of.title })}</p>
      )}
      {item.status === "needs_ocr" && (
        <p className="mt-2 text-sm">{t("Распознавание запускается вручную (scripts/ocr_scan_pdf.py). Файл лежит в data/acquisition/needs_ocr.")}</p>
      )}
      {item.status === "sent_to_inbox" && (
        <p className="mt-2 text-sm">{t("В inbox как {name}. Дальше запустите приём: .\\akb.ps1 ingest --dry-run", { name: item.inbox_name ?? "" })}</p>
      )}

      {item.status !== "sent_to_inbox" && (
        <div className="mt-3 flex flex-wrap gap-2">
          {ready && (
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void run(async () => onSent((await api.sendToIntake(item.sha256)).job_id))}>
              {t("Отправить на приём")}
            </button>
          )}
          {item.status !== "rejected" && item.status !== "unreadable" && (
            <button type="button" className="btn" disabled={busy} onClick={() => void run(() => api.rejectUpload(item.sha256))}>
              {t("Отклонить")}
            </button>
          )}
          {removable && (
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => {
                if (window.confirm(t("Убрать «{name}» в карантин? Файлы не удаляются, их можно вернуть.", { name: item.original_name }))) {
                  void run(() => api.removeUpload(item.sha256));
                }
              }}
            >
              {t("Удалить в карантин")}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

export function AddBooksPage() {
  const t = useT();
  const [items, setItems] = useState<StagedFile[] | null>(null);
  const [jobs, setJobs] = useState<IntakeJob[] | null>(null);
  const [uploadsError, setUploadsError] = useState("");
  const [jobsError, setJobsError] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [manual, setManual] = useState<number | null>(null);

  const reload = useCallback(async () => {
    await Promise.all([
      api.manualUploads().then((data) => { setItems(data); setUploadsError(""); }, (e) => setUploadsError(errorText(e))),
      api.intakeJobs().then((data) => { setJobs(data); setJobsError(""); }, (e) => setJobsError(errorText(e))),
    ]);
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const working = (jobs ?? []).some((job) => isWorking(job) || job.load?.status === "running");
  useEffect(() => {
    if (!working) return;
    const timer = window.setInterval(() => void reload(), 3000);
    return () => window.clearInterval(timer);
  }, [working, reload]);

  async function uploadFiles(files: File[]) {
    setErrors([]);
    for (const file of files) {
      if (!file.name.toLowerCase().endsWith(".pdf")) {
        setErrors((prev) => [...prev, `${file.name}: ${t("Принимаются только файлы PDF")}`]);
        continue;
      }
      setUploading(file.name);
      try {
        await api.uploadPdf(file);
      } catch (e) {
        setErrors((prev) => [...prev, `${file.name}: ${errorText(e)}`]);
      }
    }
    setUploading(null);
    await reload();
  }

  const removableCount = (jobs ?? []).filter((job) => job.removable).length;
  async function cleanup() {
    if (!window.confirm(t("Перенести в карантин заблокированные и отвергнутые задачи: {n}? Файлы не удаляются, их можно вернуть.", { n: removableCount }))) return;
    setNote("");
    try {
      const result = await api.cleanupIntake();
      setSelected(null);
      setNote(t("Перенесено в карантин: {n}", { n: result.removed.length }));
    } catch (e) {
      setErrors([errorText(e)]);
    }
    await reload();
  }

  // Отправленный на приём файл дальше виден как задача (шаги 2 и 3).
  const first = (items ?? []).filter((item) => !(jobs ?? []).some((job) => job.sha256 === item.sha256));
  const third = (jobs ?? []).filter((job) => job.package_status === "ready" || job.load !== null);
  const selectedJob = (jobs ?? []).find((job) => job.job_id === selected) ?? null;
  const pending = (jobs ?? []).filter((job) => job.load?.status !== "done");
  const loadedCount = (jobs ?? []).filter((job) => job.load?.status === "done").length;
  const loadingCount = (jobs ?? []).filter((job) => job.load?.status === "running").length;
  const auto = loadingCount > 0 ? 3 : first.length > 0 ? 1 : pending.length > 0 ? 2 : loadedCount > 0 ? 3 : 1;
  useEffect(() => {
    setManual(null);
  }, [auto]);
  const shown = manual ?? auto;
  const stages = [
    { name: t("Загрузка"), state: t("ожидают: {n}", { n: first.length }), active: first.length > 0 },
    { name: t("Приём"), state: t("задач: {n}", { n: pending.length }), active: pending.length > 0 && loadingCount === 0 },
    { name: t("В базу"), state: loadingCount > 0 ? t("идёт") : t("в базе: {n}", { n: loadedCount }), active: loadingCount > 0 },
  ];

  return (
    <div className="page pb-16">
      <p className="eyebrow pt-8">{t("Приём и загрузка")}</p>
      <h1 className="mt-1 font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">{t("Добавить книги")}</h1>
      <p className="mt-2 mb-6 max-w-prose text-sm text-muted">
        {t("Три шага по порядку: загрузить файл, разобрать его на приёме, записать в базу. В базу книга попадает только после пробного прогона и вашего подтверждения.")}
      </p>
      <ol className="grid gap-3 sm:grid-cols-3">
        {stages.map((s, index) => (
          <li key={s.name}>
            <button
              type="button"
              aria-current={index + 1 === shown ? "step" : undefined}
              onClick={() => setManual(index + 1)}
              className={`block w-full rounded-xl border px-4 py-3 text-left transition-colors ${index + 1 === shown ? "border-accent bg-raised" : "border-line bg-surface hover:border-muted"}`}
            >
              <span className="num block text-xs tracking-wider text-muted">{`0${index + 1}`} · {s.state}</span>
              <span className="mt-1 block font-medium">{s.name}</span>
            </button>
          </li>
        ))}
      </ol>
      {errors.length > 0 && (
        <ul role="alert" className="mt-4 max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          {errors.map((message) => <li key={message}>{message}</li>)}
        </ul>
      )}

      {shown === 1 && (
      <Step number={1} title={t("Загрузка")}>
        <label
          className="mb-4 flex cursor-pointer flex-col items-center gap-2 rounded-lg border border-dashed border-line bg-surface p-8 text-center text-sm focus-within:outline-2"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            void uploadFiles(Array.from(e.dataTransfer.files));
          }}
        >
          <Upload className="size-6 text-muted" aria-hidden />
          <span>{t("Перетащите PDF сюда или нажмите, чтобы выбрать")}</span>
          <input
            type="file"
            accept="application/pdf,.pdf"
            multiple
            className="sr-only"
            disabled={uploading !== null}
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              void uploadFiles(files);
            }}
          />
        </label>
        {uploading && <p role="status" className="mb-4 text-sm text-muted">{t("Загружается: {name}", { name: uploading })}</p>}
        {uploadsError && <p role="alert" className="mb-4 text-sm">{t("Список загрузок не получен")}: {uploadsError}</p>}
        <p className="text-sm text-muted">{items && first.length === 0 ? t("Нет файлов, ожидающих отправки.") : t("Здесь файлы, ещё не отправленные на приём.")}</p>
        <ul>
          {first.map((item) => (
            <UploadItem
              key={item.sha256}
              item={item}
              onChanged={() => void reload()}
              onSent={setSelected}
              onError={(message) => setErrors((prev) => [...prev, message])}
            />
          ))}
        </ul>
      </Step>
      )}

      {shown === 2 && (
      <Step number={2} title={t("Приём")}>
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <button type="button" className="btn inline-flex items-center gap-2" onClick={() => void reload()}>
            <RefreshCw className="size-4" aria-hidden />
            {t("Обновить список")}
          </button>
          {pending.some((j) => j.package_status === "ready") && (
            <button type="button" className="btn btn-primary" onClick={() => setManual(3)}>
              {t("Далее: в базу")}
            </button>
          )}
          {removableCount > 0 && (
            <button type="button" className="btn inline-flex items-center gap-2" onClick={() => void cleanup()}>
              <Trash2 className="size-4" aria-hidden />
              {t("Убрать заблокированные и отвергнутые ({n})", { n: removableCount })}
            </button>
          )}
          {pending.length > 0 && (
            <span className="text-sm text-muted">
              {t("Готово: {ready}, заблокировано: {blocked}, всего: {total}", {
                ready: pending.filter((j) => j.package_status === "ready").length,
                blocked: pending.filter((j) => j.package_status === "blocked").length,
                total: pending.length,
              })}
            </span>
          )}
        </div>
        {note && <p role="status" className="mb-4 text-sm">{note}</p>}
        {jobsError && <p role="alert" className="mb-4 text-sm">{t("Список задач не получен")}: {jobsError}</p>}
        {jobs && pending.length === 0 && (
          <p className="flex items-center gap-2 text-sm text-muted"><Inbox className="size-5" aria-hidden />{loadedCount > 0 ? t("Все принятые книги уже загружены в базу.") : t("Задач пока нет. Отправьте файл на приём на шаге 1.")}</p>
        )}
        <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <ul>
            {pending.map((job) => (
              <li key={job.job_id} className="border-t border-line first:border-t-0">
                <button
                  type="button"
                  aria-current={job.job_id === selected ? "true" : undefined}
                  onClick={() => setSelected(job.job_id)}
                  className={`block w-full px-2 py-3 text-left ${job.job_id === selected ? "bg-raised" : "hover:bg-raised"}`}
                >
                  <span className="block font-medium break-all">{job.title ?? job.label}</span>
                  <span className="block text-sm text-muted">
                    {jobStatusText(job, t)}
                    {job.blockers.length > 0 && !isWorking(job) && ` · ${t("блокеров: {n}", { n: job.blockers.length })}`}
                    {job.warnings > 0 && !isWorking(job) && ` · ${t("предупреждений: {n}", { n: job.warnings })}`}
                    {job.in_base && ` · ${t("уже в базе")}`}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div>
            {selectedJob ? (
              <JobCard job={selectedJob} onChanged={() => void reload()} onRemoved={() => { setSelected(null); void reload(); }} />
            ) : (
              pending.length > 0 && <p className="text-sm text-muted">{t("Выберите задачу слева.")}</p>
            )}
          </div>
        </div>
      </Step>
      )}

      {shown === 3 && (
      <Step number={3} title={t("В базу")}>
        {jobs && third.length === 0 && <p className="text-sm text-muted">{t("Здесь появятся книги, прошедшие приём на шаге 2.")}</p>}
        <ul>
          {third.map((job) => <LoadItem key={job.job_id} job={job} onChanged={() => void reload()} />)}
        </ul>
      </Step>
      )}
    </div>
  );
}
