"""TinyASR ABI 10, Russian. Reuse model weights only. Every utterance has a new decoder."""

import ctypes as ffi
import json
import os
import sys
from array import array
from pathlib import Path

RATE = 16000
MIN_BYTES = RATE // 2
MAX_BYTES = RATE * 2 * 90
HINTS = "Альфа-Банк Сбербанк ВТБ Т-Банк Точка ПСБ БСПБ Сбер РКО овернайт депозит накопительный счёт налоговая копилка тройки пятёрки десятки"
Ptr, Str, Len, UInt = ffi.c_void_p, ffi.c_char_p, ffi.c_size_t, ffi.c_uint32


class Decoder:
    def __init__(self, library, directory, *, beam=3, hints=HINTS):
        self.library = ffi.CDLL(str(library))
        self.beam = beam
        self.hints = hints.encode()

        def bind(key, restype, *args):
            f = getattr(self.library, "tinyasr_" + key)
            f.argtypes = list(args)
            f.restype = restype
            return f

        if bind("version", UInt)() != 10:
            raise RuntimeError("Unexpected decoder ABI")
        model = Path(directory)
        error = ffi.create_string_buffer(512)
        self.handle = bind("load_file", Ptr, Str, Str, Str, Len)(
            os.fsencode(model / "en-ru-uk.tzf"),
            os.fsencode(model / "silero_vad.onnx"),
            error,
            len(error),
        )
        if not self.handle:
            raise RuntimeError("Failed to load recognition model")
        self.free = bind("free", None, Ptr)
        bind("set_threads", None, Ptr, UInt)(self.handle, 1)
        self.new = bind("file_new", Ptr, Ptr, Str, UInt, Str, Len)
        self.context = bind("file_set_context", None, Ptr, Str, Str, Str, ffi.c_float)
        self.push = bind("file_push", None, Ptr, Ptr, Len)
        self.pull = bind("file_next", Str, Ptr)
        self.finish = bind("file_finish", None, Ptr)
        self.release = bind("file_free", None, Ptr)

    def close(self):
        if self.handle:
            self.free(self.handle)
            self.handle = None

    def transcribe(self, pcm):
        if not self.handle or not MIN_BYTES <= len(pcm) <= MAX_BYTES or len(pcm) % 2:
            raise ValueError("Invalid audio length")
        error = ffi.create_string_buffer(512)
        stream = self.new(self.handle, b"ru", self.beam, error, len(error))
        if not stream:
            raise RuntimeError("Failed to create decoder")
        words = []

        def receive():
            while part := self.pull(stream):
                for token in json.loads(part):
                    if not token.get("join") and words:
                        words.append(" ")
                    words.append(token["text"])

        try:
            if self.hints:
                self.context(stream, self.hints, None, None, 1.8)
            offset = 2 * RATE
            for i in range(0, len(pcm), offset):
                samples = array("h", pcm[i : i + offset])
                if sys.byteorder != "little":
                    samples.byteswap()
                floats = array("f", (v / 32768 for v in samples))
                address, count = floats.buffer_info()
                self.push(stream, address, count)
                receive()
            self.finish(stream)
            receive()
            return "".join(words).strip()
        finally:
            self.release(stream)
