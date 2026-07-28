FROM node:22-alpine AS interior-build
WORKDIR /interior
COPY templo-integrarse-interior/package.json templo-integrarse-interior/package-lock.json ./
RUN npm ci
COPY templo-integrarse-interior/astro.config.mjs templo-integrarse-interior/tsconfig.json ./
COPY templo-integrarse-interior/src ./src
COPY templo-integrarse-interior/public ./public
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INTERIOR_DIST=/app/interior-dist
COPY backend-templo-integrarse/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend-templo-integrarse/app ./app
COPY --from=interior-build /interior/dist ./interior-dist
RUN useradd --create-home --uid 10001 templo && chown -R templo:templo /app
USER templo
EXPOSE 8010
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
