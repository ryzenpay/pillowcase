FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

WORKDIR /app
COPY pyproject.toml README.md LICENSE /app/
COPY pillowcase/ /app/pillowcase/
RUN pip install --no-cache-dir --no-deps .

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

RUN useradd --create-home --uid 10001 pillow \
    && mkdir -p /input /output /config \
    && chown -R pillow:pillow /input /output /config

# Runs unprivileged. The chown above only covers the image's own directories:
# a bind-mounted /output keeps its host ownership, so `docker run -v` callers
# need `--user "$(id -u):$(id -g)"`. The multi-stage COPY path is unaffected.
USER pillow

ENTRYPOINT ["/entrypoint.sh"]
