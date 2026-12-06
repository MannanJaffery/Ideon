# syntax=docker/dockerfile:1
FROM node:22.12.0-alpine3.21 AS build
WORKDIR /app
COPY services/ui/package.json services/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY services/ui/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27.3-alpine
USER root
RUN apk upgrade --no-cache
COPY --from=build /app/dist /usr/share/nginx/html
COPY services/ui/nginx.conf.template /etc/nginx/ideon.conf.template
COPY services/ui/docker-entrypoint.sh /docker-entrypoint-ideon.sh
USER root
RUN apk upgrade --no-cache && sed -i 's/\r$//' /docker-entrypoint-ideon.sh
USER 101
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
ENTRYPOINT ["/bin/sh", "/docker-entrypoint-ideon.sh"]
