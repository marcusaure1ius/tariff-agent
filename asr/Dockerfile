FROM rust:1.95-slim-bookworm AS builder
WORKDIR /tinyasr
COPY upstream/Cargo.toml ./
COPY upstream/src ./src
COPY upstream/LICENSE upstream/README.md ./
RUN cargo rustc --offline --lib --release --features c-api --crate-type cdylib && strip target/release/libtinyasr.so

FROM python:3.12-slim
WORKDIR /speech
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ASR_HOST=0.0.0.0
COPY --from=builder /tinyasr/target/release/libtinyasr.so ./
COPY upstream/LICENSE upstream/README.md ./licenses/tinyasr/
COPY upstream/models ./models
RUN python -c "import gzip, pathlib; files=list(pathlib.Path('models').glob('*.gz')); assert len(files)==2; [p.with_suffix('').write_bytes(gzip.decompress(p.read_bytes())) for p in files]; [p.unlink() for p in files]"
COPY asr/decoder.py asr/server.py ./asr/
USER 11002:11002
CMD ["python", "-m", "asr.server"]
