# Wave 9B UI Workspace

React + TypeScript shell for the FastAPI result-store UI migration.

## Commands

- `npm install`
- `npm run dev`
- `npm run build`
- `npm run test:run`

Default local dev URL: `http://127.0.0.1:5173`.

## Local Run (UAT / Dev)

1. Generate fresh platform outputs:
   - `make run`
   - `make run-platform`
2. Start API:
   - `make run-platform-api`
   - or one-command fresh bootstrap: `make run-platform-api-fresh`
   - the reviewed recovery-targeting evidence loads automatically.
     Maintainers may override it with
     `RECOVERY_TARGETING_EVIDENCE_PATH=/path/to/evidence.json`.
3. Start UI:
   - `make run-ui-dev`

The Vite dev server proxies `/api/*` requests to
`http://127.0.0.1:8060` by default.

Optional env override:
- `VITE_API_BASE_URL` (client base URL, default `/api/v1`)
