"""The scan API: one Lambda behind an API Gateway HTTP API.

Implements the contract the frontend calls (web/src/lib/api/http.ts, web/README.md):

    POST /scans               create a job, start the GPU machine, return a presigned S3 PUT
    POST /scans/{id}/start    check the upload and hand it to the waiting job -> 202
    GET  /scans               every finished or failed scan: numbers and zip, for the Results page
    GET  /scans/{id}          the job: status, eight stages, result or error, step pictures
    POST /scans/{id}/cancel   stop the Batch job                              -> 204
    POST /scans/{id}/roblox   upload the GLB to the signed-in visitor's Roblox account
    GET  /roblox/config       the Roblox app's public client ID, for the sign-in page

The Batch job is submitted when the upload begins, not when it ends: the GPU machine takes
a few minutes to start, and the upload covers part of that. The worker waits for /start.

The Batch worker (backend/worker/run_scan.py) writes progress to the same
DynamoDB item. Errors are {"message": ...}; the frontend shows that text.

Costs are guarded here: at most MAX_SCANS_PER_DAY GPU jobs a day, videos up to
MAX_UPLOAD_MB, and the Batch queue itself runs one GPU machine at a time.
"""
import base64
import datetime as dt
import json
import math
import os
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "us-west-2")
TABLE = os.environ["TABLE"]
BUCKET = os.environ["BUCKET"]
JOB_QUEUE = os.environ["JOB_QUEUE"]
JOB_DEFINITION = os.environ["JOB_DEFINITION"]
MAX_SCANS_PER_DAY = int(os.environ.get("MAX_SCANS_PER_DAY", "30"))
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "1024")) * 1024 * 1024
ROBLOX_PARAMS = os.environ.get("ROBLOX_PARAM_PREFIX", "/bloxiscan/roblox")
STAGE_IDS = ["frames", "cameras", "masks", "isolate", "mesh", "simplify", "texture", "export"]
TERMINAL = {"done", "failed", "cancelled"}
DAY = 86400
KEEP_DAYS = 180          # a scan's record; its files in S3 expire with it (DataBucket in infra/backend.yaml)

# Regional endpoint and SigV4, so presigned URLs work from the browser without redirects
s3 = boto3.client("s3", region_name=REGION, endpoint_url=f"https://s3.{REGION}.amazonaws.com",
                  config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
table = boto3.resource("dynamodb", region_name=REGION).Table(TABLE)
batch = boto3.client("batch", region_name=REGION)
ssm = boto3.client("ssm", region_name=REGION)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def reply(status, body=None):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": "" if body is None else json.dumps(body),
    }


# --------------------------------------------------------------- validation
def clean_name(s):
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(s or "")).strip("_")[:60]
    return s or "scan"


def number(v, lo, hi, what):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
        raise ApiError(400, f"{what} must be a number from {lo} to {hi}.")
    return float(v)


def validate_options(o):
    if not isinstance(o, dict):
        raise ApiError(400, "Missing scan options.")
    scale = o.get("scale") or {}
    mode = scale.get("mode")
    if mode in ("height", "default"):
        scale = {"mode": mode, "heightM": number(scale.get("heightM"), 0.01, 5, "The height (m)")}
    elif mode == "marker":
        scale = {"mode": mode, "markerSideM": number(scale.get("markerSideM"), 0.01, 1, "The marker side (m)")}
    else:
        raise ApiError(400, "Choose how to size the model: its height, the printed marker, or the default.")
    budget = o.get("triangleBudget", 20000)
    if not isinstance(budget, int) or isinstance(budget, bool) or not 500 <= budget <= 20000:
        raise ApiError(400, "The triangle budget must be a whole number from 500 to 20,000.")
    tex = o.get("textureSize", 1024)
    if tex not in (512, 1024):
        raise ApiError(400, "The texture size must be 512 or 1024.")
    out = {"name": clean_name(o.get("name")), "scale": scale, "triangleBudget": budget, "textureSize": tex}
    if o.get("measured"):       # ruler sizes, only to check the finished model against
        out["measured"] = {k: number(o["measured"].get(k), 0.005, 5, what) for k, what in
                           (("widthM", "The width (m)"), ("depthM", "The depth (m)"))}
    return out


def get_job(job_id):
    if not re.fullmatch(r"[0-9a-f]{32}", job_id or ""):
        raise ApiError(404, "Scan not found.")
    item = table.get_item(Key={"jobId": job_id}).get("Item")
    if not item:
        raise ApiError(404, "Scan not found.")
    return item


# ------------------------------------------------------------------ routes
def create_scan(body):
    file_name = str(body.get("fileName") or "video.mov")
    content_type = str(body.get("contentType") or "video/quicktime")
    size = body.get("bytes")
    if not content_type.startswith("video/"):
        raise ApiError(400, "Upload a video file (MP4 or MOV).")
    if not isinstance(size, int) or size <= 0:
        raise ApiError(400, "Missing the video's size.")
    if size > MAX_UPLOAD_BYTES:
        raise ApiError(413, f"The video is over {MAX_UPLOAD_BYTES // 2**20} MB. Trim it to 60–90 seconds.")
    options = validate_options(body.get("options"))
    if body.get("name"):
        options["name"] = clean_name(body["name"])

    job_id = uuid.uuid4().hex
    ext = (os.path.splitext(file_name)[1].lower() or ".mov")[:6]
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext):
        ext = ".mov"
    key = f"uploads/{job_id}/video{ext}"
    now = int(time.time())
    take_daily_slot()
    table.put_item(Item={
        "jobId": job_id, "status": "created", "createdAt": now, "updatedAt": now,
        "expiresAt": now + KEEP_DAYS * DAY, "fileName": file_name[:200], "contentType": content_type,
        "bytes": size, "options": json.dumps(options), "inputKey": key,
    })
    url = s3.generate_presigned_url(
        "put_object", Params={"Bucket": BUCKET, "Key": key, "ContentType": content_type},
        ExpiresIn=3600)
    try:
        table.update_item(Key={"jobId": job_id}, UpdateExpression="SET batchJobId = :b",
                          ExpressionAttributeValues={":b": submit_worker(job_id)})
    except ClientError as e:       # only a head start: /start submits the job if this didn't
        print(f"early start failed: {e!r}")
    return reply(201, {"jobId": job_id, "uploadUrl": url, "uploadHeaders": {}})


def submit_worker(job_id):
    return batch.submit_job(
        jobName=f"scan-{job_id[:12]}", jobQueue=JOB_QUEUE, jobDefinition=JOB_DEFINITION,
        containerOverrides={"environment": [{"name": "JOB_ID", "value": job_id}]},
        tags={"app": "bloxiscan", "scan": job_id},
    )["jobId"]


def worker_alive(batch_job_id):
    jobs = batch.describe_jobs(jobs=[batch_job_id]).get("jobs") or []
    return bool(jobs) and jobs[0]["status"] not in ("SUCCEEDED", "FAILED")


def mark_queued(job_id, batch_job_id, early):
    """created -> queued. With early, only if that job is still the one waiting for the video."""
    values = {":q": "queued", ":b": batch_job_id, ":u": int(time.time()), ":c": "created",
              ":st": json.dumps([{"id": s, "state": "waiting"} for s in STAGE_IDS])}
    try:
        table.update_item(
            Key={"jobId": job_id},
            UpdateExpression="SET #s = :q, batchJobId = :b, stages = :st, updatedAt = :u, queuedAt = :u",
            ConditionExpression="#s = :c" + (" AND batchJobId = :b" if early else ""),
            ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues=values)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def quota_key():
    return {"jobId": f"quota-{dt.datetime.now(dt.timezone.utc):%Y-%m-%d}"}


def take_daily_slot():
    """Count GPU jobs per UTC day; refuse past MAX_SCANS_PER_DAY."""
    try:
        table.update_item(
            Key=quota_key(),
            UpdateExpression="ADD #n :one SET expiresAt = :exp",
            ConditionExpression="attribute_not_exists(#n) OR #n < :max",
            ExpressionAttributeNames={"#n": "count"},
            ExpressionAttributeValues={":one": 1, ":max": MAX_SCANS_PER_DAY, ":exp": int(time.time()) + 3 * DAY},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ApiError(429, f"The scanner has reached today's limit of {MAX_SCANS_PER_DAY} scans. "
                                "Try again tomorrow.") from None
        raise


def start_scan(job_id):
    item = get_job(job_id)
    if item["status"] != "created":
        return reply(202, {"jobId": job_id, "status": item["status"]})
    try:
        head = s3.head_object(Bucket=BUCKET, Key=item["inputKey"])
    except ClientError:
        raise ApiError(400, "The video didn't finish uploading. Upload it again.") from None
    if head["ContentLength"] > MAX_UPLOAD_BYTES:
        s3.delete_object(Bucket=BUCKET, Key=item["inputKey"])
        raise ApiError(413, f"The video is over {MAX_UPLOAD_BYTES // 2**20} MB.")
    # the job submitted with the upload is normally booting or waiting; if it gave up (a very slow
    # upload) or died, submit another
    early = item.get("batchJobId")
    if not (early and worker_alive(early) and mark_queued(job_id, early, early=True)):
        mark_queued(job_id, submit_worker(job_id), early=False)
    return reply(202, {"jobId": job_id, "status": "queued"})


BATCH_WAITING = {
    "SUBMITTED": "Queued",
    "PENDING": "Queued",
    "RUNNABLE": "Starting a GPU machine, about 2 to 4 minutes",
    "STARTING": "Loading the scanner onto the GPU machine",
}


def reconcile(item):
    """Fold in what Batch knows: queue position, or a job that died without reporting."""
    if item["status"] in TERMINAL or not item.get("batchJobId"):
        return item
    jobs = batch.describe_jobs(jobs=[item["batchJobId"]]).get("jobs") or []
    if not jobs:
        return item
    bj = jobs[0]
    state = bj["status"]
    stages = json.loads(item.get("stages") or "[]")
    if state in BATCH_WAITING and stages:
        stages[0]["detail"] = BATCH_WAITING[state]
        item["stages"] = json.dumps(stages)
    elif state in ("FAILED", "SUCCEEDED"):
        fresh = table.get_item(Key={"jobId": item["jobId"]}, ConsistentRead=True)["Item"]
        if fresh["status"] in TERMINAL:
            return fresh
        reason = bj.get("statusReason") or ""
        container = ((bj.get("attempts") or [{}])[-1].get("container") or {}).get("reason", "")
        if "CannotPull" in container:
            msg = ("The GPU machine couldn't load the scanner (its image isn't published yet). "
                   "Try again in a few minutes.")
        elif "failed to start" in reason.lower():
            msg = f"The GPU machine couldn't start the scanner ({container or reason}). Upload the video again."
        elif "timeout" in reason.lower() or "duration" in reason.lower():
            msg = "The scan took longer than an hour and was stopped. Try a shorter video."
        elif "Host EC2" in reason or "terminated" in reason.lower():
            msg = "The GPU machine went away mid-scan. Upload the video again."
        else:
            msg = f"The scan stopped unexpectedly ({reason or state}). Upload the video again."
        running = next((s for s in stages if s["state"] == "running"), None)
        if running:
            running["state"] = "failed"
        err = {"message": msg, **({"stage": running["id"]} if running else {})}
        table.update_item(
            Key={"jobId": item["jobId"]},
            UpdateExpression="SET #s = :f, #e = :e, stages = :st, updatedAt = :u",
            ExpressionAttributeNames={"#s": "status", "#e": "error"},
            ExpressionAttributeValues={":f": "failed", ":e": json.dumps(err), ":st": json.dumps(stages),
                                       ":u": int(time.time())},
        )
        item.update(status="failed", error=json.dumps(err), stages=json.dumps(stages))
    return item


def job_view(item):
    status = item["status"]
    view = {
        "id": item["jobId"],
        "status": "queued" if status == "created" else status,
        "stages": json.loads(item.get("stages") or "[]") or [{"id": s, "state": "waiting"} for s in STAGE_IDS],
    }
    if status == "done" and item.get("result"):
        r = with_footprint(item)
        url = signed(r["glbKey"], f"{r['name']}.glb", "model/gltf-binary")
        view["result"] = {"name": r["name"], "glbUrl": url, "glbBytes": r["glbBytes"], "metrics": r["metrics"]}
    if status == "failed" and item.get("error"):
        view["error"] = json.loads(item["error"])
    if status in ("done", "failed"):
        view["scan"], view["steps"] = summary(item), steps_of(item)
    return view


def get_scan(job_id):
    return reply(200, job_view(reconcile(get_job(job_id))))


# ----------------------------------------------------------------- results
def glb_points(glb):
    """The x, z coordinates (metres, seen from above) of a GLB's vertices."""
    length = struct.unpack_from("<I", glb, 12)[0]
    doc, start = json.loads(glb[20:20 + length]), 20 + length + 8
    points = []
    for mesh in doc["meshes"]:
        for part in mesh["primitives"]:
            acc = doc["accessors"][part["attributes"]["POSITION"]]
            view = doc["bufferViews"][acc["bufferView"]]
            at = start + view.get("byteOffset", 0) + acc.get("byteOffset", 0)
            step = view.get("byteStride", 12)
            points += [struct.unpack_from("<f4xf", glb, at + i * step) for i in range(acc["count"])]
    return points


def footprint(points):
    """(width, depth) of the tightest rectangle around the points, width <= depth.

    A model can face any way round, so its x and z sizes only match a ruler when the object is
    round. The tightest rectangle has a side along an edge of the convex hull.
    """
    pts = sorted(set(points))

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    hull = half(pts) + half(reversed(pts))
    best = None
    for (x0, z0), (x1, z1) in zip(hull, hull[1:] + hull[:1]):
        d = math.hypot(x1 - x0, z1 - z0)
        c, s = (x1 - x0) / d, (z1 - z0) / d
        a = [x * c + z * s for x, z in hull]
        b = [z * c - x * s for x, z in hull]
        sides = sorted((max(a) - min(a), max(b) - min(b)))
        if best is None or sides[0] * sides[1] < best[0] * best[1]:
            best = sides
    return [round(v, 4) for v in best]


def with_footprint(item):
    """The item's result, with metrics.footprintM worked out from the GLB the first time it's asked for."""
    r = json.loads(item["result"])
    if "footprintM" in r["metrics"]:
        return r
    try:
        glb = s3.get_object(Bucket=BUCKET, Key=r["glbKey"])["Body"].read()
        r["metrics"]["footprintM"] = footprint(glb_points(glb))
        table.update_item(Key={"jobId": item["jobId"]}, UpdateExpression="SET #r = :r",
                          ExpressionAttributeNames={"#r": "result"},
                          ExpressionAttributeValues={":r": json.dumps(r)})
    except Exception as e:  # noqa: BLE001 - a missing size must not hide the rest of the result
        print(f"no footprint for {item['jobId']}: {e!r}")
    return r


def signed(key, file_name=None, kind=None):
    """A link to a stored file that works for an hour. With file_name, it downloads under that name."""
    params = {"Bucket": BUCKET, "Key": key}
    if file_name:
        params["ResponseContentDisposition"] = f'attachment; filename="{file_name}"'
    if kind:
        params["ResponseContentType"] = kind
    return s3.generate_presigned_url("get_object", Params=params, ExpiresIn=3600)


def summary(item):
    """One row of the master table: the numbers, a small picture and the zip. All of it is public."""
    options = json.loads(item["options"])
    stages = json.loads(item.get("stages") or "[]")
    record = json.loads(item.get("record") or "null")
    base = f"results/{item['jobId']}/"
    row = {
        "id": item["jobId"], "name": options["name"], "status": item["status"],
        "createdAt": int(item["createdAt"]),
        "seconds": round(sum(s.get("seconds") or 0 for s in stages), 1),
    }
    if options.get("measured"):
        row["measured"] = options["measured"]
    if item["status"] == "done":
        row["metrics"] = with_footprint(item)["metrics"]
    elif item.get("error"):
        row["error"] = json.loads(item["error"])
    if record:
        row["zip"] = {"url": signed(base + record["zip"], record["zip"]), "bytes": record["zipBytes"]}
        if record.get("thumb"):
            row["thumbUrl"] = signed(f"{base}steps/{record['thumb']}")
    return row


def steps_of(item):
    """The step pictures of a finished or failed scan, in order."""
    record = json.loads(item.get("record") or "null") or {"steps": []}
    return [{"id": s["id"], "title": s["title"], "caption": s["caption"],
             "url": signed(f"results/{item['jobId']}/steps/{s['file']}")} for s in record["steps"]]


def list_scans():
    """Finished and failed scans, oldest first, and today's count."""
    rows = []
    for status in ("done", "failed"):
        rows += table.query(
            IndexName="by-status", KeyConditionExpression="#s = :s", ScanIndexForward=False, Limit=100,
            ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":s": status})["Items"]
    rows.sort(key=lambda i: i["createdAt"])
    now = dt.datetime.now(dt.timezone.utc)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(days=1)
    used = table.get_item(Key=quota_key()).get("Item", {}).get("count", 0)
    return reply(200, {"scans": [summary(i) for i in rows],
                       "today": {"used": int(used), "limit": MAX_SCANS_PER_DAY,
                                 "resetsAt": int(midnight.timestamp())}})


def cancel_scan(job_id):
    item = get_job(job_id)
    if item["status"] in TERMINAL:
        return reply(204)
    if item.get("batchJobId"):
        try:
            batch.terminate_job(jobId=item["batchJobId"], reason="Cancelled by the user")
        except ClientError:
            pass
    table.update_item(
        Key={"jobId": job_id},
        UpdateExpression="SET #s = :c, updatedAt = :u",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":c": "cancelled", ":u": int(time.time())},
    )
    return reply(204)


# ------------------------------------------------------------------ Roblox
# "Upload to Roblox Studio" puts the model in the visitor's own Roblox inventory. They sign in on
# Roblox's page (OAuth 2.0 with PKCE) and the site gets a one-time code, which this exchanges for
# a 15-minute access token. The app's client ID and secret are in SSM Parameter Store.
ROBLOX = "https://apis.roblox.com"
ROBLOX_SCOPES = {"asset:read", "asset:write"}
SIGN_IN_AGAIN = "The Roblox sign-in ran out. Click Upload to Roblox Studio and sign in again."


def roblox_app():
    """(client ID, client secret), or (None, None) when the app isn't set up."""
    try:
        got = ssm.get_parameters(Names=[f"{ROBLOX_PARAMS}/client-id", f"{ROBLOX_PARAMS}/client-secret"],
                                 WithDecryption=True)["Parameters"]
    except ClientError as e:
        print(f"couldn't read the Roblox app's settings: {e!r}")
        got = []
    vals = {p["Name"].rsplit("/", 1)[1]: p["Value"].strip() for p in got}
    if not vals.get("client-id") or not vals.get("client-secret"):
        return None, None
    return vals["client-id"], vals["client-secret"]


def roblox_config():
    """What the site needs to open Roblox's sign-in page. The client ID is public; the secret isn't."""
    return reply(200, {"clientId": roblox_app()[0]})


def roblox_call(path, token=None, data=None, content_type=None):
    """One call to Roblox's API -> its JSON. Raises urllib's HTTPError on a refusal."""
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(f"{ROBLOX}{path}", data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=18) as r:
        return json.loads(r.read() or b"{}")


def refusal(e):
    """The readable part of a Roblox error response."""
    raw = e.read().decode("utf-8", "replace")
    try:
        body = json.loads(raw)
        errors = body.get("errors") or [{}]
        text = body.get("message") or body.get("error_description") or errors[0].get("message") or ""
    except (ValueError, AttributeError, IndexError):
        text = ""
    return str(text)[:200] or f"error {e.code}"


def roblox_sign_in(code, verifier):
    """One-time code -> (access token, Roblox user ID). The refresh token is dropped on purpose:
    the site asks people to sign in for each upload rather than keeping access to their account."""
    client_id, secret = roblox_app()
    if not client_id:
        raise ApiError(501, "Uploading to Roblox isn't set up on this server yet. Download the GLB and "
                            "use Import 3D in Roblox Studio instead.")
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                   "client_id": client_id, "client_secret": secret}).encode()
    try:
        tokens = roblox_call("/oauth/v1/token", data=form, content_type="application/x-www-form-urlencoded")
    except urllib.error.HTTPError as e:
        print(f"Roblox refused the sign-in code: {e.code} {refusal(e)}")
        raise ApiError(502 if e.code >= 500 else 400, SIGN_IN_AGAIN) from None
    if not ROBLOX_SCOPES <= set(str(tokens.get("scope", "")).split()):
        raise ApiError(403, "Roblox didn't give permission to upload. Try again and allow both asset permissions.")
    token = tokens["access_token"]
    try:
        return token, str(roblox_call("/oauth/v1/userinfo", token)["sub"])
    except urllib.error.HTTPError as e:
        print(f"Roblox refused the user lookup: {e.code} {refusal(e)}")
        raise ApiError(502, SIGN_IN_AGAIN) from None


def roblox_create(token, user_id, name, glb):
    """Send the GLB as a Model owned by user_id. Returns the operation to poll."""
    meta = {"assetType": "Model", "displayName": name[:50],
            "description": "Scanned from a phone video with Bloxiscan",
            "creationContext": {"creator": {"userId": user_id}}}
    boundary = "bloxiscan" + uuid.uuid4().hex
    body = b"".join([
        f'--{boundary}\r\nContent-Disposition: form-data; name="request"\r\n\r\n'.encode()
        + json.dumps(meta).encode() + b"\r\n",
        f'--{boundary}\r\nContent-Disposition: form-data; name="fileContent"; filename="{name}.glb"\r\n'
        f"Content-Type: model/gltf-binary\r\n\r\n".encode() + glb + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    try:
        op = roblox_call("/assets/v1/assets", token, body, f"multipart/form-data; boundary={boundary}")
    except urllib.error.HTTPError as e:
        raise ApiError(502, f"Roblox refused the upload: {refusal(e)}") from None
    op_id = str(op.get("operationId") or str(op.get("path", "")).rsplit("/", 1)[-1])
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", op_id):
        raise ApiError(502, "Roblox didn't confirm the upload. Try again in a minute.")
    return op_id


def roblox_result(token, op_id, wait):
    """The finished asset, or None if Roblox is still working on it after `wait` seconds."""
    end = time.time() + wait
    while True:
        try:
            op = roblox_call(f"/assets/v1/operations/{op_id}", token)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise ApiError(400, SIGN_IN_AGAIN) from None
            if e.code != 429 and e.code < 500:
                raise ApiError(502, f"Roblox lost track of the upload: {refusal(e)}") from None
            op = {}                # busy: ask again
        failed = op.get("error") or op.get("status")
        if op.get("done") and op.get("response"):
            asset = op["response"]
            asset_id = str(asset["assetId"])
            return {"status": "done", "assetId": asset_id,
                    "url": f"https://create.roblox.com/dashboard/creations/store/{asset_id}/configure",
                    "moderation": (asset.get("moderationResult") or {}).get("moderationState")}
        if op.get("done"):
            detail = failed.get("message") if isinstance(failed, dict) else failed
            raise ApiError(502, f"Roblox rejected the model: {str(detail or 'no reason given')[:200]}")
        if time.time() + 1.5 > end:
            return None
        time.sleep(1.5)


def export_roblox(job_id, body):
    """Start an upload ({code, codeVerifier} from the sign-in) or ask about one ({uploadId})."""
    item = get_job(job_id)
    if item["status"] != "done":
        raise ApiError(409, "The scan hasn't finished yet.")

    upload_id = str(body.get("uploadId") or "")
    if upload_id:
        key = {"jobId": f"roblox-{upload_id}"}
        up = table.get_item(Key=key).get("Item") if re.fullmatch(r"[0-9a-f]{32}", upload_id) else None
        if not up or up["scan"] != job_id or "token" not in up or up["expiresAt"] < time.time():
            raise ApiError(404, SIGN_IN_AGAIN)
        done = roblox_result(up["token"], up["operation"], wait=4)
        if not done:
            return reply(202, {"status": "processing", "uploadId": upload_id})
        table.update_item(Key=key, UpdateExpression="REMOVE #t", ExpressionAttributeNames={"#t": "token"})
        return reply(200, done)

    code, verifier = str(body.get("code") or ""), str(body.get("codeVerifier") or "")
    if not 0 < len(code) <= 4096 or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier):
        raise ApiError(400, "Sign in with Roblox first.")
    r = json.loads(item["result"])
    try:
        glb = s3.get_object(Bucket=BUCKET, Key=r["glbKey"])["Body"].read()
    except ClientError:
        raise ApiError(410, "This model is no longer stored. Scan the object again.") from None
    if len(glb) > 20 * 1024 * 1024:
        raise ApiError(413, "Roblox takes models up to 20 MB; this one is larger.")
    token, user_id = roblox_sign_in(code, verifier)
    op_id = roblox_create(token, user_id, r["name"], glb)
    done = roblox_result(token, op_id, wait=3)
    if done:
        return reply(200, done)
    # Still processing: keep the token for the next calls, at most its own 15 minutes
    upload_id = uuid.uuid4().hex
    table.put_item(Item={"jobId": f"roblox-{upload_id}", "scan": job_id, "operation": op_id, "token": token,
                         "expiresAt": int(time.time()) + 840})
    return reply(202, {"status": "processing", "uploadId": upload_id})


# ----------------------------------------------------------------- handler
def json_body(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise ApiError(400, "The request body isn't JSON.") from None
    return body if isinstance(body, dict) else {}


def handler(event, context):
    route = event.get("routeKey", "")
    job_id = (event.get("pathParameters") or {}).get("id")
    try:
        if route == "POST /scans":
            return create_scan(json_body(event))
        if route == "GET /scans":
            return list_scans()
        if route == "POST /scans/{id}/start":
            return start_scan(job_id)
        if route == "GET /scans/{id}":
            return get_scan(job_id)
        if route == "POST /scans/{id}/cancel":
            return cancel_scan(job_id)
        if route == "POST /scans/{id}/roblox":
            return export_roblox(job_id, json_body(event))
        if route == "GET /roblox/config":
            return roblox_config()
        return reply(404, {"message": "Not found."})
    except ApiError as e:
        return reply(e.status, {"message": e.message})
    except Exception as e:  # noqa: BLE001
        print(f"error on {route}: {e!r}")
        return reply(500, {"message": "The server hit an error. Try again in a moment."})
