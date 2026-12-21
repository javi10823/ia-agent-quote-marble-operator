/**
 * Playwright con BACKEND REAL de test (PR 5 del plan de evaluación).
 *
 * Qué levanta:
 *  1. la API real (api/tests/golden/servidor_e2e.py): FastAPI completa, SQLite descartable, el modelo contestado por
 *     cassettes escritos a mano y la red cerrada. Escucha solo en 127.0.0.1:8765.
 *  2. la web ya compilada (`next build` + `next start`, sin compilación en caliente) en 127.0.0.1:3187, apuntando a
 *     esa API.
 * No llama a ningún servicio externo ni a producción. Los specs viven en tests/e2e-real (el config normal, que corre
 * contra mocks, no los levanta).
 *
 * Local:  E2E_PYTHON=<python con las dependencias de api/> npm run test:e2e:real
 * Sin reintentos a propósito: un test inestable se arregla, no se repite.
 */
import { defineConfig, devices } from "@playwright/test";
import { API, CLAVE_TEST, USUARIO_TEST, WEB } from "./tests/e2e-real/comun";

const python = process.env.E2E_PYTHON || "python";

export default defineConfig({
  testDir: "./tests/e2e-real",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: !!process.env.CI,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["list"], ["github"]] : [["list"]],
  use: {
    baseURL: WEB,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `${python} -m tests.golden.servidor_e2e`,
      cwd: "../api",
      url: `${API}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: { E2E_USER: USUARIO_TEST, E2E_PASS: CLAVE_TEST, E2E_WEB_ORIGIN: WEB },
    },
    {
      command: "npm run build && npm run start -- -H 127.0.0.1 -p 3187",
      url: `${WEB}/login`,
      reuseExistingServer: false,
      timeout: 600_000,
      env: { NEXT_PUBLIC_API_URL: API },
    },
  ],
});
