ARG PYTHON_IMAGE=python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
FROM ${PYTHON_IMAGE} AS cli
COPY download_cli.py /tmp/download_cli.py
RUN python /tmp/download_cli.py
FROM ${PYTHON_IMAGE}
RUN apk add --no-cache tzdata
WORKDIR /app
COPY --from=cli /usr/local/bin/duplicacy /usr/local/bin/duplicacy
COPY runtime_config.py connections.py management.py app.py app.js index.html style.css icon.svg icon.png /app/
COPY LICENSE THIRD_PARTY_NOTICES.md /usr/share/doc/tower-backup/
COPY licenses/ /usr/share/doc/tower-backup/licenses/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=UTC
ARG VERSION=0.1.0
ARG REVISION=unknown
LABEL org.opencontainers.image.title="Tower Backup" org.opencontainers.image.version=$VERSION org.opencontainers.image.revision=$REVISION org.opencontainers.image.source="https://github.com/matthewjackson446/tower-backup" org.opencontainers.image.licenses="MIT"
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/status', timeout=3)" || exit 1
CMD ["python", "/app/app.py"]
