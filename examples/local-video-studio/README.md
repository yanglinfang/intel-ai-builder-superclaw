# SuperClaw local video studio (experimental)

An example of SuperClaw's local agent submitting video jobs through n8n MCP.
This branch builds on the Bonsai/Telegram preview in PR #9. The bridge is a host-side
prototype, not a new built-in SuperClaw feature or an unattended production service.

```
SuperClaw / Bonsai -> n8n MCP -> authenticated localhost worker
                                    |
                     wait for agent idle; unload local model
                                    |
                      ComfyUI / Wan -> Kokoro CPU -> FFmpeg
                                    |
                     workspace delivery; restore local model
```

The tested PC has an RTX 3080 Ti (12 GiB VRAM), 15.9 GiB usable system RAM,
and models, caches and paging on D:. GPU inference is sequential. The worker does
not stop another client from independently reloading a model during a render.

## What is included

- `worker.py`: bearer-authenticated loopback HTTP bridge, one active job, persisted
  final status, bounded input validation, model release/restoration and workspace delivery.
- `render.py`: Wan 2.1 T2V 1.3B or Wan 2.2 I2V A14B Q4_K_M, local Kokoro voice,
  H.264/AAC MP4 and external SRT. Long narration loops the short generated shot.
- `workflows.json`: two **inactive, credential-free** n8n workflow templates.
- `download_wan22.py`, `models.json`: resumable expert download with fixed SHA-256 checks.
- `build_walkthrough.py`: the operator-assisted screenshot/diagram film recipe,
  with exposure smoothing and a fixed foreground for the aurora shot.
- `measurements.json`: sanitized measurements and their limits, not raw chat history.
- `image-prompt.json`: prompt used with the built-in GPT image tool. No image API key
  or automatic cloud image integration is included.

No models, installed packages, user screenshots, source recordings, credentials,
session transcripts, databases or service lock files are distributed here.

## Install on Windows

Use a separate runtime directory outside your checkout. Defaults use D:.
These are manual prototype setup steps, not a clean-installer claim.
Prerequisites: Python 3.12, Git, Node compatible with n8n 2.50.6, an NVIDIA driver
compatible with your chosen PyTorch build, and the running SuperClaw preview.
Stop an existing video worker/n8n instance before setup; this script does not stop it.

```powershell
./setup.ps1 -StudioRoot D:/video-studio
python -m venv D:/video-studio/venv
D:/video-studio/venv/Scripts/python.exe -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128
git clone https://github.com/comfyanonymous/ComfyUI.git D:/video-studio/ComfyUI
git -C D:/video-studio/ComfyUI checkout 9e7bef501473f86a55fa6a2a6b8eb651e0f1ceac
git clone https://github.com/city96/ComfyUI-GGUF.git D:/video-studio/ComfyUI/custom_nodes/ComfyUI-GGUF
git -C D:/video-studio/ComfyUI/custom_nodes/ComfyUI-GGUF checkout 6ea2651e7df66d7585f6ffee804b20e92fb38b8a
D:/video-studio/venv/Scripts/python.exe -m pip install -r D:/video-studio/ComfyUI/requirements.txt
D:/video-studio/venv/Scripts/python.exe -m pip install -r D:/video-studio/ComfyUI/custom_nodes/ComfyUI-GGUF/requirements.txt
D:/video-studio/venv/Scripts/python.exe -m pip install -r D:/video-studio/requirements.txt
npm install --prefix D:/video-studio/n8n n8n@2.50.6
D:/video-studio/venv/Scripts/python.exe D:/video-studio/download_wan22.py
```

Dependencies outside `requirements.txt` are governed by the pinned ComfyUI/loader
requirements; this is not a fully locked transitive environment. ComfyUI may recommend
a newer CUDA runtime; the measured installation used CUDA 12.8/driver 560.94.

Install the supporting weights according to their publishers' licenses:

| Source | Destination relative to runtime root |
|---|---|
| [Comfy-Org Wan 2.1 repackaged](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged): `umt5_xxl_fp8_e4m3fn_scaled.safetensors` | `ComfyUI/models/text_encoders/` |
| Same repository: `wan_2.1_vae.safetensors` | `ComfyUI/models/vae/` |
| Same repository: `wan2.1_t2v_1.3B_fp16.safetensors` (only needed for default T2V) | `ComfyUI/models/diffusion_models/` |
| [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx): `kokoro-v1.0.onnx`, `voices-v1.0.bin` | `$env:KOKORO_ROOT`, default `D:/SuperClaw/data/kokoro` |

The two Wan 2.2 experts alone occupy 18.0 GiB. Allow additional space for encoder,
VAE, speech weights, dependencies, model offload/paging and output clips. Inspect
publisher licenses separately; this example does not redistribute weights.

### Configure credentials locally

`setup.ps1` generates a random worker token under `private/worker-token.txt` and
restricts the private and n8n-data directories to the current Windows user and SYSTEM.
The worker fails closed if its token file is absent/too short. No token is printed
or written to a workflow export. Do not move runtime data into the checkout.

1. Run `D:/video-studio/start.ps1` (optional parameters: `-StudioRoot`,
   `-SuperClawData`, `-Workspace`). It starts n8n and the worker hidden on loopback.
   ComfyUI starts only during rendering. Use `VIDEO_STUDIO_ROOT` when running Python
   scripts directly with a non-default directory; `SUPERCLAW_DATA`,
   `SUPERCLAW_WORKSPACE`, and `KOKORO_ROOT` override the other paths.
2. Open http://localhost:5678 and create your own n8n owner account.
3. In n8n create an **HTTP Header Auth** credential: name `Authorization`, value
   `Bearer ` followed by your local token. Copy it locally into the credential UI;
   never send it to the agent or publish an n8n credential export.
4. Import the two workflows using n8n's CLI (`n8n import:workflow --input=.../workflows.json`,
   with the same `N8N_USER_FOLDER` as the launcher). Restart n8n after CLI import.
   Alternatively split the JSON array into two objects and import each through the UI.
5. Select your credential in **both** the `MCP input` webhook and `Local video worker`
   HTTP node of **each** workflow. Keep webhook Header Auth enabled. Publish both
   workflows and enable their MCP availability/instance MCP access in n8n.
6. In SuperClaw add `n8n-video` with n8n's instance MCP URL, normally
   `http://localhost:5678/mcp-server/http`, then sign in and authorize the connection.
   Use the URL displayed by your n8n instance if it differs.

Worker and ComfyUI listen on 127.0.0.1 only. Do not expose this prototype to a LAN
or the Internet. ComfyUI itself is unauthenticated and must remain loopback-only.
Only trusted local users should share the PC. The worker accesses ServiceHub's
local credential to manage inference, but never passes it to n8n or the agent.

## Submit from SuperClaw

Put an image you own in `D:/video-studio/ComfyUI/input/start.png`. Ask the local agent:

> Use only n8n-video MCP tools. Find the "Video Studio - render local video"
> workflow and inspect its details. Execute once in production using triggerNodeName
> "MCP input" and inputs.webhookData = {method: "POST", body: {model: "wan22-i2v-q4",
> image: "start.png", scenes: [{prompt: "Locked camera. Soft aurora drifting slowly
> over a fixed mountain silhouette. Constant exposure. No new objects.", narration:
> "From one prompt, a quiet atmosphere."}]}}. Retrieve the execution result, report
> the worker job ID and finish your turn. Do not wait, poll, use shell tools, delegate
> or switch models. The worker will restore the local model after rendering.

Find the workflow ID rather than assuming the IDs from someone else's n8n instance.
Leave the local model idle during generation. Later ask the status workflow with
`inputs.webhookData.body = {job_id: "the returned UUID"}`. The agent's compliance
with tool-only instructions is not guaranteed; this is not a sandbox boundary.

Render inputs: `model` is `wan21-t2v-1.3b` (default) or `wan22-i2v-q4`.
`scenes` contains 1–6 nonempty prompt/narration pairs, up to 2,000 characters each.
Wan 2.2 requires an existing image basename (PNG/JPEG/WebP), no paths; all scenes
reuse that image. Jobs can take many minutes. Status remains busy during restoration.
Outputs go to `<workspace>/video-studio/<job-id>/`: MP4, SRT and report JSON.

## Walkthrough recipe and honest scope

The bridge does not autonomously author the complete walkthrough. The packaged
`build_walkthrough.py` is the specific, operator-assisted film recipe. Set
`WALKTHROUGH_ROOT` to an external production directory containing:

- `assets/aurora-gpt.png`: your starting image, generated separately;
- `assets/setup-1.png`: n8n workflow list;
- `assets/setup-2.png`: SuperClaw MCP connections;
- `assets/setup-3.png`: SuperClaw model routing;
- `assets/setup-live.png`: combined submission/workflow screenshot;
- `execution-evidence.json`: `{ "n8n_execution_id": "your actual execution ID" }`.

The screenshot crops are tuned to the original captures; adjust `make_assets()`
and `live_capture()` for yours. Review all screen content before publishing.
Run `python build_walkthrough.py --prepare --preencode`, then after a successful
worker render `python build_walkthrough.py --job <actual-job-uuid>` using the studio
venv. It reads that job's persisted report and native 81-frame Wan clip. It requires
successful restoration of a previously loaded local model. Public copies of the
operator's screenshots and raw execution logs are deliberately omitted.

The aurora finish holds the original foreground still (native rows 400+), blends
through rows 350–400 and applies five-frame exposure smoothing to the sky. This is
a composite, not raw model output. Voice uses local Kokoro; FFmpeg exports a
1080p/30 fps presentation and captions. The native animation stays 768x480/16 fps.
No optical-flow interpolation or animation looping is used by this walkthrough.

## Measured results and limitations

See `measurements.json`. Three successful 81-frame Wan runs took 1,217.67,
1,228.41 and 1,227.58 seconds (mean 20m25s). They used different scenes, not a matched
benchmark. The final film is 92.9 seconds but contains 5.06 seconds of unique generated
motion. Resource observations from the first run sampled every 15 seconds reached
9,011 MiB GPU memory and 0.23 GiB available system RAM; no continuous peak, energy,
cloud cost or general quality benchmark is claimed.

The aurora finishing step reduced a coarse p95 adjacent-frame mean sky-brightness
change from 3.43 to 1.15/255. This is exposure variation, not overall perceptual quality.
The earlier robot and rabbit examples showed shape/temporal errors. A fixed horizon
and soft atmospheric content make such errors less distracting, not universally solved.

The verified local agent made three MCP calls and one submission, then the worker
rendered and restored Bonsai. Codex still supplied creative direction, narration,
layout, finishing and verification. No fully autonomous film-production claim.

## Checks and operational limits

```powershell
D:/video-studio/venv/Scripts/python.exe -m unittest discover -s examples/local-video-studio/tests -v
```

Tests exercise authentication, malformed/oversize inputs, path rejection, busy
restoration, persisted status and credential-free exports without GPU inference.
The measured live renders predate packaging; packaging checks do not constitute a
new clean install, n8n OAuth test or GPU rerun. Run a short local smoke job after setup.

This is an in-process runner with no cancellation/crash recovery. Do not restart
the worker during a job. A failed model restoration is reported as a warning, not
hidden. The example does not enforce network isolation and does not prevent other
SuperClaw tools/providers from sending data outside the PC. Screen-recording editing
and full autonomous production remain separate work; the screenshot recipe is not
exposed as an n8n tool. Keep software UI as actual captured pixels, not generated UI.
