# Verificar «Corregir a mano» (paso 4) contra el backend real, en local

Nunca contra Railway/Vercel de producción.

1. Postgres descartable: `docker run -d --name marble_e2e_pg -e POSTGRES_USER=marble -e POSTGRES_PASSWORD=marble_dev -e POSTGRES_DB=marble_operator -p 5440:5432 postgres:16-alpine`
2. API (desde `api/`, puerto libre, p. ej. 8001) con `DATABASE_URL=postgresql+asyncpg://marble:marble_dev@localhost:5440/marble_operator`, `SECRET_KEY`, `GOOGLE_DRIVE_FOLDER_ID=test-folder` y `CORS_ORIGINS=["http://localhost:3000"]`.
3. Sembrar: crear usuario (`POST /api/auth/create-user`) y un `Quote` con `quote_breakdown = calculate_quote({...})` (material del catálogo, piezas, colocación) más un `dual_read_result` si se quiere probar `PATCH /options`.
4. Web: `NEXT_PUBLIC_API_URL=http://localhost:8001 npm run dev`.
5. Smoke: `E2E_LOCAL_BACKEND=1 E2E_QUOTE_ID=<id> E2E_USER=<u> E2E_PASS=<p> NEXT_PUBLIC_API_URL=http://localhost:8001 npx playwright test calculo-editable-backend-local`.

`POST /api/quotes/{id}/regenerate` sin credenciales de Drive genera PDF y Excel locales (el upload falla y queda registrado, sin afectar los archivos en `api/output/`).
