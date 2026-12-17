# Bloxiscan web

The frontend for Bloxiscan: upload a phone video of an object, follow the scan while it runs,
then download a textured GLB (at most 20,000 triangles, sized in metres) or send it to Roblox.

Next.js (App Router) with TypeScript, built as a static export, so the site can be hosted from
S3 and CloudFront with no server.

## Run it

```bash
npm install
npm run dev      # http://localhost:3000
npm run lint
npm run build    # static site in out/
```

With no backend configured, the app runs against a **mock**. It replays the real plush toy
scan in the browser, about 15 seconds from upload to result, so every screen can be tried.
Export to Roblox is disabled in mock mode.

To open one screen directly (mock mode only):

| URL | Screen |
|---|---|
| `/?preview=uploading` | Upload in progress |
| `/?preview=processing` | Pipeline running |
| `/?preview=done` | Result: model, download, metrics |
| `/?preview=failed` | Scan stopped with an error |

## Connect the backend

Set the API's base URL at build time; it is baked into the static files:

```bash
cp .env.example .env.local
# NEXT_PUBLIC_API_URL=https://api.example.com
npm run build
```

Leave it empty to keep the mock. The header shows which mode a build is in.

## API contract

The client is [src/lib/api/http.ts](src/lib/api/http.ts); every type is in
[src/lib/api/types.ts](src/lib/api/types.ts). All bodies are JSON, and paths are relative to
`NEXT_PUBLIC_API_URL`.

| Call | Body | Returns |
|---|---|---|
| `POST /scans` | `{ name, fileName, contentType, bytes, options }` | `{ jobId, uploadUrl, uploadHeaders? }` |
| `PUT <uploadUrl>` | the video file | 2xx |
| `POST /scans/:id/start` | none | 202, queues the pipeline |
| `GET /scans` | none | `ScanList`: finished and failed scans with their zip, and today's count |
| `GET /scans/:id` | none | `ScanJob` |
| `POST /scans/:id/cancel` | none | 204 |
| `GET /roblox/config` | none | `{ clientId }`, null until the Roblox app is set up |
| `POST /scans/:id/roblox` | `{ code, codeVerifier }`, then `{ uploadId }` | `{ status: "done", assetId, url, moderation }`, or 202 `{ status: "processing", uploadId }` |

- `uploadUrl` is an S3 presigned PUT. Any `uploadHeaders` are sent with it, along with
  `Content-Type`.
- `options` is a `ScanOptions`: `name`, `triangleBudget` (`make_mesh.py --target`),
  `textureSize` (512 or 1024, `--texture-size`) and `scale`, which takes one of three forms:
  - `{ mode: "height", heightM }`: `make_mesh.py --real-height`.
  - `{ mode: "marker", markerSideM }`: `aruco_scale.py --length`.
  - `{ mode: "default", heightM }`: the user didn't know the size, so `heightM` is the
    frontend's default (0.15 m, `DEFAULT_HEIGHT_CM` in
    [src/lib/config.ts](src/lib/config.ts)). Scale the model to that height.
  - `measured` is optional: `{ widthM, depthM }` from a ruler. It doesn't change the model; the
    results table shows how far off the model is.
- The page polls `GET /scans/:id` every 2 seconds until `status` is `done`, `failed` or
  `cancelled`.
  - `stages` lists the eight stage ids in order (`frames`, `cameras`, `masks`, `isolate`, `mesh`,
    `simplify`, `texture`, `export`). Each has a `state`, plus an optional `progress` (0 to 1),
    `seconds` and a one-line `detail`.
  - When the scan is done, `result` holds `glbUrl`, `glbBytes` and `metrics`. Their shape is
    `ScanMetrics`, filled from the pipeline's `stats.json`.
  - When it is done or has failed, `scan` is its row in the results table and `steps` its before
    and after pictures. A failed scan gets them a few seconds after its error.
  - When it fails, `error` holds `{ stage?, message }`. The message is shown to the user as written.
- On any error response, send `{ "message": "..." }`. That text is what the user sees.

### Hosting requirements

- **CORS on the API.** The site and the API are on different origins, so the API must allow the
  site's origin for these calls.
- **CORS on the S3 bucket.** Allow `PUT` (the upload) and `GET` (the 3D viewer fetches
  `glbUrl`) from the site's origin.
- **The download needs `Content-Disposition`.** Browsers ignore the `download` attribute on
  links to another origin. Presign `glbUrl` with
  `response-content-disposition=attachment; filename="<name>.glb"`, or the file opens in the
  tab instead of saving.

## Where things are

| Path | What |
|---|---|
| `src/app/page.tsx` | The dashboard page |
| `src/app/results/` | The table of every scan and the object folders, from `GET /scans` |
| `src/app/results/object/` | One scan's folder (`?id=`): model, numbers, step pictures, zip |
| `src/lib/metrics.ts` | A scan's numbers with their labels |
| `src/lib/record.ts` | The CSV's columns. The first ones match the Scans tab of `results/bloxiscan_results.xlsx` |
| `src/app/how-it-works/` | Placeholder for the write-up on the pipeline |
| `src/components/dashboard/` | Recording guide, example scan, form, progress, result, Roblox export |
| `src/lib/api/` | API types, the HTTP client and the mock |
| `src/lib/roblox.ts` | Signing in with Roblox (OAuth with PKCE, in a pop-up) |
| `src/app/roblox/callback/` | Where Roblox sends the pop-up back to |
| `src/lib/example.ts` | The plush toy example: video, GLB and its real metrics |
| `src/lib/stages.ts` | The eight pipeline stages and their labels |
| `src/lib/config.ts` | Triangle limit, default height, marker size, video length warnings |
| `public/example/` | `plush_toy.mp4` (re-encoded to 540×960 SDR), its poster, `plush_toy.glb` |
| `public/downloads/` | The 10 cm ArUco marker to print |
