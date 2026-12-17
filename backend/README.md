# Bloxiscan backend (AWS)

The site uploads a phone video straight to S3, a small API queues the scan, and a GPU
machine runs the pipeline and writes the GLB back to S3. The GPU machine exists only while
a scan runs, so an idle backend costs nothing but a few cents of storage.

```text
browser ──POST /scans──▶ API Gateway (HTTP API) ─▶ Lambda backend/api/app.py ─▶ DynamoDB bloxiscan-scans
   │  ◀── presigned PUT URL                                    │ submits the job right away, so the
   ├──PUT video──▶ S3 bloxiscan-data-<acct>/uploads/<id>/       │ machine boots during the upload
   └──POST /scans/<id>/start (the job waits for this)           ▼
                    AWS Batch queue bloxiscan-scans ─▶ g6.2xlarge (or g5.2xlarge), 0 when idle
                    image public.ecr.aws/n1b1q8v9/bloxiscan-worker (backend/Dockerfile)
                    backend/worker/run_scan.py: frames → COLMAP (CUDA) → masks → make_mesh.py
                                                                │
   GET /scans/<id> every 2 s ◀── stages in DynamoDB ◀───────────┤
   glbUrl (presigned GET) ◀────── S3 results/<id>/<name>.glb ◀──┤
   Results page (GET /scans) ◀─── steps/*.jpg, <name>_dataResults.zip ◀┘
```

| Piece | Where |
|---|---|
| API (the contract in `web/README.md`) | `backend/api/app.py` |
| GPU job | `backend/worker/run_scan.py`, image from `backend/Dockerfile` |
| Masks on Linux | `scripts/make_masks.py`: BiRefNet (general, lite) via ONNX Runtime, in place of `make_masks.swift`. IS-Net, which did this before, lost the conditioner bottle's pump head in 11 of 100 frames, and carving then removed it from the model ([results/masking_networks.md](../results/masking_networks.md)). IS-Net is still in the image as the fallback if BiRefNet can't run. |
| Step pictures, scores and the zip | `bloxiscan/steps.py` and `bloxiscan/score.py`, called at the end of every scan, also one that fails. They add a few seconds. |
| AWS resources | `infra/backend.yaml` (stack `bloxiscan-backend`) |
| IAM user, deploy role, permissions | `infra/bootstrap.yaml` (stack `bloxiscan-bootstrap`, deployed once as an admin) |
| CI/CD | `.github/workflows/deploy.yml` |

Live (us-west-2):

- Site on Vercel: https://bloxiscan.vercel.app (project `ralph-ramos-projects/bloxiscan`, root directory `web`,
  `NEXT_PUBLIC_API_URL` set for production). Vercel builds it from GitHub on every push to `main`.
- API: https://6uixrsw2z7.execute-api.us-west-2.amazonaws.com

Only the sites in the stack parameter `SiteOrigins` may call the API and upload to S3. To serve the site from another domain, add it there and run `infra/deploy.sh`.

## Deploying

Pushing to `main` deploys. The workflow tests the pipeline, builds and pushes the worker image when
pipeline code changed, then updates the stack. Vercel deploys the site from the same push. GitHub signs in to AWS as the role `bloxiscan-github-deploy` through OIDC (repo
secret `AWS_DEPLOY_ROLE_ARN`), so no AWS keys are stored in GitHub. To rerun it by hand: Actions →
Deploy → Run workflow.

From the Mac, as the IAM user `bloxiscan-backend` (CLI profile `bloxiscan`):

```bash
AWS_PROFILE=bloxiscan infra/deploy.sh            # stack only, same worker image
AWS_PROFILE=bloxiscan infra/deploy.sh public.ecr.aws/n1b1q8v9/bloxiscan-worker:<git sha>
```

That user and the GitHub role share one policy, `bloxiscan-deploy`. It reaches only
`bloxiscan-*` resources, and every role it creates must carry the boundary
`bloxiscan-role-boundary`, so neither can make itself an admin.

## Speed

A 67-second, 196-frame scan of a Hydro Flask on AWS (processing only, once the machine is up):

| Setup | Time |
|---|---|
| Before: g4dn.xlarge, COLMAP `automatic_reconstructor --quality high` | 24 min |
| `full` quality: g6.2xlarge, every frame, 4,096 features | 95 s |
| `fast` quality: g6.2xlarge, about 130 frames, 2,048 features | 54 s |

`infra/deploy.sh` picks the machine by the account's GPU quota: `fast` on 8 vCPUs, and `full` on a
g6.4xlarge once the quota allows 16. Force either with `SCAN_QUALITY=full` or `SCAN_QUALITY=fast`.
`fast` costs a little shape accuracy: about 1 mm on a 27 cm bottle.

The first scan also waits for the machine to start, 3 to 5 minutes, part of it during the upload.
The machine then stays on for 20 minutes (`KeepWarmMinutes`), so the next scans skip that wait.

## What it costs

| Service | Cost |
|---|---|
| GPU (Batch, on-demand g6.2xlarge ≈ $0.98/h) | ≈ $0.40–0.45 for a scan on its own (3–5 min to start the machine, ≈ 1 min to scan, 20 min kept on for the next one), about $0.02 for each further scan in that time. $0 once it stops. |
| Lambda, API Gateway, DynamoDB (on-demand) | Free tier at this volume |
| S3 | Cents: videos are deleted after the scan (and after 2 days at most), results after 180 days. A scan's pictures, frames, model and zip take about 35 MB together, about a cent a year. |
| Site (Vercel Hobby) | $0 |
| Worker image | $0: ECR Public stores up to 50 GB free, and pulls into AWS are free |
| Logs | 14-day retention, well inside the free 5 GB |

There is no NAT gateway, no load balancer, no always-on instance and no Secrets Manager secret,
which are the usual sources of a monthly bill. Guards against a public URL running up the GPU:

- **`MaxScansPerDay`** (50) refuses further scans for the rest of the UTC day, which starts at 2 PM in
  Hawaii. Every upload that starts counts, also one that fails or is cancelled. Change it with
  `MAX_SCANS_PER_DAY=80 infra/deploy.sh`, or clear today's count:
  `aws dynamodb delete-item --table-name bloxiscan-scans --key "{\"jobId\":{\"S\":\"quota-$(date -u +%F)\"}}"`
- **The Batch compute environment** (`MaxvCpus: 8`) runs one GPU machine at a time.
- **A machine started for an upload that never finishes** stops itself after 10 minutes.
- **Each job** stops after an hour.
- **API Gateway throttling** is set to 10 requests/s.
- **The account's $65 monthly budget alarm** catches anything else.

## What is public

`GET /scans` lists every finished or failed scan with its numbers, pictures and zip, and the Results page
shows it to anyone. To take a scan down, delete its record and its files (the ID is in its page's address):

```bash
ID=<scan id>
aws dynamodb delete-item --table-name bloxiscan-scans --key "{\"jobId\":{\"S\":\"$ID\"}}"
aws s3 rm "s3://bloxiscan-data-$(aws sts get-caller-identity --query Account --output text)/results/$ID/" --recursive
```

## Running things

```bash
export AWS_PROFILE=bloxiscan AWS_REGION=us-west-2
aws dynamodb get-item --table-name bloxiscan-scans --key '{"jobId":{"S":"<id>"}}'   # a job's record
aws batch list-jobs --job-queue bloxiscan-scans --job-status RUNNING
aws logs tail /bloxiscan/worker --follow                                           # the GPU job's output
aws logs tail /aws/lambda/bloxiscan-api --follow
```

Run the worker on the Mac with no AWS (COLMAP on the CPU), exactly as the GPU box does:

```bash
COLMAP_GPU=0 MASK_MODEL=~/models/isnet-general-use.onnx python backend/worker/run_scan.py \
  --local data/plush_toy.mov --workdir /tmp/scan \
  --options '{"name":"plush_toy","scale":{"mode":"height","heightM":0.12},"triangleBudget":20000,"textureSize":1024}'
```

That IS-Net file is at https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx.
The cloud uses [BiRefNet-general-lite](https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx)
(save it as `birefnet-general-lite.onnx`), which takes about 30 s a frame without a GPU.

## Upload to Roblox Studio

**Upload to Roblox Studio** puts a finished model in the visitor's own Roblox inventory. They sign in
on Roblox's page (OAuth 2.0 with PKCE) in a pop-up. The site gets a one-time code, and the API trades
it for a 15-minute access token, uploads the GLB as a Model and drops the token. It asks for
`openid`, `asset:read` and `asset:write`, and never sees a password.

It needs a Roblox OAuth app, which only an ID-verified Roblox account can create:

1. [Creator Dashboard → OAuth 2.0 Apps](https://create.roblox.com/dashboard/credentials?activeTab=OAuthTab) → **Create App**.
2. Category **Creation & Productivity Tools**, scopes `openid`, `asset:read`, `asset:write`.
3. Redirect URLs: `https://bloxiscan.vercel.app/roblox/callback/` and
   `http://localhost:3000/roblox/callback/`, with the final slash. Add one for every other domain the
   site runs on.
4. Store the app's ID and secret in SSM Parameter Store (free). Paste this whole block; it asks for
   both, and the secret stays off the screen and out of the shell history:

```bash
(
  printf 'Client ID: '; read -r RBX_ID
  printf 'Secret (stays hidden): '; read -rs RBX_SECRET; echo
  aws ssm put-parameter --region us-west-2 --overwrite --type String \
    --name /bloxiscan/roblox/client-id --value "$RBX_ID"
  aws ssm put-parameter --region us-west-2 --overwrite --type SecureString \
    --name /bloxiscan/roblox/client-secret --value "$RBX_SECRET"
)
```

No redeploy is needed. Until both exist, the button is off and importing the file by hand still works.

A new app is in private mode: at most 10 different people can use it. To open it to everyone, submit it
for review on the same page. Roblox asks for a short demo video, a reason for each scope, and the URLs of
a privacy policy and terms of service.

## Tearing it down

```bash
aws s3 rm s3://bloxiscan-data-<acct> --recursive && aws s3 rm s3://bloxiscan-web-<acct> --recursive
aws cloudformation delete-stack --stack-name bloxiscan-backend
aws ecr-public delete-repository --repository-name bloxiscan-worker --region us-east-1 --force
# then, as an admin: empty bloxiscan-artifacts-<acct>, delete the bloxiscan-backend user's
# access key, and delete the stack bloxiscan-bootstrap
```
