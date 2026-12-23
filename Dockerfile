FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.14.11-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193 AS base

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
