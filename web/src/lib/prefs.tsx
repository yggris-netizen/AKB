import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";
import type { Prefs } from "./types";
import { setLang, tr, translate, type T } from "./i18n";

// Значения совпадают с UiPrefs в src/akb/api_v1.py.
export const DEFAULTS: Prefs = {
  theme: "dark",
  font_family: "sans",
  font_size: 16,
  line_height: 1.6,
  text_max_width: 760,
  split: "55/45",
  focus_reading: false,
  button_size: 100,
  border_width: 1,
  field_height: 0,
  hide_toc_in_search: true,
  default_mode: "simple",
  default_style: null,
  show_provider: true,
  local_only: false,
  voice_model: "small",
  voice_language: "ru",
  ui_language: "ru",
};

const CACHE_KEY = "akb_prefs";
const FONTS = {
  sans: '"Onest Variable", system-ui, sans-serif',
  serif: '"Literata Variable", Georgia, serif',
  mono: '"JetBrains Mono Variable", ui-monospace, monospace',
} as const;

export function applyPrefs(p: Prefs): void {
  const root = document.documentElement;
  setLang(p.ui_language);
  root.lang = p.ui_language;
  document.title = tr("AKB: учебная библиотека");
  root.dataset.theme = p.theme;
  root.dataset.focus = String(p.focus_reading);
  const set = (name: string, value: string) => root.style.setProperty(name, value);
  set("--reader-font", FONTS[p.font_family]);
  set("--reader-size", `${p.font_size}px`);
  set("--reader-lh", String(p.line_height));
  set("--reader-width", `${p.text_max_width}px`);
  const [left, right] = p.split.split("/");
  set("--split-left", `${left}fr`);
  set("--split-right", `${right}fr`);
  set("--btn-scale", String(p.button_size / 100));
  set("--border-w", `${p.border_width}px`);
  set("--field-h", p.field_height ? `${p.field_height}px` : "auto");
}

export function cachedPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (raw) return { ...DEFAULTS, ...JSON.parse(raw) };
  } catch {
    /* кэша нет или он повреждён */
  }
  return DEFAULTS;
}

function remember(p: Prefs): void {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify(p));
  } catch {
    /* не страшно */
  }
}

export type SaveState = "idle" | "saving" | "saved" | "error";

interface PrefsContext {
  prefs: Prefs;
  state: SaveState;
  update: (patch: Partial<Prefs>) => void;
  reset: () => Promise<void>;
}

const Ctx = createContext<PrefsContext | null>(null);

export function PrefsProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<Prefs>(cachedPrefs);
  const [state, setState] = useState<SaveState>("idle");
  const latest = useRef(prefs);
  const timer = useRef<number | undefined>(undefined);

  const adopt = useCallback((next: Prefs) => {
    latest.current = next;
    setPrefs(next);
    applyPrefs(next);
    remember(next);
  }, []);

  useEffect(() => {
    applyPrefs(latest.current);
    api.prefs().then(adopt).catch(() => setState("error"));
  }, [adopt]);

  const update = useCallback(
    (patch: Partial<Prefs>) => {
      adopt({ ...latest.current, ...patch });
      setState("saving");
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => {
        api.savePrefs(latest.current).then(() => setState("saved")).catch(() => setState("error"));
      }, 500);
    },
    [adopt],
  );

  const reset = useCallback(async () => {
    window.clearTimeout(timer.current);
    try {
      adopt(await api.resetPrefs());
      setState("saved");
    } catch {
      adopt(DEFAULTS);
      setState("error");
    }
  }, [adopt]);

  const value = useMemo(() => ({ prefs, state, update, reset }), [prefs, state, update, reset]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function usePrefs(): PrefsContext {
  const value = useContext(Ctx);
  if (!value) throw new Error("usePrefs вне PrefsProvider");
  return value;
}

export function useT(): T {
  const lang = usePrefs().prefs.ui_language;
  return useCallback<T>((key, vars) => translate(lang, key, vars), [lang]);
}
