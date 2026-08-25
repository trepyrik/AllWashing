FROM nginx:1.27.5-alpine

ARG SOURCE_FINGERPRINT

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY build/web /usr/share/nginx/html

RUN test -n "$SOURCE_FINGERPRINT" \
    && test "$(cat /usr/share/nginx/html/.allwashing-source-fingerprint)" = "$SOURCE_FINGERPRINT" \
    && rm /usr/share/nginx/html/.allwashing-source-fingerprint

EXPOSE 80

HEALTHCHECK --interval=5s --timeout=3s --retries=20 \
    CMD wget --quiet --spider http://127.0.0.1/ || exit 1
