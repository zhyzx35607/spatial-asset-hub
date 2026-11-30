# Synthetic DXF benchmark / 合成 DXF 压测

Run from the backend directory: `python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark.json`.

Each fixture contains rotated room boundaries, concave rooms, L/U corridors, a nested booth and ignored layers. The test compares each room against its analytic area and independently expected label.

30/30 passed; 210/210 labels matched. Worst per-room error: 7e-08 m² (limit: 0.0001 m²).

| Fixture | Label match | Max error (m²) |
| --- | --- | --- |
| 01 | 7/7 | 4e-08 |
| 02 | 7/7 | 6e-08 |
| 03 | 7/7 | 5e-08 |
| 04 | 7/7 | 1e-08 |
| 05 | 7/7 | 6e-08 |
| 06 | 7/7 | 5e-08 |
| 07 | 7/7 | 4e-08 |
| 08 | 7/7 | 3e-08 |
| 09 | 7/7 | 4e-08 |
| 10 | 7/7 | 3e-08 |
| 11 | 7/7 | 1e-08 |
| 12 | 7/7 | 3e-08 |
| 13 | 7/7 | 3e-08 |
| 14 | 7/7 | 2e-08 |
| 15 | 7/7 | 3e-08 |
| 16 | 7/7 | 2e-08 |
| 17 | 7/7 | 6e-08 |
| 18 | 7/7 | 2e-08 |
| 19 | 7/7 | 1e-08 |
| 20 | 7/7 | 2e-08 |
| 21 | 7/7 | 3e-08 |
| 22 | 7/7 | 4e-08 |
| 23 | 7/7 | 5e-08 |
| 24 | 7/7 | 1e-08 |
| 25 | 7/7 | 4e-08 |
| 26 | 7/7 | 4e-08 |
| 27 | 7/7 | 3e-08 |
| 28 | 7/7 | 6e-08 |
| 29 | 7/7 | 2e-08 |
| 30 | 7/7 | 7e-08 |
