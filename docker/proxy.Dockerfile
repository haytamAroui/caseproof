FROM nginxinc/nginx-unprivileged:1.27-alpine

USER root
COPY docker/nginx/nginx.conf /etc/nginx/nginx.conf
COPY docker/nginx/caseproof.conf.template /etc/nginx/templates/caseproof.conf.template
RUN printf '#!/bin/sh\nset -eu\ncase "$CASEPROOF_HTTPS_ORIGIN" in *[!a-zA-Z0-9.:/-]*) exit 1;; esac\necho "$CASEPROOF_HTTPS_ORIGIN" | grep -Eq "^https://[a-zA-Z0-9.-]+(:[1-9][0-9]{0,4})?$" || exit 1\ncase "$CASEPROOF_HTTPS_ORIGIN" in https://*:*) test "${CASEPROOF_HTTPS_ORIGIN##*:}" -le 65535;; esac\nmkdir -p /tmp/nginx-conf /tmp/client_temp /tmp/proxy_temp /tmp/fastcgi_temp /tmp/uwsgi_temp /tmp/scgi_temp\n' \
      > /docker-entrypoint.d/15-mkdir-nginx-conf.sh \
    && chmod 0755 /docker-entrypoint.d/15-mkdir-nginx-conf.sh
USER 101

ENV NGINX_ENVSUBST_OUTPUT_DIR=/tmp/nginx-conf \
    NGINX_ENVSUBST_FILTER="^(CASEPROOF_PROXY_SHARED_SECRET|CASEPROOF_HTTPS_ORIGIN)$"

EXPOSE 8080 8443
