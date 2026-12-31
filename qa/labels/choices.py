"""Score only the specified single tokens, without free generation or tool calls."""

from pathlib import Path
from shutil import disk_usage


def require_space(folder, *, starting=False):
    # The model and the output can live on different volumes. Leave room for swap.
    minimum = 4_000_000_000 if starting else 2_500_000_000
    if min(disk_usage(path).free for path in (folder, Path.home())) < minimum:
        raise RuntimeError("Мало свободного места для локальной разметки")


def bound_cache(mx):
    # Repeated prefill with variable input shapes retains large reusable buffers.
    mx.set_cache_limit(192 * 1024**2)


def option_scores(engine, tok, prompt, options, *, chat, max_tokens=None):
    import mlx.core as mx

    ids = []
    for option in options:
        (token,) = tok.encode(option, add_special_tokens=False)
        if tok.decode([token]) != option:
            raise ValueError("Категория не представлена одним токеном")
        if token in ids:
            raise ValueError("Варианты ответа должны соответствовать разным токенам")
        ids.append(token)
    if chat:
        prompt = tok.apply_chat_template(
            [dict(role="user", content=prompt)],
            tokenize=False,
            enable_thinking=False,
            add_generation_prompt=True,
        )
    ids_in = tok.encode(
        prompt,
        add_special_tokens=tok.bos_token is None
        or not prompt.startswith(tok.bos_token),
    )
    if max_tokens is not None and len(ids_in) > max_tokens:
        raise ValueError("Длина вопроса превышает лимит")
    logits = engine(mx.array([ids_in]))[0, -1, :]
    return mx.softmax(logits[mx.array(ids)].astype(mx.float32)).tolist()
