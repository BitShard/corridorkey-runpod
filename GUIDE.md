# Operating the CorridorKey worker

[Quick start](README.md) · [All settings](volume/corridorkey.toml) · [Runpod lifecycle controls](https://docs.runpod.io/pods/pod-lifecycle)

## First deployment

Use a trusted network volume in a data center with the GPU you intend to use. Allow about 6 GB of free volume space for the initial model cache, plus source footage, generated hints, versioned renders and headroom. The first job needs outbound HTTPS to GitHub, Hugging Face and Google Cloud Storage. The stock-image option additionally needs PyPI. Repeated launches use the model cache on the volume. The Pod disk holds scratch data, including per-frame features. Its requirements grow with frame count, resolution and low-memory mode. Test a representative clip before sizing a long batch.

Start with a short, constant-frame-rate clip, ideally one with a known good key. Save this as `input/test/corridorkey.toml` beside the clip.

```toml
[key]
num_frames = 24
outputs = ["alpha", "checker", "cutout"]
```

Check the foreground choice, edges and transparency. Remove the frame limit when satisfied. Changing it creates a new version. No previous render is overwritten.

| Goal | Command from the repository root |
| --- | --- |
| Preview shot and matte matches, no GPU | `python tools/pack.py` then `python volume/corridorkey.pyz plan --root PATH_TO_VOLUME` |
| Inspect the effective global settings | `python volume/corridorkey.pyz settings --root PATH_TO_VOLUME` |
| Preview a private template | `python tools/runpod.py template` |
| Preview a one-batch GPU Pod | `python tools/runpod.py batch --volume VOLUME_ID --hours 4` |
| Preview a watcher with a time limit | `python tools/runpod.py watch --volume VOLUME_ID --hours 8` |
| Use GHCR | Append `--image ghcr.io/bitshard/corridorkey-runpod:1.2.0` to the Runpod helper command |

Only `tools/runpod.py` contacts the Runpod control plane. It prints a preview until you add `--apply`. Batch and watch deploy directly from the template settings, so creating a saved template is optional. Use one Pod per volume. Both helper deployments ask Runpod to stop on process exit. A watcher normally runs until stopped. Time limits count from the API request and can interrupt work. Monitor the console for initialization failures and verify the final status before leaving a Pod unattended.

In the console, selecting a network volume and an appropriate GPU is still required after selecting a saved template. A stopped Pod may have storage charges. Terminating it discards the container disk. Keep the network volume until you have verified your copies of the results.

## Edges and transparency

The 1.1 defaults also work on a running 1.0 Pod. Save these values in a shot's `corridorkey.toml`, merging existing keys. For a short trial uncomment the frame limit. Return to the full duration by removing the limit.

```toml
[key]
outputs = ["cutout", "checker"]
output_format = "video"
despill_strength = 0.67
cutout_linear = false
# num_frames = 48
```

Use the checker MP4 to review the key. In an editor, interpret the ProRes 4444 MOV as **straight (unmatted)** and check it over both light and dark backgrounds. A player that ignores alpha can reveal colors in fully transparent areas.

- **Green fringe with a good silhouette** · CorridorKey applies despill to `cutout` and `checker`. Its [green suppression formula](https://github.com/nikopueringer/CorridorKey2.0/blob/485f5e9ab759ead6138cc990776184b59d6ea971/corridorkey/runtime.py#L604-L614) balances excess green near two thirds strength. Higher values can introduce magenta. Lower the strength if genuine green details lose color. The operation affects the entire foreground. For blue screens, review the color separately.
- **Holes or extra background** · Add `"alpha"` to the output list to inspect opacity. Check matte alignment and try `hint_quality = 0.75` for approximate hints. Despill changes RGB, leaving opacity intact.
- **Raw passes** · Select `["alpha", "fg"]` for the previous separate grayscale and raw RGB previews. Neither MP4 embeds alpha. The `fg` pass skips despill.

Starting in 1.1, add this section for a transparent web copy alongside the MOV. VP9 encoding takes extra CPU time, subsamples color to 4:2:0 and requires a player with VP9 alpha support. Keep the MOV for editing. WebM requires video output with `cutout` and `cutout_linear = false`. Disable WebM for EXRs.

```toml
[video]
webm = true
webm_crf = 18
```

**Upgrading** · A new worker version queues fresh renders for all visible shots and retains earlier versions. Check free space first. Existing Pods keep their original image and variables. On a new Pod, explicit volume and shot settings still win over template defaults. Remove old output overrides to adopt the new defaults.

## Animation preset

Worker 1.2.0 adds optional finishing after the model predicts a shot. The [complete profile](presets/animation/corridorkey.toml) selects a transparent ProRes master, checkerboard preview, refined alpha, unmodified foreground and VP9 WebM at CRF 12. Upload it as `/workspace/corridorkey.toml` before deploying. It contains worker settings, so keep the complete file at the volume root. Back up any settings you need to keep.

To apply just the finishing steps to one sequence, put the following section in its shot folder. The template equivalent is `CK_ANIMATION_ENABLED=true`. The switch leaves your output list and CRF unchanged. The complete profile sets those separately.

```toml
[animation]
enabled = true
edge_strength = 0.70
glow_strength = 0.95
glow_size = 40
temporal_strength = 0.35
```

| Setting | Effect | When to reduce it |
| --- | --- | --- |
| `edge_strength` | Darkens gray fringes next to dark linework, preserving alpha coverage. Extends edge color into fully transparent video pixels to limit color bleed during encoding. | Light outlines look too dark. |
| `glow_strength` | Lifts straight RGB and reduces alpha reciprocally on small, bright islands. This preserves their contribution over black in the working color space. | Pale dots or detached highlights should stay solid. |
| `glow_size` | Maximum connected particle span in pixels at 720p, scaled to the shorter side. Accepts 1–256. | Small lettering or white graphics are picked up. |
| `temporal_strength` | Blends small alpha fluctuations at stable boundaries with the preceding frame. Large motion and opacity changes bypass the blend. | A moving edge feels sluggish. |

Strengths accept 0–1. Set a strength to zero to bypass its step. For a standard comparison, set `enabled = false`. A changed render setting creates a new version. Compare the same frames over dark and white backgrounds, particularly during a fade.

The worker processes frames on the CPU before encoding and keeps only the preceding matte and luminance for smoothing. Animation WebM uses a slower VP9 encoding setting. The checker and matte reflect the finished cutout. Raw `fg` and generated guidance passes stay unchanged. For linear EXR outputs use `webm = false` and `output_format = "exr"`.

This is a heuristic. A light attached to a large shape may be missed, and a small bright graphic can be mistaken for a light. Effects already lost from the matte cannot be recovered. For precise additive effects, keep a separate effects layer when possible.

## Matte matching

| Source | Example companion | Use |
| --- | --- | --- |
| `input/A/take.mov` | `input/A/take_AlphaHint.mp4` | Full video |
| `input/A/take.mov` | `input/A/AlphaHint/take.mp4` | Full video matched by stem (1.1+) |
| `input/A/take.mov` | `input/A/take_AlphaHint/000001.png` and subsequent frames | Full sequence |
| `input/A/take.mov` | `input/A/takeFrameHint.png` | First frame |
| `input/A/take.mov` | `hints/A/take.png` | First frame, separate tree |
| `input/A/take.mov` | `hints/A/take/000001.exr` and subsequent frames | Full sequence, separate tree |
| `input/A/Input/*.exr` | `input/A/AlphaHint/*.png` | Paired folders, with one plate folder under A |
| `input/A/plate/*.png` | `input/A/plate_AlphaHint/*.png` | Named sequence pair |

1. A video wins over a sequence, which wins over a still. At equal type, an explicit shot name wins over a generic companion. Two equal matches produce an error for that shot.
2. Matching ignores case. Suffixes such as `_alpha`, `_matte`, `.mask` and `-hint` are reserved. Generic names like `matte.png` or `AlphaHint/` are intended for single-source folders. Use unique stems for sources sharing a directory, even if the file extensions differ.
3. Hints are external files. Full-video and sequence hints should be grayscale, in frame order, with one image per source frame. Supply a single-channel or alpha-bearing image at source resolution for first-frame guidance. Extract an embedded alpha channel as a separate matte before ingest.
4. A supplied but broken hint fails its shot. The worker does not silently abandon it. For a hint-free comparison use `[hints]` with `enabled = false`.
5. Use `[key]` with `hint_quality = 0.75` for rough mattes and `0.95` for accurate guidance. To keep a full matte authoritative across overlapping windows set `carry_hint = false`. First-frame hints usually benefit from carry.

Generated hints are half-float EXRs in the version's `generated/` folder. Set `keep_generated = false` to use temporary Pod storage instead. Full generation writes an extra sequence and makes a second inference pass. Automatic native keying produces no separate draft. Include `alpha` in `outputs` to retain the final matte.

## Volume and template variables

The settings file is optional. Put it at `/workspace/corridorkey.toml`. Every documented TOML setting has an environment equivalent formed from `CK_`, section and key in uppercase with underscores. Use comma-separated output names, lowercase booleans and plain numbers.

| Example | Effect |
| --- | --- |
| `CK_KEY_OUTPUTS=alpha,cutout` | Matte plus transparent foreground |
| `CK_VIDEO_WEBM=true` | Additional transparent VP9 WebM from the sRGB MOV |
| `CK_ANIMATION_ENABLED=true` | Enable line, glow and temporal adjustments |
| `CK_KEY_OUTPUT_FORMAT=exr` | One linear sequence per selected output |
| `CK_HINTS_MISSING=generate_first` | Generate guidance where missing |
| `CK_KEY_DESPILL_STRENGTH=0.65` | Change checker and cutout despill |
| `CK_KEY_HANN_CHUNK=8`, `CK_KEY_HANN_STRIDE=4` | Manual temporal window |
| `CK_WORKER_REQUIRE_READY=true` | Require explicit upload markers |
| `CK_WORKER_INPUT_DIR=plates` | Scan a different folder on the volume |

For a custom mount, `CK_ROOT` locates the volume itself. Input, hints, cache and output directories are distinct relative paths beneath it. Invalid global settings stop startup. Invalid changes during a watch pause new scans until corrected. A broken folder override isolates that subtree. A scan takes a snapshot of the settings, so edits affect the next scan. The explicit `--once` switch on a batch deployment takes precedence over watch mode.

Leave both Hann settings at zero and `low_vram = false` for automatic per-clip memory selection. To lower the peak manually try `low_vram = true`, `hann_chunk = 8`, `hann_stride = 4` and `stage2_batch = 1`. A smaller window trades temporal context for memory. A manual low-memory profile without a chunk uses 8. Frame directories always start at their first image. For partial, guided shots use `start_mode = "begin"`.

## Uploads, versioning and recovery

- **Once** assumes the upload is complete. **Watch** polls every 15 seconds by default and waits for the same input and hint metadata for at least 30 seconds. A stalled transfer can look complete. For long uploads use a hidden staging folder and rename it after all files have arrived, or enable ready markers.
- For `host.mov`, upload an empty `host.mov.ready` last. For a sequence place `.ready` inside the plate directory. Remove old markers before replacing a shot. The worker never deletes inputs, hints or markers.
- A version key includes paths, sizes, modification times, selected guidance, render settings and pinned releases. It avoids hashing every frame over network storage. If a replacement preserves size and timestamps, change `worker.revision` or touch that input. A changed global render setting can queue every shot. Use a folder override for a local edit.
- A hidden staging directory becomes visible under its version key only after rendering and validation. `complete.json` records the original paths and output sizes. Upstream text logs can reference ephemeral frame links and staging paths. Use the JSON manifest as the durable record. An interruption can leave an unreferenced `.render-*` folder. Inspect it after the worker has stopped.
- At startup the worker checks recorded sizes. In watch mode it trusts verified versions for the rest of the process while their manifest exists. Restart to recheck sizes. Corrupt or incomplete versions are preserved under `.incomplete-*` when repaired. Keep enough space for both versions.
- Failed shots appear in `output/status.json` and the Pod log. Other shots continue. Correct the file or settings and the next scan sees a new version. For a transient failure, restart the batch or watcher. Resume is at shot boundaries. The current shot starts over.
- Exit codes are 0 for success, 1 for job or discovery errors, 2 for startup or configuration failure, and 3 for a batch waiting on readiness markers. A watch can be idle with no jobs. Confirm the input path and mount if the queue looks empty.
- The worker takes an advisory lock where the file system supports it. Avoid simultaneous writers to the same volume. Use only trusted mounts. Model caches and bootstrap files are part of the execution environment.

## Build, test and publish

```sh
python -m unittest discover -s tests -v
python tools/pack.py
docker build --platform linux/amd64 -t corridorkey-runpod:local .
docker run --rm -v "$PWD/volume:/workspace" corridorkey-runpod:local python -I /opt/ckpod/volume/corridorkey.pyz plan
docker run --rm --gpus all -v "$PWD/volume:/workspace" corridorkey-runpod:local python -I -u /opt/ckpod/volume/corridorkey.pyz run --once
```

For the media integration test, mount the repository in the image and run the included script. It downloads the pinned source and exercises the real readers, writers and render functions with simulated GPU predictions. It does not test matte quality.

```sh
docker run --rm -v "$PWD:/project:ro" corridorkey-runpod:local sh -c '/opt/ckpod/env-*/bin/python -B /project/tests/media_smoke.py'
```

The stock option is available when you cannot use a custom registry. Run `python tools/pack.py`, put `volume/corridorkey.pyz` at the volume root, and pass `--stock` to the deployment helper. The stock image installs additional Python dependencies on each new Pod. The custom image already includes them. The `prefetch` worker command can populate the volume cache without processing footage.

The [workflow](.github/workflows/publish.yml) runs tests on main and pull requests. A version tag such as `v1.2.0` publishes a Linux amd64 image and updates the `latest` tag under the repository's GHCR namespace. Manual dispatch on a branch publishes `main`. Verify package visibility before anonymous use. Docker Hub is a separate mirror. With a public GHCR release and a signed-in Docker account, use [crane](https://github.com/google/go-containerregistry/tree/main/cmd/crane) to copy a version and compare both digests.

```sh
crane copy --no-clobber ghcr.io/bitshard/corridorkey-runpod:1.2.0 ggkieran/corridorkey-runpod:1.2.0
crane digest ghcr.io/bitshard/corridorkey-runpod:1.2.0
crane digest ggkieran/corridorkey-runpod:1.2.0
```

Forks should change the image reference in `runpod-template.json` to their own registry. Keep API keys, registry credentials, models and customer footage out of the build context and repository.
