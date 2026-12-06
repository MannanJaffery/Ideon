FROM node:22-alpine AS build
WORKDIR /app
COPY services/ui/package.json ./
RUN npm install
COPY services/ui/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
USER root
RUN apk upgrade --no-cache
COPY --from=build /app/dist /usr/share/nginx/html
COPY services/ui/docker-entrypoint.sh /docker-entrypoint.sh
USER 101
EXPOSE 8080
ENTRYPOINT ["/bin/sh", "/docker-entrypoint.sh"]
