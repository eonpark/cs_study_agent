FROM ghcr.io/astral-sh/uv:0.13.15 AS uv

FROM python:3.13-slim
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# 의존성은 소스보다 먼저 설치해서 소스만 바뀌면 캐시를 쓴다.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY src ./src
RUN uv sync --locked --no-dev --no-editable --no-cache \
  && useradd --system --uid 10001 study \
  && install -d -o study /data
USER study
# /data는 볼륨, 커리큘럼은 저장소 파일을 읽기 전용으로 마운트한다(compose.yaml).
ENV PATH=/app/.venv/bin:$PATH STUDY_DB_PATH=/data/study.db STUDY_TOPICS_PATH=/curriculum/topics.yaml
EXPOSE 8765
CMD ["study-mcp", "--transport", "streamable-http", "--host", "0.0.0.0"]
