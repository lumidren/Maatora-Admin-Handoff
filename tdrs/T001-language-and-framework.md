# T001 — Language and framework

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Backend part written by Omar (backend), frontend part by lumidren (UI).
## Decision

- **Backend (`BE` — lives in `backend/`, entry point `backend/app/main.py` / `app.main:app`):**
  - **Runtime:** Python `3.13.15`
  - **Web framework:** FastAPI `0.168.0`
  - **ASGI server:** Uvicorn `0.56.0` (plain `uvicorn==0.56.0`, without `[standard]` extras)
  - **Upload parser:** python-multipart `0.0.34`
- **Frontend (`UI` — owned by lumidren, lives in `frontend/`, entry point `frontend/src/main.tsx`):** consumes the backend REST API (`tdrs/T003`).
  - **Language and UI library:** TypeScript `6.0.3`, React `19.3.1` and react-dom `19.3.1`
  - **Type definitions:** @types/react `19.3.3`, @types/react-dom `19.3.0`, @types/node `24.19.4` (for `vite.config.ts` and Node scripts)
  - **Build and dev server:** Vite `8.4.0` with @vitejs/plugin-react `6.3.0`, on Node.js `24.11.1` (LTS)
  - **Pages and server data:** React Router `8.5.3`, TanStack Query `5.108.4`
  - **Frontend checks:** Vitest `5.1.2` with @testing-library/react `16.3.3`, @testing-library/jest-dom `8.0.0` and jsdom `29.1.1`; ESLint `10.15.0` with @eslint/js `10.0.1`, globals `17.14.0`, typescript-eslint `8.74.0` and eslint-plugin-react-hooks `7.1.1`; Prettier `3.10.1`; `tsc --noEmit` for types
  - **Styling, components and charts:** `tdrs/T006`

## Why

- **Python `3.13.15` *(vs Node/Go)*:** Matches backend team strength for a standalone greenfield build (`P001`) under a tight deadline, with prebuilt binary wheels for every chosen library across Linux, macOS and Windows.
- **FastAPI `0.168.0` *(vs Django/Flask)*:** Maps cleanly to our 4 layers via `Depends`, auto-generates `/openapi.json` so lumidren can build UI in parallel against an exact contract, and runs sync `def` routes in a worker threadpool, so sync SQLAlchemy (`tdrs/T002`) never blocks the event loop. Safety against double booking (`P008`) comes from PostgreSQL constraints and transactions (`tdrs/T002`), not from the threadpool.
- **Plain Uvicorn `0.56.0` *(vs `uvicorn[standard]` or Gunicorn)*:** Pure-Python ASGI server (`click` + `h11` only) with built-in `--reload`; skips unused extras (`websockets`, `pyyaml`) and Linux-only `uvloop` so both laptops behave identically without Docker (`tdrs/T008`).
- **python-multipart `0.0.34`:** Required by FastAPI to parse 10 MB PDF uploads for signed contracts (`P004`) and purchase receipts (`P009`).
- **React + Vite single-page app *(vs Next.js / Vue / plain HTML and JavaScript)*:** The biggest component ecosystem, including the accessible components chosen in `tdrs/T006`; Vite starts in under a second. A signed-in internal tool needs no server rendering, so Next.js would only add a second server next to FastAPI. Vue and Angular have fewer ready accessible components for our design approach. The first version was plain JavaScript and grew into one huge untyped script that was hard to change safely.
- **TypeScript `6.0.3`, not 7:** TypeScript 7.0.2 is the newest, but typescript-eslint `8.74.0` supports only TypeScript below 6.1, so 7 would break linting on day one. Types let the UI check every request and response against the backend's `/openapi.json` (`tdrs/T003`).
- **TanStack Query `5.108.4` *(vs hand-written fetch and state)*:** One setting (`refetchInterval: 30_000`) gives the 30-second live refresh inside an In Progress shipment, and leaving it off gives the Refresh-button-only shipment lists (`P008`, `P011`, `tdrs/T005`). It also caches lists between pages and refetches on demand. Its automatic refetching on window focus and on reconnect is switched off (see Consequences), because it would update lists and 7-day stats without a Refresh click.
- **Vitest + Testing Library + ESLint + Prettier *(vs Jest / Playwright)*:** Vitest reuses the Vite setup, so there is no second build config. Testing Library tests what the admin sees and clicks. Playwright is left out because it downloads its own browsers, which this team's laptops avoid; acceptance criteria are proven by clicking through the real dashboard.
- **jsdom `29.1.1`, not 31 *(vs moving both laptops to Node 24.15+)*:** jsdom 30 and 31 (and their `w3c-xmlserializer`) need Node `^24.15.0`, so on our pinned Node `24.11.1` npm warns about the engine on every install. jsdom 29.1.1 supports Node `>=24.0.0`, works with Vitest 5 (which accepts any jsdom), and keeps both laptops on the Node they already have. Checked on 13 Dec 2026: all frontend pins resolve on Node `24.11.1` with no engine or peer warnings.
- **The extra pins (react-dom, the `@types` packages, @eslint/js, globals):** `/implement-task` refuses any package a TDR doesn't list, and the scaffolding (`tasks/T001`) needs these for `tsc --noEmit`, `vite.config.ts` and the ESLint 10 flat config. Versions follow the same rule: newest stable release at least two weeks old, with react-dom matching React exactly and @types/node matching Node 24.

## Consequences

- **Repo isolation:** Keeping backend code, `pyproject.toml`, `uv.lock` and `alembic/` under `backend/` (entry point `app.main:app`) avoids root-folder conflicts with lumidren's frontend and makes the code walkthrough entry point obvious.
- **Pinning:** All backend packages are locked to exact versions in `backend/pyproject.toml` and `backend/uv.lock`; all frontend packages are exact in `frontend/package.json` (no `^` or `~`) and locked in `frontend/package-lock.json`.
- **No hidden refetching:** the one `QueryClient` sets `refetchOnWindowFocus: false` and `refetchOnReconnect: false` for every query. Shipment lists and 7-day stats then change only when Refresh is clicked (`P008`, `P010`, `P011`), even after switching to another window and back. Only the live query of an open In Progress shipment sets `refetchInterval: 30_000`.
- **Node.js on both laptops:** exactly `24.11.1`; lumidren's laptop runs it, and Omar's laptop (currently `24.21.0`) switches to it with nvm, so lockfiles and builds match.
- **Frontend dev server:** Vite serves the UI on `http://localhost:5173` and proxies `/api/v1` to Uvicorn, so the browser only ever talks to one origin and the session cookie stays on it. Because of the proxy, the API needs no CORS in development. `FRONTEND_ORIGIN` is still set, because the Origin check on every change request uses it (`tdrs/T004`).
- **The four layers:** (1) **Presentation** — frontend pages and components (`frontend/src/pages`, `frontend/src/components`); (2) **Actions** — frontend API client (`frontend/src/api`) and backend FastAPI routes (`backend/app/actions`): parse input, enforce auth (`P002`), call a Service, return the response; (3) **Services** — business rules and transaction boundaries (`backend/app/services`); (4) **Repositories** — the only code that imports SQLAlchemy models or runs queries against PostgreSQL (`backend/app/repositories`, `tdrs/T002`). Each layer calls only the one below it.
- **Setup:** both laptops get Python `3.13.15` via `uv 0.12.19` (`tdrs/T008`).
- **Frontend in code (added 15 Dec 2026 by lumidren, an example of the decision, no decision changed):**

  ```jsonc
  // frontend/package.json: exact versions, no ^ or ~ (the T001 part; T006 and T007 add theirs)
  "dependencies": {
    "react": "19.3.1", "react-dom": "19.3.1",
    "react-router": "8.5.3", "@tanstack/react-query": "5.108.4"
  },
  "devDependencies": {
    "typescript": "6.0.3", "@types/react": "19.3.3", "@types/react-dom": "19.3.0", "@types/node": "24.19.4",
    "vite": "8.4.0", "@vitejs/plugin-react": "6.3.0",
    "vitest": "5.1.2", "@testing-library/react": "16.3.3", "@testing-library/jest-dom": "8.0.0", "jsdom": "29.1.1",
    "eslint": "10.15.0", "@eslint/js": "10.0.1", "globals": "17.14.0",
    "typescript-eslint": "8.74.0", "eslint-plugin-react-hooks": "7.1.1", "prettier": "3.10.1"
  }
  ```

  ```ts
  // frontend/vite.config.ts: one origin for the browser, so no CORS in development
  export default defineConfig({
    plugins: [react(), tailwindcss()],
    server: { port: 5173, proxy: { "/api/v1": "http://localhost:8000" } },
  });

  // frontend/src/main.tsx: no hidden refetching (P008, P010, P011)
  const queryClient = new QueryClient({
    defaultOptions: { queries: { refetchOnWindowFocus: false, refetchOnReconnect: false } },
  });

  // Only the live view of an open In Progress shipment refreshes on its own, every 30 s (tdrs/T005)
  useQuery({ queryKey: ["shipment", id, "live"], queryFn: getLive, refetchInterval: 30_000 });
  ```
