# ==========================================
# Stage 1: Build Stage (Node.js LTS)
# ==========================================
FROM node:22-alpine AS builder

WORKDIR /app/frontend

COPY package.json package-lock.json ./
RUN npm ci

ARG VITE_API_BASE_URL=/
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

COPY index.html vite.config.js ./
COPY src/ ./src/
RUN npm run build

# ==========================================
# Stage 2: Unprivileged Hardened Runtime (Nginx Slim)
# ==========================================
FROM nginx:1.30-alpine-slim AS runtime

# Configure unprivileged Nginx:
# - Update base packages (zlib/expat/openssl patches)
# - Move pid to /tmp/nginx.pid and drop root-only `user` directive
# - Remove default config and install TeamPulse SPA + proxy config on port 8080
RUN apk upgrade --no-cache \
    && sed -i '/^user /d' /etc/nginx/nginx.conf \
    && sed -i 's|pid .*|pid /tmp/nginx.pid;|' /etc/nginx/nginx.conf \
    && rm -f /etc/nginx/conf.d/default.conf \
    && chown -R nginx:nginx /var/cache/nginx /var/log/nginx

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder --chown=nginx:nginx /app/frontend/dist /usr/share/nginx/html

USER nginx

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/nginx-health || exit 1

CMD ["nginx", "-g", "daemon off;"]
