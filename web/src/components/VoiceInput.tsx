import { Mic, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../lib/api";
import { usePrefs, useT } from "../lib/prefs";
import type { Key } from "../lib/i18n";

type Status = "idle" | "starting" | "recording" | "working";

function microphoneError(error: unknown): Key {
  const name = (error as Error).name;
  if (name === "NotAllowedError") return "Нет доступа к микрофону. Разрешите его для этого сайта в браузере.";
  if (name === "NotFoundError") return "Микрофон не найден.";
  return "Не удалось включить микрофон.";
}

// Запись голосового ответа. Звук уходит только на локальный сервер AKB.
export function VoiceInput({ installed, onText }: { installed: boolean | null; onText: (text: string) => void }) {
  const t = useT();
  const { prefs } = usePrefs();
  const [status, setStatus] = useState<Status>("idle");
  const [note, setNote] = useState("");
  const recorder = useRef<MediaRecorder | null>(null);
  const alive = useRef(true);
  const onTextRef = useRef(onText);
  onTextRef.current = onText;

  useEffect(() => {
    alive.current = true;
    return () => {
      // Уход с вкладки во время записи: микрофон выключаем, запись отбрасываем.
      alive.current = false;
      const active = recorder.current;
      if (active && active.state !== "inactive") {
        active.onstop = null;
        active.stop();
        active.stream.getTracks().forEach((t) => t.stop());
      }
    };
  }, []);

  async function recognize(audio: Blob) {
    setStatus("working");
    setNote(t("Распознаю речь. Первый раз модель скачивается, это долго."));
    try {
      const { text } = await api.transcribe(audio, prefs.voice_model, prefs.voice_language);
      if (text) {
        onTextRef.current(text);
        setNote(t("Текст добавлен в ответ. Проверьте его."));
      } else setNote(t("Речь не распознана. Проверьте микрофон и запишите ещё раз."));
    } catch (error) {
      setNote(t("Не удалось распознать: {error}", { error: errorText(error) }));
    }
    setStatus("idle");
  }

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setNote(t("Браузер не даёт записывать звук. Откройте AKB по адресу http://127.0.0.1:8000."));
      return;
    }
    setStatus("starting");
    setNote("");
    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!alive.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const next = new MediaRecorder(stream);
      const parts: Blob[] = [];
      next.ondataavailable = (e) => parts.push(e.data);
      next.onstop = () => {
        next.stream.getTracks().forEach((t) => t.stop());
        void recognize(new Blob(parts, { type: next.mimeType }));
      };
      next.start();
      recorder.current = next;
      setStatus("recording");
    } catch (error) {
      stream?.getTracks().forEach((t) => t.stop());
      setStatus("idle");
      setNote(t(microphoneError(error)));
    }
  }

  if (installed === false) {
    return <p className="mt-2 text-xs text-muted">{t("Голосовой ответ недоступен: не установлен пакет faster-whisper.")}</p>;
  }

  const recording = status === "recording";
  return (
    <div className="mt-2 flex flex-wrap items-center gap-3">
      <button
        type="button"
        className={`btn ${recording ? "btn-primary" : ""}`}
        disabled={status === "starting" || status === "working"}
        onClick={() => (recording ? recorder.current?.stop() : void start())}
      >
        {recording ? <Square className="size-4" aria-hidden /> : <Mic className="size-4" aria-hidden />}
        {recording ? t("Остановить запись") : status === "working" ? t("Распознаётся…") : t("Ответить голосом")}
      </button>
      <p className="text-xs text-muted" aria-live="polite">{recording ? t("Идёт запись…") : note}</p>
    </div>
  );
}
