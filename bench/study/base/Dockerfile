# The image every task of the study starts from. Build it once:
#
#     docker build -t blamebox-study-base:1 bench/study/base
#
# The agent is installed here, at the version the configs name. Otherwise Harbor would download it
# again for every trial.
FROM node:22-slim AS agent
RUN npm install -g @anthropic-ai/claude-code@2.1.358

FROM python:3.12-slim
COPY --from=agent /usr/local/bin/node /usr/local/bin/node
COPY --from=agent /usr/local/lib/node_modules/@anthropic-ai /usr/local/lib/node_modules/@anthropic-ai
COPY --from=agent /usr/local/bin/claude /usr/local/bin/claude
COPY --chmod=755 handbook.py /usr/local/bin/handbook
WORKDIR /app
STOPSIGNAL SIGKILL
