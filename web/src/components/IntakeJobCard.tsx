import { Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "../lib/api";
import { serverText } from "../lib/i18n";
import { useT } from "../lib/prefs";
import type { IntakeDetail, IntakeJob } from "../lib/types";

const FIELD = "w-full rounded-md border border-line bg-surface px-3 py-1.5 text-sm";

type TFn = ReturnType<typeof useT>;

function shown(value: unknown): string {
  if (Array.isArray(value)) return value.join(", ");
  return value === null || value === undefined ? "" : String(value);
}

function ownerData(value: Record<string, unknown> | undefined): Record<string, unknown> {
  return value && !("error" in value) ? { ...value } : {};
}

// Решения уже записаны и файл читается: его можно переписать пустым.
function recorded(value: Record<string, unknown> | undefined): boolean {
  return value !== undefined && !("error" in value);
}

export function isWorking(job: IntakeJob): boolean {
  return job.status === "queued" || job.status === "running";
}

export function jobStatusText(job: IntakeJob, t: TFn): string {
  if (isWorking(job)) return t("Обрабатывается…");
  if (job.status === "failed") return t("Ошибка обработки");
  if (job.package_status === "ready") return t("Готов к загрузке");
  if (job.package_status === "blocked") return t("Заблокирован");
  return t("Статус не определён");
}

export function JobCard({ job, onChanged, onRemoved }: { job: IntakeJob; onChanged: () => void; onRemoved: () => void }) {
  const t = useT();
  const jobId = job.job_id;
  const stamp = `${job.status}|${job.updated_at}`;
  const [detail, setDetail] = useState<IntakeDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [authors, setAuthors] = useState("");
  const [language, setLanguage] = useState("");
  const [selection, setSelection] = useState("");
  const [acceptPoor, setAcceptPoor] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api.intakeJob(jobId);
      setDetail(data);
      setError(null);
      const meta = ownerData(data.overrides.metadata);
      const pack = ownerData(data.overrides.package);
      setTitle(shown(meta.title));
      setAuthors(shown(meta.authors));
      setLanguage(shown(meta.language));
      setSelection(shown(pack.selection));
      setAcceptPoor(pack.accept_poor === true);
    } catch (e) {
      setError(errorText(e));
    }
  }, [jobId]);

  useEffect(() => {
    setDetail(null);
    setNote("");
  }, [jobId]);

  useEffect(() => {
    void load();
  }, [load, stamp]);

  async function save() {
    if (!detail) return;
    setBusy(true);
    setNote("");
    try {
      const meta = ownerData(detail.overrides.metadata);
      // Пустое поле снимает прежнее решение.
      for (const [key, value] of [["title", title], ["authors", authors], ["language", language]]) {
        if (value.trim()) meta[key] = value.trim();
        else delete meta[key];
      }
      if (Object.keys(meta).length || recorded(detail.overrides.metadata)) await api.putIntakeOverride(jobId, "metadata", meta);
      const pack = ownerData(detail.overrides.package);
      if (selection) pack.selection = selection;
      else delete pack.selection;
      if (acceptPoor || "accept_poor" in pack) pack.accept_poor = acceptPoor;
      if (Object.keys(pack).length || recorded(detail.overrides.package)) await api.putIntakeOverride(jobId, "package", pack);
      await load();
      onChanged();
      setNote(t("Решения сохранены"));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!window.confirm(t("Перенести задачу и принятый PDF в карантин? Файлы не удаляются, их можно вернуть."))) return;
    setBusy(true);
    try {
      await api.removeIntakeJob(jobId);
      onRemoved();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  if (error && !detail) return <p role="alert" className="text-sm text-muted">{error}</p>;
  if (!detail) return <p role="status" className="text-sm text-muted">{t("Загружается…")}</p>;

  const pack = detail.package;
  const effective = (name: string) => shown(detail.metadata[name]?.value);
  return (
    <section aria-label={t("Карточка задачи")} className="rounded-lg border border-line bg-surface p-5">
      <h2 className="font-serif text-xl font-semibold break-all">{job.title ?? job.label}</h2>
      <p className="mt-1 text-sm text-muted">{jobStatusText(job, t)}</p>
      {job.in_base && <p className="mt-2 text-sm">{t("Этот файл уже есть в базе: {id}", { id: job.in_base })}</p>}
      {job.reason && <p className="mt-1 text-sm text-muted">{serverText(job.reason)}</p>}

      {pack && pack.blockers.length > 0 && (
        <div className="mt-4">
          <h3 className="text-sm font-semibold">{t("Что мешает")}</h3>
          <ul className="mt-1 list-disc pl-5 text-sm">
            {pack.blockers.map((b) => <li key={b.code}>{serverText(b.message)} <span className="text-muted">({b.code})</span></li>)}
          </ul>
        </div>
      )}
      {pack && pack.warnings.length > 0 && (
        <div className="mt-4">
          <h3 className="text-sm font-semibold">{t("Предупреждения")}</h3>
          <ul className="mt-1 list-disc pl-5 text-sm text-muted">
            {pack.warnings.map((w) => <li key={w}>{serverText(w)}</li>)}
          </ul>
        </div>
      )}
      {detail.package_error && <p role="alert" className="mt-4 text-sm">{detail.package_error}</p>}
      {detail.metadata_error && <p role="alert" className="mt-4 text-sm">{detail.metadata_error}</p>}

      <h3 className="mt-5 text-sm font-semibold">{t("Решения владельца")}</h3>
      <p className="mt-1 text-xs text-muted">{t("В полях подсказка: что определено сейчас. Заполненное поле станет вашим решением, пустое снимает его.")}</p>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        <label className="text-sm sm:col-span-2">{t("Название")}
          <input className={FIELD} value={title} placeholder={effective("title")} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="text-sm">{t("Авторы")}
          <input className={FIELD} value={authors} placeholder={effective("authors")} onChange={(e) => setAuthors(e.target.value)} />
        </label>
        <label className="text-sm">{t("Язык")}
          <input className={FIELD} value={language} placeholder={effective("language")} onChange={(e) => setLanguage(e.target.value)} />
        </label>
        <label className="text-sm">{t("Возможный дубль")}
          <select className={FIELD} value={selection} onChange={(e) => setSelection(e.target.value)}>
            <option value="">{t("решения нет")}</option>
            <option value="accept">{t("принять как новую книгу")}</option>
            <option value="replace">{t("заменить имеющуюся")}</option>
            <option value="keep_existing">{t("оставить имеющуюся")}</option>
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={acceptPoor} onChange={(e) => setAcceptPoor(e.target.checked)} />
          {t("Принять плохое качество")}
        </label>
      </div>

      <ul className="mt-4 flex flex-wrap gap-2">
        <li><button type="button" className="btn btn-primary" disabled={busy} onClick={() => void save()}>{t("Сохранить решения")}</button></li>
        {job.removable && (
          <li>
            <button type="button" className="btn inline-flex items-center gap-2" disabled={busy} onClick={() => void remove()}>
              <Trash2 className="size-4" aria-hidden />
              {t("Удалить в карантин")}
            </button>
          </li>
        )}
      </ul>
      {note && <p role="status" className="mt-3 text-sm">{note}</p>}
      {error && <p role="alert" className="mt-3 text-sm">{error}</p>}
      <p className="mt-4 text-xs text-muted">{t("Загрузка в базу: шаг 3, после статуса «Готов к загрузке».")}</p>
    </section>
  );
}
