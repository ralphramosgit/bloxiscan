"""The scan API: one Lambda behind an API Gateway HTTP API.

Implements the contract the frontend calls (web/src/lib/api/http.ts, web/README.md):

    POST /scans               create a job, start the GPU machine, return a presigned S3 PUT
    POST /scans/{id}/start    check the upload and hand it to the waiting job -> 202
    GET  /scans/{id}          the job: status, eight stages, result or error
    POST /scans/{id}/cancel   stop the Batch job                              -> 204
    POST /scans/{id}/roblox   upload the GLB to Roblox through Open Cloud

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
import os
import re
import time
import urllib.error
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
MAX_SCANS_PER_DAY = int(os.environ.get("MAX_SCANS_PER_DAY", "10"))
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "1024")) * 1024 * 1024
ROBLOX_PARAMS = os.environ.get("ROBLOX_PARAM_PREFIX", "/bloxiscan/roblox")
STAGE_IDS = ["frames", "cameras", "masks", "isolate", "mesh", "simplify", "texture", "export"]
TERMINAL = {"done", "failed", "cancelled"}
DAY = 86400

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
    return {"name": clean_name(o.get("name")), "scale": scale, "triangleBudget": budget, "textureSize": tex}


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
        "expiresAt": now + 30 * DAY, "fileName": file_name[:200], "contentType": content_type,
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


def take_daily_slot():
    """Count GPU jobs per UTC day; refuse past MAX_SCANS_PER_DAY."""
    day = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    try:
        table.update_item(
            Key={"jobId": f"quota-{day}"},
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
        r = json.loads(item["result"])
        url = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": BUCKET, "Key": r["glbKey"], "ResponseContentType": "model/gltf-binary",
                    "ResponseContentDisposition": f'attachment; filename="{r["name"]}.glb"'},
            ExpiresIn=3600)
        view["result"] = {"name": r["name"], "glbUrl": url, "glbBytes": r["glbBytes"], "metrics": r["metrics"]}
    if status == "failed" and item.get("error"):
        view["error"] = json.loads(item["error"])
    return view


def get_scan(job_id):
    return reply(200, job_view(reconcile(get_job(job_id))))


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
def roblox_settings():
    try:
        got = ssm.get_parameters(Names=[f"{ROBLOX_PARAMS}/api-key", f"{ROBLOX_PARAMS}/creator-id"],
                                 WithDecryption=True)["Parameters"]
    except ClientError:
        got = []
    vals = {p["Name"].rsplit("/", 1)[1]: p["Value"] for p in got}
    if "api-key" not in vals or "creator-id" not in vals:
        raise ApiError(501, "Upload to Roblox isn't set up on this server yet. Download the GLB and "
                            "use Import 3D in Roblox Studio instead.")
    return vals["api-key"], vals["creator-id"]


def roblox_call(req):
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise ApiError(502, f"Roblox refused the upload ({e.code}): {detail}") from None


def poll_operation(api_key, op_path, deadline):
    url = f"https://apis.roblox.com/assets/v1/{op_path}"
    while time.time() < deadline:
        op = roblox_call(urllib.request.Request(url, headers={"x-api-key": api_key}))
        if op.get("done"):
            if "error" in op:
                raise ApiError(502, f"Roblox rejected the model: {op['error'].get('message', op['error'])}")
            return op["response"]["assetId"]
        time.sleep(1.5)
    return None


def asset_reply(asset_id):
    return reply(200, {"assetId": str(asset_id),
                       "url": f"https://create.roblox.com/dashboard/creations/store/{asset_id}/configure"})


def export_roblox(job_id, deadline):
    item = get_job(job_id)
    if item["status"] != "done":
        raise ApiError(409, "The scan hasn't finished yet.")
    if item.get("robloxAssetId"):
        return asset_reply(item["robloxAssetId"])
    api_key, creator = roblox_settings()
    op_path = item.get("robloxOperation")
    if not op_path:
        r = json.loads(item["result"])
        glb = s3.get_object(Bucket=BUCKET, Key=r["glbKey"])["Body"].read()
        if len(glb) > 20 * 1024 * 1024:
            raise ApiError(413, "Roblox takes models up to 20 MB; this one is larger.")
        meta = {"assetType": "Model", "displayName": r["name"][:50],
                "description": "Scanned from a phone video with Bloxiscan",
                "creationContext": {"creator": {"userId": str(creator)}}}
        boundary = "bloxiscan" + uuid.uuid4().hex
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="request"\r\n\r\n'.encode()
            + json.dumps(meta).encode() + b"\r\n",
            f'--{boundary}\r\nContent-Disposition: form-data; name="fileContent"; filename="{r["name"]}.glb"\r\n'
            f"Content-Type: model/gltf-binary\r\n\r\n".encode() + glb + b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
        op = roblox_call(urllib.request.Request(
            "https://apis.roblox.com/assets/v1/assets", data=b"".join(parts), method="POST",
            headers={"x-api-key": api_key, "Content-Type": f"multipart/form-data; boundary={boundary}"}))
        op_path = op.get("path") or f"operations/{op.get('operationId')}"
        table.update_item(Key={"jobId": job_id}, UpdateExpression="SET robloxOperation = :o",
                          ExpressionAttributeValues={":o": op_path})
    asset_id = poll_operation(api_key, op_path, deadline)
    if not asset_id:
        raise ApiError(504, "Roblox is still processing the model. Press Upload again in a minute.")
    table.update_item(Key={"jobId": job_id}, UpdateExpression="SET robloxAssetId = :a",
                      ExpressionAttributeValues={":a": str(asset_id)})
    return asset_reply(asset_id)


# ----------------------------------------------------------------- handler
def handler(event, context):
    route = event.get("routeKey", "")
    job_id = (event.get("pathParameters") or {}).get("id")
    try:
        if route == "POST /scans":
            raw = event.get("body") or "{}"
            if event.get("isBase64Encoded"):
                raw = base64.b64decode(raw).decode()
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                raise ApiError(400, "The request body isn't JSON.") from None
            return create_scan(body if isinstance(body, dict) else {})
        if route == "POST /scans/{id}/start":
            return start_scan(job_id)
        if route == "GET /scans/{id}":
            return get_scan(job_id)
        if route == "POST /scans/{id}/cancel":
            return cancel_scan(job_id)
        if route == "POST /scans/{id}/roblox":
            deadline = time.time() + context.get_remaining_time_in_millis() / 1000 - 4
            return export_roblox(job_id, deadline)
        return reply(404, {"message": "Not found."})
    except ApiError as e:
        return reply(e.status, {"message": e.message})
    except Exception as e:  # noqa: BLE001
        print(f"error on {route}: {e!r}")
        return reply(500, {"message": "The server hit an error. Try again in a moment."})
