import React, { useRef, useEffect, useState } from "react";
import { Mic, Square, X, Undo2 } from "lucide-react";
import { api } from "./ui";
import "./dictation.css";
import { speechHints } from "./speechHints.js";

function closeMic(state) {
  clearInterval(state.clock);
  clearTimeout(state.deadline);
  clearTimeout(state.drain);
  state.worklet?.disconnect();
  state.input?.disconnect();
  state.stream?.getTracks().forEach((track) => track.stop());
  if (state.context?.state !== "closed") state.context?.close().catch(() => {});
  state.context = null;
  state.worklet = null;
  state.stream = null;
  state.input = null;
}
function dispose(state) {
  if (!state) return;
  state.abort.abort();
  state.resolve?.();
  closeMic(state);
  state.blocks = [];
}
async function convert(blocks, rate) {
  const samples = blocks.reduce((n, part) => n + part.length, 0);
  const size = Math.min(16000 * 90, Math.floor((samples * 16000) / rate));
  if (size < 4000) throw Error("Слишком короткая запись. Повторите диктовку.");
  const offline = new OfflineAudioContext(1, size, 16000);
  const buffer = offline.createBuffer(1, samples, rate);
  let offset = 0;
  for (const part of blocks) {
    buffer.copyToChannel(part, 0, offset);
    offset += part.length;
  }
  const source = offline.createBufferSource();
  source.buffer = buffer;
  source.connect(offline.destination);
  source.start();
  const mono = (await offline.startRendering()).getChannelData(0);
  const bytes = new ArrayBuffer(size * 2);
  const pcm = new DataView(bytes);
  for (let i = 0; i < size; i++)
    pcm.setInt16(
      i * 2,
      Math.min(32767, Math.max(-32768, Math.round(mono[i] * 32768))),
      true,
    );
  return new Blob([bytes], { type: "application/octet-stream" });
}

const failed = "Диктовка недоступна. Введите текст с клавиатуры.";
export default function Dictation({
  value,
  change,
  max = 2400,
  disabled = false,
  onBusy,
}) {
  const [mode, set] = useState("idle");
  const [note, tell] = useState(""),
    [error, fail] = useState("");
  const [seconds, tick] = useState(0);
  const [last, remember] = useState(null);
  const [rest, hold] = useState("");
  const recording = useRef(null);
  const latest = useRef({});
  latest.current = { value, change, onBusy };
  useEffect(
    () => () => {
      const state = recording.current;
      recording.current = null;
      dispose(state);
    },
    [],
  );
  function clear(message = "") {
    const item = recording.current;
    recording.current = null;
    dispose(item);
    set("idle");
    tell(message);
    tick(0);
    latest.current.onBusy?.(false);
  }
  function cancel() {
    clear("Запись отменена. Текст сохранён.");
  }
  async function stop() {
    const state = recording.current;
    if (!state || state.finishing || !state.worklet) return;
    state.finishing = true;
    set("decoding");
    try {
      const rate = state.context.sampleRate;
      await new Promise((resolve) => {
        state.resolve = resolve;
        state.drain = setTimeout(resolve, 500);
        state.worklet.port.postMessage("stop");
      });
      closeMic(state);
      if (state !== recording.current) return;
      const audio = await convert(state.blocks, rate);
      state.blocks = [];
      if (state !== recording.current) return;
      const result = await api(
        "audio/transcriptions",
        audio,
        state.abort.signal,
      );
      if (state !== recording.current) return;
      const previous = latest.current.value;
      const inserted = [previous.trimEnd(), result.text]
        .filter(Boolean)
        .join(" ");
      if (inserted.length > max) {
        hold(result.text);
        clear("Текст длиннее поля. Сократите его перед вставкой.");
        return;
      }
      latest.current.change(inserted);
      remember({
        previous,
        inserted,
        start: inserted.length - result.text.length,
      });
      clear("Проверьте названия банков, суммы и даты перед отправкой.");
    } catch (e) {
      if (state !== recording.current) return;
      clear();
      fail(/[а-яё]/i.test(e.message) ? e.message : failed);
    }
  }
  async function start() {
    if (disabled || recording.current) return;
    fail("");
    tell("");
    remember(null);
    hold("");
    if (
      !window.isSecureContext ||
      !navigator.mediaDevices?.getUserMedia ||
      !window.AudioWorkletNode ||
      !window.OfflineAudioContext
    ) {
      fail(
        "Для диктовки нужен браузер с поддержкой записи звука и защищённое соединение.",
      );
      return;
    }
    const state = { blocks: [], abort: new AbortController() };
    recording.current = state;
    set("requesting");
    onBusy?.(true);
    try {
      state.context = new AudioContext();
      const mic = navigator.mediaDevices.getUserMedia({
        video: false,
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      const ready = Promise.all([
        state.context.resume(),
        state.context.audioWorklet.addModule("/pcm-recorder.js"),
      ]);
      await Promise.all([
        ready,
        mic.then((stream) => {
          if (recording.current === state) state.stream = stream;
          else stream.getTracks().forEach((t) => t.stop());
        }),
      ]);
      if (recording.current !== state) return;
      state.input = state.context.createMediaStreamSource(state.stream);
      state.worklet = new AudioWorkletNode(state.context, "radar-recorder", {
        channelCount: 1,
        channelCountMode: "explicit",
      });
      state.worklet.port.onmessage = ({ data }) => {
        if (recording.current !== state) return;
        if (!data) {
          state.resolve?.();
          return;
        }
        state.blocks.push(data);
        state.total = (state.total || 0) + data.length;
        if (state.total >= 90 * state.context?.sampleRate) stop();
      };
      state.worklet.onprocessorerror = () => {
        if (recording.current === state) {
          clear();
          fail(failed);
        }
      };
      state.input.connect(state.worklet).connect(state.context.destination);
      const started = performance.now();
      state.clock = setInterval(
        () => tick(Math.floor((performance.now() - started) / 1000)),
        500,
      );
      state.deadline = setTimeout(stop, 90000);
      state.stream.getAudioTracks()[0]?.addEventListener("ended", () => {
        if (recording.current === state) stop();
      });
      set("recording");
    } catch (e) {
      if (recording.current !== state) return;
      clear();
      fail(
        e.name === "NotAllowedError"
          ? "Нет доступа к микрофону. Разрешите его в браузере или введите текст."
          : failed,
      );
    }
  }
  const active = mode !== "idle";
  const status =
    mode === "requesting"
      ? "Ожидаем доступ к микрофону…"
      : mode === "decoding"
        ? "Распознаём на сервере Радара…"
        : mode === "recording"
          ? "Запись · до 90 секунд"
          : note;
  return (
    <div className="voiceControl">
      {!active && (
        <button
          type="button"
          className="voiceStart"
          disabled={disabled}
          onClick={start}
        >
          <Mic size={16} /> Диктовать
        </button>
      )}
      {mode === "recording" && (
        <button type="button" className="voiceStop" onClick={stop}>
          <Square size={13} fill="currentColor" /> Распознать{" "}
          <span>
            {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}
          </span>
        </button>
      )}
      {active && (
        <button type="button" className="voiceCancel" onClick={cancel}>
          <X size={16} /> Отменить диктовку
        </button>
      )}
      {error ? (
        <small role="alert">{error}</small>
      ) : (
        <small role="status">
          {status || "Звук обрабатывается в Радаре без сохранения записи."}
        </small>
      )}
      {!active && last?.inserted === value && (
        <button
          type="button"
          className="voiceCancel"
          disabled={disabled}
          onClick={() => {
            change(last.previous);
            remember(null);
            tell("");
          }}
        >
          <Undo2 size={15} /> Отменить вставку
        </button>
      )}
      {!active &&
        last &&
        last.inserted === value &&
        last.start !== undefined &&
        speechHints(value.slice(last.start)).map((hint) => {
          const inserted = value.slice(0, last.start) + hint.next;
          return (
            <button
              className="voiceStart"
              type="button"
              key={hint.from}
              disabled={disabled || inserted.length > max}
              onClick={() => {
                change(inserted);
                remember({ ...last, inserted });
                tell("Поправка внесена. Проверьте остальные слова.");
              }}
            >
              Заменить «{hint.from}» на «{hint.to}»?
            </button>
          );
        })}
      {rest && (
        <div className="voiceOverflow">
          <textarea
            aria-label="Сократить распознанный текст"
            rows={3}
            value={rest}
            onChange={(e) => hold(e.target.value)}
          />
          <button
            type="button"
            className="voiceStart"
            disabled={
              disabled || value.length + rest.length + Number(!!value) > max
            }
            onClick={() => {
              change([value, rest].filter(Boolean).join(" "));
              hold("");
              tell("");
            }}
          >
            Вставить в поле
          </button>
          <button
            type="button"
            className="voiceCancel"
            onClick={() => {
              hold("");
              tell("");
            }}
          >
            Закрыть
          </button>
        </div>
      )}
    </div>
  );
}
