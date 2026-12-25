FROM node:22.16.0-alpine AS build
ARG NPM_REGISTRY=
WORKDIR /src
COPY --from=frontend package.json package-lock.json ./
RUN if [ -n "$NPM_REGISTRY" ]; then npm config set registry "$NPM_REGISTRY"; fi \
    && npm ci
COPY --from=frontend . .
RUN npm run build && test -s dist/index.html

FROM nginx:1.28.0-alpine
COPY default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist/ /usr/share/nginx/html/
