# Asset QR label example

The selection file uses three existing seeded room records in the deliberate order A105, A102, A201. Each QR code points to that room's existing detail drawer through the app's `asset_id` deep link. No label records are created.

Start the API with a disposable database:

```bash
mkdir -p .tmp
cd backend
SPATIAL_HUB_DB_PATH=../.tmp/asset-labels-example.db uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Start the frontend in another terminal:

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Install the PDF decoder packages and run the end-to-end smoke. It exports and decodes A4, Letter, and small-label PDFs, checks their page dimensions and QR order, and opens each app URL and real room API record:

```bash
python -m pip install -r backend/requirements.txt -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py --output .tmp/asset-labels-a4.pdf
```

The checked-in selection is in [`example-selection.json`](example-selection.json). Override the ordered room codes and application URL to test another live selection:

```bash
python scripts/smoke-asset-labels.py \
  --room-codes A105,A102,A201 \
  --application-base-url http://127.0.0.1:5173 \
  --output .tmp/asset-labels-a4.pdf
```

Open the exported PDF on a phone or QR decoder and scan a label. The configured application URL must be reachable from the scanning device. To align a sheet with partially used label stock, set the printer's start position in the print dialog. The example begins at position 4.

Stop both processes and remove `.tmp/asset-labels-example.db` and the exported PDF when finished.
