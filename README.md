# dayoner-render-worker

RunPod Serverless worker that renders Dayoner's 3D voxel cartoons: Blender 5.2 on the GPU (Eevee, falling back to
Cycles where the container has no EGL), Whisper word timings for lip sync, ffmpeg assembly, and an upload to Vercel
Blob with a one-file token from the job.

The image holds tools only. The render scripts arrive with every job (`input.scripts`), so this repository contains
no product code and no keys. See `handler.py` for the job format; `{"input": {"kind": "probe"}}` checks the GPU and
both render engines without uploading anything.

The image is built by GitHub Actions on every push to `main`: `ghcr.io/pajeetos/dayoner-render-worker:latest`.

## One scene on two GPUs

A job may carry `split`: the lead makes the timing, faces and models, shares them through a one-file Blob token,
renders the first half and assembles; a helper job renders the second half and shares its frames. They read each
other's progress from a link the app signs. A helper that is late, failed or never got a GPU costs nothing but its
own time: the lead renders that half itself. See `handler.py` for the format.

## The CPU worker (`cpu/`)

Video edits (HyperFrames: headless Chrome and ffmpeg) and funnel crawls run on RunPod's CPU endpoints, a worker per
task, started only when tasks wait. The image has Node with the worker's packages, Chrome, ffmpeg and the matte venv;
the worker's own files arrive with every job (`input.scripts`), and its address and secret come from the endpoint's
environment, never from a job. A drain job asks the app for tasks until none is left, then stops. See `cpu/handler.py`;
`{"input": {"kind": "probe"}}` checks the tools and calls nobody.

Built by GitHub Actions on every push that touches `cpu/`: `ghcr.io/pajeetos/dayoner-render-worker:cpu-latest` and
`:cpu-<sha>`. The selfie segmenter in `cpu/models` is Google's MediaPipe model (Apache 2.0, see its NOTICE).
