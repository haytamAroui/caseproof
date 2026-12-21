FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY docker/nginx/nginx.conf /etc/nginx/nginx.conf
COPY docker/nginx/caseproof.conf.template /etc/nginx/templates/caseproof.conf.template

ENV NGINX_ENVSUBST_OUTPUT_DIR=/tmp/nginx-conf \
    NGINX_ENVSUBST_FILTER=CASEPROOF_PROXY_SHARED_SECRET

EXPOSE 8080 8443
