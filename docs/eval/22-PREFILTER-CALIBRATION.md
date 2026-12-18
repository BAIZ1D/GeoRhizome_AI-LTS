# 22 Pre-filter calibration (D8 / D11)

Numeric table only (no document text). Source: local gitignored `pages_7.pdf` (7-page sample), measured with a PyMuPDF-only script
(`page.get_image_info()` bbox vs native text blocks). Units: pt; area_ratio = image area / page area; overlap = fraction covered by native text.

Thresholds (`vision.prefilter` in `config/app_config.json`):
min_short_side_pt 6.0, max_aspect_ratio 40.0, min_area_ratio 0.0005, max_native_overlap 0.5, heading_min_aspect 8.0, heading_max_short_side_pt 16.0.

Observations:
- 11.6x10 pt glyph markers (aspect 1.2, area 0.00023) fall under min_area_ratio -> dropped.
- Heading strips (~10.3 pt tall, aspect 13.4-26.0) sit between heading_min_aspect (8) and max_aspect_ratio (40) -> kept, emitted as headings (D11).
- Full-page scan images (area 0.91) stay candidates; scanned pages never reach the VLM path (D18).
- No image on this sample has native-text overlap above 0.02.

| page | idx | w_pt | h_pt | aspect | area_ratio | overlap | kept | heading |
|---|---|---|---|---|---|---|---|---|
| 2 | 0 | 11.6 | 10.0 | 1.2 | 0.00023 | 0.00 | no | no |
| 2 | 1 | 164.7 | 10.4 | 15.9 | 0.00341 | 0.00 | yes | yes |
| 2 | 2 | 11.6 | 10.0 | 1.2 | 0.00023 | 0.00 | no | no |
| 2 | 3 | 223.9 | 10.4 | 21.6 | 0.00464 | 0.00 | yes | yes |
| 2 | 4 | 11.6 | 10.0 | 1.2 | 0.00023 | 0.00 | no | no |
| 2 | 5 | 266.8 | 10.3 | 26.0 | 0.00546 | 0.02 | yes | yes |
| 2 | 6 | 11.6 | 10.0 | 1.2 | 0.00023 | 0.00 | no | no |
| 2 | 7 | 136.1 | 10.1 | 13.4 | 0.00275 | 0.02 | yes | yes |
| 2 | 8 | 11.6 | 10.0 | 1.2 | 0.00023 | 0.00 | no | no |
| 2 | 9 | 30.9 | 9.9 | 3.1 | 0.00061 | 0.00 | yes | no |
| 3 | 0 | 11.6 | 10.0 | 1.2 | 0.00023 | 0.00 | no | no |
| 3 | 1 | 143.7 | 10.3 | 14.0 | 0.00294 | 0.00 | yes | yes |
| 3 | 2 | 11.6 | 10.0 | 1.2 | 0.00023 | 0.00 | no | no |
| 3 | 3 | 170.7 | 10.3 | 16.6 | 0.00349 | 0.00 | yes | yes |
| 3 | 4 | 7.6 | 10.0 | 1.3 | 0.00015 | 0.00 | no | no |
| 3 | 5 | 8.1 | 10.0 | 1.2 | 0.00016 | 0.00 | no | no |
| 5 | 0 | 569.1 | 805.1 | 1.4 | 0.91426 | 0.00 | yes | no |
| 6 | 0 | 569.1 | 805.1 | 1.4 | 0.91426 | 0.00 | yes | no |
| 7 | 0 | 569.1 | 805.1 | 1.4 | 0.91426 | 0.00 | yes | no |
