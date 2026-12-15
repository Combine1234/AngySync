FROM python:3.12-slim AS builder
WORKDIR /opt/angysync
RUN python -m pip install --no-cache-dir uv==0.13.7
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY angysync ./angysync
RUN uv sync --locked --no-dev --no-editable --no-python-downloads

FROM python:3.12-slim
WORKDIR /opt/angysync
COPY --from=builder /opt/angysync/.venv .venv
RUN mkdir /data && chown 10001:10001 /data
ENV PATH="/opt/angysync/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
EXPOSE 8844
ENTRYPOINT ["angysync"]
CMD ["serve", "--host", "0.0.0.0", "--data", "/data"]
