import * as Dialog from "@radix-ui/react-dialog";
import { Check, RotateCcw, X } from "lucide-react";
import { useState } from "react";
import { getToken, setToken } from "../lib/api";
import { usePrefs } from "../lib/prefs";
import type { Mode, Style, Theme } from "../lib/types";
import { Section, Segmented, SliderField, SwitchField } from "./ui/controls";

const THEMES: { value: Theme; label: string; bg: string; fg: string; accent: string }[] = [
  { value: "dark", label: "Тёмная", bg: "#0f141b", fg: "#e7e5de", accent: "#62c0ac" },
  { value: "light", label: "Светлая", bg: "#f5f6f8", fg: "#1a2230", accent: "#3452b4" },
  { value: "sepia", label: "Сепия", bg: "#e8dcc2", fg: "#3a2f22", accent: "#2e5e4e" },
];

const SAMPLE =
  "Градиентный спуск сдвигает параметры модели против градиента функции потерь. Размер шага задаёт скорость обучения.";

export function SettingsDrawer(props: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { prefs, state, update, reset } = usePrefs();
  const [confirming, setConfirming] = useState(false);
  const [token, setTokenValue] = useState(getToken);

  const status =
    state === "saving" ? "Сохраняется…" : state === "saved" ? "Сохранено" : state === "error" ? "Не сохранено: нет связи с API" : "";

  return (
    <Dialog.Root open={props.open} onOpenChange={props.onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="scrim fixed inset-0 z-40 bg-black/40" />
        <Dialog.Content
          aria-describedby={undefined}
          className="drawer fixed inset-y-0 right-0 z-50 flex w-full max-w-[26rem] flex-col border-l border-line bg-surface shadow-2xl"
        >
          <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
            <Dialog.Title className="font-serif text-lg font-semibold">Настройки</Dialog.Title>
            <div className="flex items-center gap-2">
              <span className="min-w-[7rem] text-right text-xs text-muted" aria-live="polite">
                {state === "saved" && <Check className="mr-1 inline size-3.5 text-accent" aria-hidden />}
                {status}
              </span>
              <Dialog.Close className="btn btn-quiet btn-icon" aria-label="Закрыть настройки">
                <X className="size-4" />
              </Dialog.Close>
            </div>
          </header>

          <div className="flex-1 overflow-y-auto px-5 pb-6">
            <Section title="Тема">
              <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="Тема оформления">
                {THEMES.map((t) => (
                  <button
                    key={t.value}
                    type="button"
                    role="radio"
                    aria-checked={prefs.theme === t.value}
                    onClick={() => update({ theme: t.value })}
                    className="rounded-lg p-2 text-left text-sm ring-1 ring-line aria-checked:ring-2 aria-checked:ring-accent"
                  >
                    <span
                      className="mb-2 flex h-12 items-end gap-1 rounded-md p-1.5"
                      style={{ background: t.bg }}
                      aria-hidden
                    >
                      <span className="h-1.5 w-6 rounded-full" style={{ background: t.fg }} />
                      <span className="h-1.5 w-3 rounded-full" style={{ background: t.accent }} />
                    </span>
                    {t.label}
                  </button>
                ))}
              </div>
            </Section>

            <Section title="Текст страницы">
              <div className="py-2">
                <Segmented
                  label="Шрифт текста"
                  value={prefs.font_family}
                  onChange={(font_family) => update({ font_family })}
                  options={[
                    { value: "sans", label: "Без засечек" },
                    { value: "serif", label: "С засечками" },
                    { value: "mono", label: "Моно" },
                  ]}
                />
              </div>
              <SliderField label="Размер шрифта" value={prefs.font_size} min={14} max={22} step={1} unit=" px" onChange={(font_size) => update({ font_size })} />
              <SliderField label="Межстрочный интервал" value={prefs.line_height} min={1.2} max={2.2} step={0.05} onChange={(line_height) => update({ line_height })} />
              <SliderField label="Ширина колонки" value={prefs.text_max_width} min={480} max={1200} step={20} unit=" px" onChange={(text_max_width) => update({ text_max_width })} />
              <div
                className="prose-reading mt-3 rounded-lg border border-line bg-bg p-3"
                style={{ maxWidth: "none" }}
                lang="ru"
              >
                {SAMPLE}
              </div>
            </Section>

            <Section title="Раскладка читалки">
              <div className="py-2">
                <p className="mb-1.5 text-sm">Книга и репетитор</p>
                <Segmented
                  label="Доля страницы книги"
                  value={prefs.split}
                  onChange={(split) => update({ split })}
                  options={[
                    { value: "65/35", label: "65 / 35" },
                    { value: "55/45", label: "55 / 45" },
                    { value: "50/50", label: "50 / 50" },
                  ]}
                />
              </div>
              <SwitchField id="focus" label="Фокус на чтении" hint="Скрывает боковую навигацию в читалке" checked={prefs.focus_reading} onChange={(focus_reading) => update({ focus_reading })} />
            </Section>

            <Section title="Кнопки и поля">
              <SliderField label="Размер кнопок" value={prefs.button_size} min={80} max={180} step={10} unit="%" onChange={(button_size) => update({ button_size })} />
              <SliderField label="Толщина рамок" value={prefs.border_width} min={0} max={4} step={1} unit=" px" zeroLabel="без рамок" onChange={(border_width) => update({ border_width })} />
              <SliderField label="Высота полей ввода" value={prefs.field_height} min={0} max={500} step={20} unit=" px" zeroLabel="обычная" hint="Заметки и вопросы репетитору" onChange={(field_height) => update({ field_height })} />
            </Section>

            <Section title="Поиск и репетитор">
              <SwitchField id="toc" label="Скрывать оглавления и указатели в поиске" checked={prefs.hide_toc_in_search} onChange={(hide_toc_in_search) => update({ hide_toc_in_search })} />
              <div className="grid gap-3 py-2">
                <label className="grid gap-1.5 text-sm">
                  Режим объяснения по умолчанию
                  <select className="field" value={prefs.default_mode} onChange={(e) => update({ default_mode: e.target.value as Mode })}>
                    <option value="simple">Простыми словами</option>
                    <option value="formulas_code">Формулы и код</option>
                    <option value="self_check">Проверка понимания</option>
                  </select>
                </label>
                <label className="grid gap-1.5 text-sm">
                  Стиль пояснений
                  <select className="field" value={prefs.default_style ?? ""} onChange={(e) => update({ default_style: (e.target.value || null) as Style | null })}>
                    <option value="">Обычный</option>
                    <option value="concise">Кратко</option>
                    <option value="analogies">С аналогиями</option>
                    <option value="rigorous">Строго</option>
                  </select>
                </label>
              </div>
              <SwitchField id="provider" label="Показывать, какая модель ответила" hint="Источник ответа и пометка «Кэш»" checked={prefs.show_provider} onChange={(show_provider) => update({ show_provider })} />
              <SwitchField id="local" label="Только локальная модель" hint="Тексты страниц не уходят в облако" checked={prefs.local_only} onChange={(local_only) => update({ local_only })} />
            </Section>

            <Section title="Подключение">
              <label className="grid gap-1.5 text-sm">
                Токен API
                <input
                  className="field"
                  type="password"
                  autoComplete="off"
                  placeholder="Нужен, только если задан AKB_API_TOKEN"
                  value={token}
                  onChange={(e) => {
                    setTokenValue(e.target.value);
                    setToken(e.target.value.trim());
                  }}
                />
              </label>
              <p className="mt-1 text-xs text-muted">Хранится только в этом браузере.</p>
            </Section>

            <Section title="Сброс">
              <p className="mb-3 text-sm text-muted">
                Вернёт тему, размеры и остальные настройки к исходным. Заметки, закладки и прогресс не изменятся.
              </p>
              {confirming ? (
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={async () => {
                      await reset();
                      setConfirming(false);
                    }}
                  >
                    Да, сбросить
                  </button>
                  <button type="button" className="btn" onClick={() => setConfirming(false)}>
                    Отмена
                  </button>
                </div>
              ) : (
                <button type="button" className="btn" onClick={() => setConfirming(true)}>
                  <RotateCcw className="size-4" aria-hidden />
                  Сбросить настройки
                </button>
              )}
            </Section>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
