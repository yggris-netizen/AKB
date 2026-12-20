import { useEffect, useMemo, useState } from "react";
import { api, errorText } from "../lib/api";
import type { T } from "../lib/i18n";
import { useT } from "../lib/prefs";
import { goldenHref, readerHref } from "../lib/router";
import { GoldenGenerator } from "./GoldenGenerator";
import { ProgramBuilder } from "./ProgramBuilder";
import type { GoldenEntry, GoldenItem, GoldenList, Programs } from "../lib/types";

const ROLES = ["core", "deepening", "reference"] as const;

interface Row {
  id: string;
  title: string;
  hasList: boolean;
  built: boolean; // программа есть в реестре
  draft: boolean;
}

function roleText(role: string, t: T): string {
  return role === "core" ? t("Основа") : role === "deepening" ? t("Углубление") : t("Справочник");
}

function statusText(status: string, t: T): string {
  return status === "in_base" ? t("Есть в базе") : status === "open_check" ? t("Открытая копия, лицензию проверить") : t("Нужно получить");
}

// Программы из реестра плюс списки, для которых программа ещё не собрана.
function buildRows(programs: Programs | null, lists: GoldenItem[]): Row[] {
  const rows: Row[] = (programs?.items ?? []).map((p) => ({
    id: p.id,
    title: p.title,
    hasList: lists.some((l) => l.id === p.id),
    built: true,
    draft: p.status === "draft",
  }));
  for (const list of lists) {
    if (!rows.some((r) => r.id === list.id)) {
      rows.push({ id: list.id, title: list.title, hasList: true, built: false, draft: list.status === "draft" });
    }
  }
  return rows;
}

function rowNote(row: Row, t: T): string {
  if (!row.hasList) return t("Список не составлен");
  if (!row.built) return t("Программа ещё не собрана");
  return row.draft ? t("Черновик") : "";
}

function Entry({ item }: { item: GoldenEntry }) {
  const t = useT();
  const inBase = item.status === "in_base" && item.book_id;
  return (
    <li className="border-t border-line py-4 first:border-t-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-serif text-lg font-semibold">{item.title}</h3>
        <p className="text-sm text-muted">{statusText(item.status, t)}</p>
      </div>
      {(item.authors || item.topic) && <p className="text-sm text-muted">{[item.authors, item.topic].filter(Boolean).join(" · ")}</p>}
      {item.why && <p className="mt-1 text-sm">{item.why}</p>}
      {inBase ? (
        <p className="mt-2 text-sm">
          {t("В базе: {title}", { title: item.base_title ?? item.title })}
          {" · "}
          <a className="underline" href={readerHref(item.book_id as string, 1)}>{t("Открыть книгу")}</a>
        </p>
      ) : (
        <>
          {item.license_note && <p className="mt-2 text-sm text-muted">{item.license_note}</p>}
          <p className="mt-1 text-sm"><a className="underline" href="#/upload">{t("Добавить файл: вкладка «Добавить книги»")}</a></p>
        </>
      )}
    </li>
  );
}

function ListView({ data }: { data: GoldenList }) {
  const t = useT();
  return (
    <>
      <h2 className="font-serif text-xl font-semibold">
        {data.title} <span className="ml-2 text-sm font-normal text-muted">{data.status === "draft" ? t("Черновик") : t("Проверен")}</span>
      </h2>
      {data.audience && <p className="mt-1 text-sm text-muted">{t("Аудитория: {text}", { text: data.audience })}</p>}
      <p className="mt-1 text-sm text-muted">
        {t("Всего: {total}. Есть в базе: {in_base}. Открытая копия: {open_check}. Нужно получить: {need_get}.", data.summary)}
      </p>
      {data.note && <p className="mt-2 max-w-prose text-sm text-muted">{data.note}</p>}
      {ROLES.map((role) => {
        const items = data.entries.filter((entry) => entry.role === role);
        return items.length === 0 ? null : (
          <section key={role} className="mt-8">
            <h2 className="mb-1 font-serif text-xl font-semibold">{roleText(role, t)}</h2>
            <ul>{items.map((item) => <Entry key={item.id} item={item} />)}</ul>
          </section>
        );
      })}
      <ProgramBuilder key={data.id} data={data} />
    </>
  );
}

export function GoldenPage({ selectedId }: { selectedId: string | null }) {
  const t = useT();
  const [programs, setPrograms] = useState<Programs | null>(null);
  const [lists, setLists] = useState<GoldenItem[] | null>(null);
  const [data, setData] = useState<GoldenList | null>(null);
  const [error, setError] = useState("");

  const [reload, setReload] = useState(0);
  const [removeError, setRemoveError] = useState("");

  useEffect(() => {
    const abort = new AbortController();
    (async () => {
      try {
        setLists(await api.goldenLists(abort.signal));
      } catch (e) {
        if (!abort.signal.aborted) setError(errorText(e));
      }
      try {
        setPrograms(await api.programs(abort.signal));
      } catch {
        /* без реестра показываем только списки */
      }
    })();
    return () => abort.abort();
  }, [reload]);

  const rows = useMemo(() => buildRows(programs, lists ?? []), [programs, lists]);
  const current = useMemo(() => {
    if (rows.length === 0) return null;
    return rows.find((r) => r.id === selectedId) ?? rows.find((r) => r.hasList) ?? rows[0];
  }, [rows, selectedId]);

  useEffect(() => {
    setData(null);
    if (!current || !current.hasList) return;
    const abort = new AbortController();
    api.golden(current.id, abort.signal).then(setData).catch((e) => {
      if (!abort.signal.aborted) setError(errorText(e));
    });
    return () => abort.abort();
  }, [current]);

  async function removeProgram(id: string, title: string) {
    if (!window.confirm(t("Убрать программу «{title}» в карантин? Файлы не удаляются, их можно вернуть.", { title }))) return;
    setRemoveError("");
    try {
      await api.deleteProgram(id);
      window.location.hash = goldenHref("ai_ml");
      window.location.reload(); // список программ нужен заново и в шапке
    } catch (e) {
      setRemoveError(errorText(e));
    }
  }

  async function removeList(id: string, title: string) {
    if (!window.confirm(t("Убрать список «{title}» в карантин? Файл не удаляется, его можно вернуть.", { title }))) return;
    setRemoveError("");
    try {
      await api.deleteGolden(id);
      window.location.hash = goldenHref("ai_ml");
      window.location.reload();
    } catch (e) {
      setRemoveError(errorText(e));
    }
  }

  return (
    <div className="page pb-16">
      <h1 className="pt-8 font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">{t("Рекомендованные книги")}</h1>
      <p className="mt-2 mb-6 max-w-prose text-sm text-muted">
        {t("Список только подсказывает, какие книги нужны. Ничего не скачивается: недостающее вы получаете сами и добавляете на вкладке «Добавить книги».")}
      </p>
      {error && (
        <div role="alert" className="mb-4 max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">{t("Рекомендации не получены")}</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}
      <div className="grid gap-8 lg:grid-cols-[15rem_minmax(0,1fr)] xl:grid-cols-[15rem_minmax(0,1fr)_26rem]">
        {rows.length === 0 ? (
          <p className="text-muted">{lists ? t("Рекомендаций пока нет.") : ""}</p>
        ) : (
          <>
            <nav aria-label={t("Программы обучения")}>
              <h2 className="mb-2 text-sm font-medium text-muted">{t("Программы обучения")}</h2>
              <ul className="space-y-1">
                {rows.map((row) => {
                  const selected = current?.id === row.id;
                  const note = rowNote(row, t);
                  return (
                    <li key={row.id}>
                      <a
                        href={goldenHref(row.id)}
                        aria-current={selected ? "page" : undefined}
                        className={`block rounded-md px-3 py-2 text-sm ${selected ? "bg-raised text-fg" : "text-muted hover:text-fg"}`}
                      >
                        <span className="block font-medium">{row.title}</span>
                        {note && <span className="block text-xs text-muted">{note}</span>}
                      </a>
                    </li>
                  );
                })}
              </ul>
            </nav>
            <section aria-live="polite">
              {current && !current.built && current.hasList && current.id !== "ai_ml" && (
                <div className="mb-4">
                  <button type="button" className="btn" onClick={() => void removeList(current.id, current.title)}>
                    {t("Удалить список")}
                  </button>
                  {removeError && <p role="alert" className="mt-2 text-sm">{removeError}</p>}
                </div>
              )}
              {current?.built && current.id !== "ai_ml" && (
                <div className="mb-4">
                  <button type="button" className="btn" onClick={() => void removeProgram(current.id, current.title)}>
                    {t("Удалить программу")}
                  </button>
                  {removeError && <p role="alert" className="mt-2 text-sm">{removeError}</p>}
                </div>
              )}
              {current && !current.hasList && <p className="text-muted">{t("Для этой программы список не составлен.")}</p>}
              {data && <ListView data={data} />}
            </section>
          </>
        )}
        <div className="lg:col-span-2 xl:col-span-1">
          <GoldenGenerator
            onSaved={(id) => {
              setReload((n) => n + 1);
              window.location.hash = goldenHref(id);
            }}
          />
        </div>
      </div>
    </div>
  );
}
