FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS native

RUN apt-get update && apt-get install -y --no-install-recommends build-essential ca-certificates curl zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
ENV CARGO_HOME=/opt/cargo RUSTUP_HOME=/opt/rustup PATH="/opt/cargo/bin:${PATH}"
WORKDIR /build
COPY rust-toolchain.toml ./
RUN curl -fsSL https://sh.rustup.rs -o /tmp/rustup.sh \
    && sh /tmp/rustup.sh -y --default-toolchain none \
    && rustup toolchain install --no-self-update \
    && rm /tmp/rustup.sh
RUN python3 -m pip install --no-cache-dir maturin==1.16.0 z3-solver==5.4.1.0 \
    && ln -s "$(python3 -c 'from pathlib import Path; import z3; print(Path(z3.__file__).parent / "lib")')" /opt/z3
ENV Z3_LIBRARY_PATH_OVERRIDE=/opt/z3 LD_LIBRARY_PATH=/opt/z3 PYO3_PYTHON=/usr/local/bin/python3

# Compile third-party dependencies using only the locked manifests. Remove the
# stub crate's artifacts so Cargo always compiles the real sources copied below.
COPY Cargo.toml Cargo.lock LICENSE ./
COPY crates/oeis-core/Cargo.toml crates/oeis-core/
COPY crates/oeis-bigint-guest/Cargo.toml crates/oeis-bigint-guest/
RUN mkdir -p crates/oeis-core/src crates/oeis-bigint-guest/src \
    && touch crates/oeis-core/src/lib.rs crates/oeis-bigint-guest/src/lib.rs \
    && PYO3_BUILD_EXTENSION_MODULE=1 cargo build --release --locked -p oeis-core --features pyo3 --lib \
    && cargo clean --release -p oeis-core

COPY crates/oeis-bigint-guest/src/ crates/oeis-bigint-guest/src/
RUN cargo build --release --locked -p oeis-bigint-guest --target wasm32-unknown-unknown --target-dir target/guest
COPY crates/oeis-core/build.rs crates/oeis-core/
COPY crates/oeis-core/src/ crates/oeis-core/src/
COPY pyproject.toml THIRD_PARTY_NOTICES.md ./
COPY licenses/ licenses/
RUN mkdir -p src/oeis_learn && touch src/oeis_learn/__init__.py \
    && maturin build --release --locked --compatibility linux --out /tmp/native-wheel \
    && rm -r /tmp/native-wheel

# Maturin reuses its compiled extension and includes the current Python files
# and revision in the installed wheel, even on a Python-only revision.
COPY src/oeis_learn/ src/oeis_learn/
ARG OEIS_CODE_REVISION
RUN printf '%s\n' "$OEIS_CODE_REVISION" > src/oeis_learn/_build_revision.txt \
    && env -u OEIS_CODE_REVISION maturin build --release --locked --compatibility linux --out /dist

FROM scratch AS wheels
COPY --from=native /dist/ /

FROM rocm/pytorch:rocm10.2.0_ubuntu24.04_py3.12_pytorch_release_2.15.0@sha256:fe66c7b7b2d746d028471685eab44b399c8a31b89a66bf5ca6c6473cd5432fb1 AS workstation
RUN apt-get update && apt-get install -y --no-install-recommends git git-lfs \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m pip install --no-cache-dir z3-solver==5.4.1.0
WORKDIR /opt/oeis-learn
RUN --mount=type=bind,from=wheels,target=/wheels \
    python3 -m pip install --no-cache-dir --no-index /wheels/*.whl
ARG OEIS_CODE_REVISION
LABEL org.opencontainers.image.revision="${OEIS_CODE_REVISION}"
ENTRYPOINT ["oeis-learn"]

# The stopped importer and its installed recovery readers use the same backend.
RUN python3 -m pip install --no-cache-dir --only-binary=:all: --no-deps pyarrow==27.0.0 \
    && python3 -c 'import pyarrow.parquet'

FROM workstation AS storage-comparison
COPY scripts/migrate_storage.py scripts/storage_runtime.py scripts/storage-runtime.sh scripts/migrate-storage.sh ./scripts/

FROM workstation AS runtime
