# syntax=docker/dockerfile:1
#
# The engine as an HTTP JSON service; see docs/service.md.
#
#   docker build -t mobiroute .
#   docker run --rm -p 8080:8080 mobiroute
#
# The builder compiles the Rust kernel and collects the wheels of the package
# and its dependencies. The runtime stage installs those wheels and nothing
# else: no compiler, no Rust toolchain, no package index.

ARG PYTHON_IMAGE=python:3.12-slim

FROM ${PYTHON_IMAGE} AS builder

# gcc and libc6-dev are the linker the Rust kernel needs; curl fetches rustup.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

ARG RUST_TOOLCHAIN=stable
ENV RUSTUP_HOME=/opt/rustup \
    CARGO_HOME=/opt/cargo \
    PATH=/opt/cargo/bin:$PATH \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore
RUN curl --proto '=https' --tlsv1.2 -sSf -o /tmp/rustup-init.sh https://sh.rustup.rs \
    && sh /tmp/rustup-init.sh -y --no-modify-path --profile minimal \
        --default-toolchain "$RUST_TOOLCHAIN" \
    && rm /tmp/rustup-init.sh \
    && pip install "maturin>=1.7,<2"

WORKDIR /build

# The kernel first: it changes less often than the Python code, so its
# layer stays cached. The wheel is installed only by the stage below, on the
# same base image, so it skips the manylinux audit.
COPY native/mobiroute_native native/mobiroute_native
RUN maturin build --release --locked --compatibility linux --interpreter python3 \
        --manifest-path native/mobiroute_native/Cargo.toml --out /wheels

COPY pyproject.toml README.md LICENSE ./
COPY src src
RUN pip wheel --wheel-dir /wheels .


FROM ${PYTHON_IMAGE}

LABEL org.opencontainers.image.title="mobiroute" \
      org.opencontainers.image.description="Vehicle routing engine as an HTTP JSON service" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/KonkovDV/SynAPS-MobiRoute"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

# Mounted, not copied: the wheels leave no layer behind.
RUN --mount=type=bind,from=builder,source=/wheels,target=/wheels \
    pip install --no-index --find-links=/wheels /wheels/*.whl

# A numeric user, so Kubernetes can check runAsNonRoot without reading
# /etc/passwd. It owns nothing: the service writes no files.
RUN groupadd --gid 10001 mobiroute \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin mobiroute
USER 10001:10001

EXPOSE 8080

# The slim image has no curl. Proxy variables are ignored: the probe is local.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8080/healthz', timeout=4)"]

# Arguments given to `docker run` are appended, e.g. --max-time-limit 30.
ENTRYPOINT ["mobiroute", "serve", "--host", "0.0.0.0", "--port", "8080"]
