# Asset QR label example

The selection file uses three seeded equipment records from rooms A105 and A102. Each QR code opens the existing mobile-friendly `/assets/{asset_id}` detail page. No label records are stored, and scanning uses the application's existing asset detail route.

Install the app and PDF decoder dependencies, then run the smoke. With no options, it starts the real API on a temporary local port and database, exports and decodes A4, Letter, and small-label PDFs, checks their page dimensions and QR order, then opens each decoded app URL and verifies the matching catalog record:

```bash
python -m pip install -r backend/requirements.txt -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py
```

The checked-in selection is in [`example-selection.json`](example-selection.json). Override the ordered equipment IDs to test another selection, use `--api-url` for an already running application, and set `--application-base-url` when its QR-reachable URL differs from the API address:

```bash
python scripts/smoke-asset-labels.py \
  --api-url http://127.0.0.1:8000 \
  --asset-ids EQ-A105-001,EQ-A105-002,EQ-A102-001 \
  --application-base-url https://assets.example.com \
  --output .tmp/asset-labels-a4.pdf
```

Open the exported PDF on a phone or QR decoder and scan a label. The configured application URL must be reachable from the scanning device. To align a sheet with partially used label stock, set the printer's start position in the print dialog. The example begins at position 4.
