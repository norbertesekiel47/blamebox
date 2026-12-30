FROM python:3.12-slim
WORKDIR /app
COPY app/ /app/
# The container only waits, and would sit out a 10 second grace period when stopped.
STOPSIGNAL SIGKILL
