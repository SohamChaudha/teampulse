# ==========================================
# Stage 1: Build Stage (Node.js LTS)
# ==========================================
FROM node:22-alpine AS builder

WORKDIR /app/frontend

# Install dependencies reproducibly before copying source to optimize layer caching
COPY package.json package-lock.json ./
RUN npm ci

# Default to "/" so frontend/src/config/env.js computes API_BASE_URL="" (same-origin Nginx proxy)
# Pass --build-arg VITE_API_BASE_URL=https://api.example.com only if serving frontend/backend cross-origin
ARG VITE_API_BASE_URL=/
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

# Copy frontend source & build production static bundle into /app/frontend/dist
COPY index.html vite.config.js ./
COPY src/ ./src/
RUN npm run build

# ==========================================
# Stage 2: Production Runtime Stage (Nginx)
# ==========================================
FROM nginx:1.27-alpine AS runtime

# Replace default Nginx site config with TeamPulse SPA + FastAPI reverse-proxy config
RUN rm -f /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy only compiled Vite static artifacts from builder stage (zero Node/npm/source artifacts)
COPY --from=builder /app/frontend/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:80/nginx-health || exit 1

CMD ["nginx", "-g", "daemon off;"]
