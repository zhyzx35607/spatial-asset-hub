# SpatialAssetHub v2 acceptance

Run the following from the repository root with Python 3.12 (in a virtual environment), Node 22 and Docker Compose. Set `GOAL_CARDS_DIR` to the task-card directory:

```sh
(cd backend && pip install -r requirements.txt && pytest -v &&
  ruff check --select E9,F63,F7,F82 app tests benchmarks &&
  python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json)
(cd frontend && npm ci && npm run test && npm run build)
(export GITHUB_ACTIONS=true; cd frontend && npm ci && npm run build)
docker compose config -q
python3 "$GOAL_CARDS_DIR/scripts/desensitize_check.py" "$PWD"
```

Local results: **132 backend tests**, **35 frontend tests**, Ruff, both typecheck and Vite builds, Docker Compose validation, and the desensitization scan all passed. The scan returned exit code 0 with zero findings. The [benchmark report](dxf-benchmark.md) and [CI benchmark JSON](dxf-benchmark-ci.json) record 30/30 fixtures, 210/210 labels, and a worst area error of 0.00000007 m².

| Task-card criterion | Evidence |
| --- | --- |
| CAD entities, units, transformed blocks, labels, layers and architectural metadata | `test_dxf_parser.py`; `test_circle_dxf_feature_and_dxf_units` and `test_nested_insert_geometry_labels_and_feature_metadata` in `test_v2_features.py` |
| Concave IoU, additions, removals, area deltas, splits, merges, renames and SVG | `test_concave_intersection_exact`, `test_dxf_diff_*`, `test_polygon_diff_classifications`, `test_dxf_partition_changes` |
| Deterministic global optimum, quota limits, minimum moves, floor clustering, protected rooms, and before/after quotas | `test_optimizer_matches_exhaustive_search_under_combined_constraints`, `test_optimizer_limits_and_protected_spaces`, `test_optimizer_reassigns_to_fit_department_quotas` |
| Natural-language planning and draft-only workflow with permissions and version checks | `test_copilot_constraint_variants`, `test_complete_versioned_draft_flow_and_room_lock`, `test_allocation_batch_permissions_and_optimistic_lock`, and the rejection and RBAC cases in `test_workflows_and_api.py` |
| Depreciation methods and annual/monthly CSV, JSON and printable HTML | `test_depreciation_known_amounts`, `test_depreciation_http_formats_agree`, `test_report_escapes_spreadsheet_formula` |
| Utilization history, bulk import/export, SLA and OpenAPI examples | `test_spatial_history_tracks_room_ledger_changes`, `test_bulk_room_round_trip_and_utilization`, `test_maintenance_sla_reports_open_breach_and_completed_on_time`, `test_openapi_examples_are_accepted_by_the_documented_endpoints` |
| Twin, offline planning and approval | Browser smoke below and `frontend/tests/{planning,spatial}.spec.ts` |
| Deployment and project documentation | Compose runtime check below and bilingual [README](../README.md); live Pages check pending administrator setup |

The Docker image built with the available pip mirror and started as a single Compose service with a fresh volume. On that service, `/api/health` returned `status: ok`, `/api/rooms` returned seeded rooms, and `/openapi.json` exposed planning and utilization. Both `/` and the JavaScript bundle referenced by the frontend returned HTTP 200.

The Chromium smoke passed on the local Pages build with zero browser errors and zero backend API requests. To reproduce it after the Pages build above, run from the repository root:

```sh
scratch=$(mktemp -d)
mkdir "$scratch/site"
ln -s "$PWD/frontend/dist" "$scratch/site/spatial-asset-hub"
cp scripts/smoke-pages.mjs "$scratch/"
(cd "$scratch" && npm install --no-save playwright && npx playwright install chromium)
python3 -m http.server 4187 --bind 127.0.0.1 --directory "$scratch/site" &
server=$!
(cd "$scratch" && node smoke-pages.mjs)
smoke_status=$?
kill "$server"
test "$smoke_status" -eq 0
```

The script checks room click, pan, zoom, axonometric projection, box selection, DXF upload and diff, offline planning, and opening the depreciation and maintenance SLA dashboard. It counts the generated draft orders and follows one of those drafts through submission, approval and execution. The deployment job runs the same script against the URL returned by GitHub Pages.

[Run 46358143728](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/46358143728) for `8182387` passed the backend and frontend jobs. The Configure Pages annotation reports that the Pages API returned “Not Found,” and the smoke test against the public URL stopped at HTTP 404. The deployment job already grants `pages: write` and `id-token: write`; its workflow token cannot enable Pages. A repository administrator must select **Settings → Pages → Build and deployment → Source → GitHub Actions**, then rerun CI. The Git SSH credentials permit a push but do not authenticate GitHub CLI API requests. After deployment, run these commands with an authenticated GitHub CLI and verify that the run for the remote SHA is marked `completed/success`:

```sh
gh run list -R zhyzx35607/spatial-asset-hub --limit 3
git ls-remote origin refs/heads/main
(cd "$scratch" && node smoke-pages.mjs https://zhyzx35607.github.io/spatial-asset-hub/)
```
