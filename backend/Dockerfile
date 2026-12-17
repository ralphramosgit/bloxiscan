# The scan worker for AWS Batch: COLMAP (CUDA) + the bloxiscan pipeline.
# Build from the repo root:  docker build -f backend/Dockerfile -t bloxiscan-worker .
# Pinned to the COLMAP image of 2026-11-09 (Ubuntu 24.04, CUDA 12.9 runtime).
FROM colmap/colmap:20261109.9263

ENV DEBIAN_FRONTEND=noninteractive PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv python3-dev \
        libgl1 libgomp1 libglib2.0-0 libegl1 libx11-6 curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && python3 -m venv /opt/venv

# The fallback mask network (IS-Net, general use), checked against its published hash
RUN mkdir -p /app/models \
 && curl -fsSL -o /app/models/isnet-general-use.onnx \
        https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx \
 && echo "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a  /app/models/isnet-general-use.onnx" | sha256sum -c -

COPY backend/worker/requirements.txt /tmp/worker-requirements.txt
RUN pip install --upgrade pip && pip install -r /tmp/worker-requirements.txt

# The mask network: BiRefNet (general, lite), which keeps the thin parts and holes IS-Net misses.
# After the packages, so adding it didn't mean installing them all again
RUN curl -fsSL -o /app/models/birefnet-general-lite.onnx \
        https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx \
 && echo "5600024376f572a557870a5eb0afb1e5961636bef4e1e22132025467d0f03333  /app/models/birefnet-general-lite.onnx" | sha256sum -c -

WORKDIR /app
COPY bloxiscan/ bloxiscan/
COPY scripts/ scripts/
COPY backend/worker/ backend/worker/
# Fail here, not at scan time, if ONNX Runtime's CUDA provider can't load (it would mask on the CPU)
RUN python backend/worker/check_gpu_libs.py

ENV MASK_MODEL=/app/models/birefnet-general-lite.onnx MASK_MODEL_FALLBACK=/app/models/isnet-general-use.onnx COLMAP_GPU=1
ENTRYPOINT ["/opt/nvidia/nvidia_entrypoint.sh"]
CMD ["python", "/app/backend/worker/run_scan.py", "--workdir", "/tmp/scan"]
