"""Score only the specified digit tokens, without free generation or tool calls."""


def digit_scores(engine, tok, prompt, options, *, chat, max_tokens=None):
    import mlx.core as mx

    ids = []
    for option in options:
        (token,) = tok.encode(option, add_special_tokens=False)
        if tok.decode([token]) != option:
            raise ValueError("Категория не представлена одним токеном")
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
