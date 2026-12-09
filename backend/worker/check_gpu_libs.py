"""Build-time check (backend/Dockerfile): ONNX Runtime's CUDA provider finds every library it links.

When it can't, onnxruntime quietly runs the mask network on the CPU, so the masks stage takes
minutes instead of seconds on a GPU machine billed by the minute. That happened once:
onnxruntime-gpu 1.27 and later are built for CUDA 13, and the COLMAP base image has CUDA 12.9.
The driver (libcuda.so.1) only exists on the GPU host, so it isn't checked here.
"""
import os
import subprocess
import sys

import nvidia
import onnxruntime

lib = os.path.join(os.path.dirname(onnxruntime.__file__), "capi", "libonnxruntime_providers_cuda.so")
# cuDNN comes from the nvidia-* pip packages; make_masks.py loads it with onnxruntime.preload_dlls()
pip_libs = [os.path.join(p, d, "lib") for p in nvidia.__path__ for d in sorted(os.listdir(p))
            if os.path.isdir(os.path.join(p, d, "lib"))]
env = dict(os.environ, LD_LIBRARY_PATH=":".join(pip_libs + [os.environ.get("LD_LIBRARY_PATH", "")]))
out = subprocess.run(["ldd", lib], env=env, capture_output=True, text=True, check=True).stdout
missing = [line.split()[0] for line in out.splitlines()
           if "not found" in line and not line.strip().startswith("libcuda.so")]
if missing:
    sys.exit(f"onnxruntime-gpu {onnxruntime.__version__} can't use the GPU in this image, "
             f"missing {', '.join(missing)}. Pin a version built for the image's CUDA "
             "(backend/worker/requirements.txt).")
print(f"onnxruntime-gpu {onnxruntime.__version__}: the CUDA provider's libraries are all here")
