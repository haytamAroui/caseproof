FROM nginxinc/nginx-unprivileged:1.27-alpine

USER root
COPY docker/nginx/nginx.conf /etc/nginx/nginx.conf
COPY docker/nginx/caseproof.conf.template /etc/nginx/templates/caseproof.conf.template
RUN printf '#!/bin/sh\nset -eu\nmkdir -p /tmp/nginx-conf /tmp/client_temp /tmp/proxy_temp /tmp/fastcgi_temp /tmp/uwsgi_temp /tmp/scgi_temp\n' \
      > /docker-entrypoint.d/15-mkdir-nginx-conf.sh \
    && chmod 0755 /docker-entrypoint.d/15-mkdir-nginx-conf.sh
USER 101

ENV NGINX_ENVSUBST_OUTPUT_DIR=/tmp/nginx-conf \
    NGINX_ENVSUBST_FILTER=CASEPROOF_PROXY_SHARED_SECRET

EXPOSE 8080 8443
