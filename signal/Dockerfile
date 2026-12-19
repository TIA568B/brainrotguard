# signal-cli, built from the official release tarball (native build: no JRE needed).
# Version, tarball SHA-256 and the release signing key are pinned; the build fails on any mismatch.
# Signing key: AsamK (signal-cli author), fingerprint FA10826A74907F9EC6BBB7FC2BA2CD21B5B09570,
# copied from https://github.com/AsamK.gpg into asamk.gpg. Update the three ARGs together.
ARG BASE=debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c

FROM ${BASE} AS fetch
ARG SIGNAL_CLI_VERSION=0.14.11
ARG SIGNAL_CLI_SHA256=ec27e647a24fc308fa538bdedc5e47bb3029d4736993f3a067e5ffa3b834310a
ARG SIGNAL_CLI_SIGNER=FA10826A74907F9EC6BBB7FC2BA2CD21B5B09570
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && rm -rf /var/lib/apt/lists/*
COPY asamk.gpg /tmp/asamk.gpg
RUN set -eu; base="https://github.com/AsamK/signal-cli/releases/download/v${SIGNAL_CLI_VERSION}"; \
    f="signal-cli-${SIGNAL_CLI_VERSION}-Linux-native.tar.gz"; \
    curl -fsSL --retry 3 -o /tmp/s.tgz "$base/$f"; curl -fsSL --retry 3 -o /tmp/s.tgz.asc "$base/$f.asc"; \
    echo "${SIGNAL_CLI_SHA256}  /tmp/s.tgz" | sha256sum -c -; \
    export GNUPGHOME="$(mktemp -d)"; gpg --batch --quiet --import /tmp/asamk.gpg; \
    gpg --batch --status-fd 1 --verify /tmp/s.tgz.asc /tmp/s.tgz 2>/dev/null | grep -q "VALIDSIG ${SIGNAL_CLI_SIGNER}"; \
    mkdir /out; tar xzf /tmp/s.tgz -C /out; test -x /out/signal-cli

FROM ${BASE}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl qrencode \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -r -u 1001 -m -d /home/signal -s /usr/sbin/nologin signal \
    && install -d -o 1001 -g 1001 -m 700 /var/lib/signal-cli
COPY --from=fetch /out/signal-cli /usr/local/bin/signal-cli
USER 1001:1001
VOLUME /var/lib/signal-cli
# JSON-RPC over HTTP, reachable only on the Docker-internal network. The endpoint has no auth: never publish it.
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 CMD curl -fsS -m 4 http://127.0.0.1:8080/api/v1/check || exit 1
ENTRYPOINT ["signal-cli", "--config", "/var/lib/signal-cli"]
CMD ["daemon", "--http", "0.0.0.0:8080", "--receive-mode", "on-start", "--ignore-attachments", "--ignore-stories"]
