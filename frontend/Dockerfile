# Build stage
FROM node:22-alpine AS build

WORKDIR /app

# Install dependencies (cached layer)
COPY package.json ./
RUN yarn install --network-timeout 600000 || npm install

# Copy source
COPY . .

# Inject runtime backend URL at build time
ARG REACT_APP_BACKEND_URL
ENV REACT_APP_BACKEND_URL=$REACT_APP_BACKEND_URL

# Production build
RUN CI=true yarn build

# Serve stage
FROM nginx:alpine

# SPA fallback config
RUN echo 'server { \
    listen 80; \
    root /usr/share/nginx/html; \
    index index.html; \
    location / { try_files $uri $uri/ /index.html; } \
    location /sw.js { add_header Cache-Control "no-cache"; } \
}' > /etc/nginx/conf.d/default.conf

COPY --from=build /app/build /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
