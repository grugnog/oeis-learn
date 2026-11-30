FROM rocm/pytorch:rocm10.2.0_ubuntu24.04_py3.12_pytorch_release_2.15.0@sha256:fe66c7b7b2d746d028471685eab44b399c8a31b89a66bf5ca6c6473cd5432fb1

RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
ENV CARGO_HOME=/opt/cargo RUSTUP_HOME=/opt/rustup PATH="/opt/cargo/bin:${PATH}"
RUN curl -fsSL https://sh.rustup.rs -o /tmp/rustup.sh \
    && sh /tmp/rustup.sh -y --profile minimal --target wasm32-unknown-unknown \
    && rm /tmp/rustup.sh
RUN python3 -m pip install --no-cache-dir z3-solver==5.4.1.0 \
    && ln -s "$(python3 -c 'from pathlib import Path; import z3; print(Path(z3.__file__).parent / "lib")')" /opt/z3
ENV Z3_LIBRARY_PATH_OVERRIDE=/opt/z3 LD_LIBRARY_PATH="/opt/z3:${LD_LIBRARY_PATH}"
WORKDIR /opt/oeis-learn
COPY Cargo.toml Cargo.lock pyproject.toml ./
COPY crates crates
COPY src src
ARG OEIS_CODE_REVISION
LABEL org.opencontainers.image.revision="${OEIS_CODE_REVISION}"
RUN OEIS_CODE_REVISION="$OEIS_CODE_REVISION" python3 -m pip install --no-cache-dir . && rm -rf target
ENTRYPOINT ["oeis-learn"]
