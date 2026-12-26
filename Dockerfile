FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.15.3-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b AS base

FROM base AS build

COPY --from=uv /uv /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/guessit \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /src
COPY . .

RUN uv sync --locked --no-default-groups --group image --no-editable

FROM base

LABEL org.opencontainers.image.authors="Rémi Alvergnat <toilal.dev@gmail.com>"

RUN adduser -D -u 1000 guessit

COPY --from=build /opt/guessit /opt/guessit

ENV PATH="/opt/guessit/bin:${PATH}"

USER 1000
WORKDIR /home/guessit

ENTRYPOINT ["guessit"]
