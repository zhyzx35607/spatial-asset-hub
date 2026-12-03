# Room audit example

The seeded example room is **A105 — Edge Computing Integration Room**. Its expected checklist contains `EQ-A105-001` (edge AI workstation) and `EQ-A105-002` (thermal inspection camera). The catalog also includes `EQ-A102-001` in A102, which is used to demonstrate recording an asset found unexpectedly in A105. Audit observations and outcomes are kept in the audit record; they do not change catalog assignments.

To run this example against an isolated database, start the API and Vite frontend in separate terminals:

```bash
mkdir -p .tmp
cd backend
SPATIAL_HUB_DB_PATH=../.tmp/room-audit-example.db uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

The API smoke verifies saved progress, resuming an unfinished A105 audit, all three outcomes, final counts, CSV contents, and unchanged catalog assignments:

```bash
python -m spatial_asset_hub.room_audit.smoke --base-url http://127.0.0.1:8000
```

The browser smoke runs the same workflow in a 390 × 844 viewport and downloads the discrepancy worksheet:

```bash
cd frontend
npm install --no-save --package-lock=false playwright@1.61.1
PLAYWRIGHT_BROWSERS_PATH="$PWD/.pw-browsers" npx playwright install chromium
cd ..
PLAYWRIGHT_BROWSERS_PATH="$PWD/frontend/.pw-browsers" \
node examples/room_audit/smoke.mjs http://127.0.0.1:5173
```

To discard this example's data, stop the API and remove `.tmp/room-audit-example.db`.
