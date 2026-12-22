# Builds the screens once and serves them with Caddy, which also proxies /api and handles HTTPS.
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM caddy:2
COPY --from=build /app/dist /srv
COPY Caddyfile.prod /etc/caddy/Caddyfile
