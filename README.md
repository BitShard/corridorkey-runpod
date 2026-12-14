# CorridorKey 2.0 for Runpod

[![Deploy on Runpod](runpod/deploy.svg)](https://console.runpod.io/deploy?template=yc7fdfvc6u&type=gpu)

Run a whole folder of green-screen or blue-screen shots on a single NVIDIA GPU. The worker finds clips and frame sequences recursively, selects available mattes, and writes versioned results back to your network volume. It keeps the model loaded between shots.

[Runpod listing](https://console.runpod.io/hub/template/yc7fdfvc6u) · [Settings file](volume/corridorkey.toml) · [Operations guide](GUIDE.md) · [Publish a fork](runpod/PUBLISH.md) · [License](LICENSE)

## Deploy from a public Runpod template

1. Put a clip such as `input/reel-01/host.mov` on your [network volume](https://docs.runpod.io/storage/network-volumes). A settings file and guidance matte are optional.
2. Click [Deploy on Runpod](https://console.runpod.io/deploy?template=yc7fdfvc6u&type=gpu). This opens the configuration page with **CorridorKey 2.0 - Batch Green Screen Keying** selected. Opening the link does not start a Pod.
3. Attach your network volume at `/workspace` and choose one compatible NVIDIA GPU. Review the hourly price before deploying. There is no web UI, notebook or API key to configure.
4. Follow the container log and open `output/status.json` on the volume. Allow about 6 GB for the model cache on first use, plus room for renders.
5. **Stop the Pod when your work is done.** The template keeps watching for uploads and bills while idle. Use a scheduled stop as a backstop.

### What to open

| Default file | Use |
| --- | --- |
| `*_cutout.mov` | ProRes 4444 with straight alpha. Import this master into your editor and place it over a background. |
| `*_checker_comp_despill067.mp4` | Preview over a baked-in checkerboard. Open this in VLC to review edges. |

Both outputs apply green despill at `0.67`. The master can be large. To add a smaller transparent VP9 WebM, set `webm = true` under `[video]` in the [settings file](volume/corridorkey.toml). See [edge checks and upgrades](GUIDE.md#edges-and-transparency) for a short test and settings for older Pods.

### Illustrated footage and sparkles

For animation, save the [complete animation preset](https://raw.githubusercontent.com/BitShard/corridorkey-runpod/v1.2.0/presets/animation/corridorkey.toml) as `/workspace/corridorkey.toml`. It enables all five video outputs, including VP9 with alpha at CRF 12. The extra outputs take more CPU time and storage. For one shot, copy just its `[animation]` section into a shot folder to keep your current output selection.

The preset reduces pale rims on dark lines, adjusts isolated bright particles and smooths small opacity changes at stable edges. It leaves the raw foreground pass intact. The standard template keeps these adjustments off until you enable them. See [preset controls and limitations](GUIDE.md#animation-preset).

## Run a single batch from the command line

1. Create a [Runpod network volume](https://docs.runpod.io/storage/network-volumes). Put your shots in `input/` at the volume root. Optionally copy [corridorkey.toml](volume/corridorkey.toml) beside it.
2. Download this repository or clone it. Run the following from its root with Python 3.11 or newer, replacing `VOLUME_ID` with your volume ID.
3. Review the printed request. To start a **billable GPU Pod**, set `RUNPOD_API_KEY` locally with the `pods:write` scope and add `--apply` to the command. The key stays on your computer.

```sh
python tools/runpod.py batch --volume VOLUME_ID --gpu "NVIDIA GeForce RTX 4090" --hours 4
```

This takes one snapshot of finished uploads, processes the batch and requests that Runpod **stop the Pod when the worker exits**, even on failure. The optional four-hour time limit can interrupt a long render. Adjust it to your footage. Check the Pod status in Runpod after completion. Network storage remains billable.

## Watch a folder

Use `watch` in place of `batch` to pick up new files and settings changes. These are the public template's runtime settings.

| Setting | Value |
| --- | --- |
| Docker Hub image | `ggkieran/corridorkey-runpod:1.2.0` |
| GHCR image | `ghcr.io/bitshard/corridorkey-runpod:1.2.0` |
| Container disk | 80 GB to start, more for long shots |
| Container start command | Leave blank to use the image default |
| Ports, SSH, Jupyter | None required |
| GPU | One Ampere or newer NVIDIA device with a CUDA 12.8 compatible host |
| Network volume | Attach at deployment and mount at `/workspace` |

The [template API](https://docs.runpod.io/api-reference-v2/templates/create-a-template) stores container settings. The [Pod API](https://docs.runpod.io/api-reference-v2/pods/create-a-pod) attaches the volume and sets lifecycle controls. Run `python tools/runpod.py publish` to preview the public definition or `python tools/runpod.py template` for a private copy. The [publisher guide](runpod/PUBLISH.md) includes console instructions, a ready-to-paste description and a deployment link example.

**Watch mode keeps billing while idle.** Stop the Pod when finished or set a stop time. For a console batch, set `CK_WORKER_MODE=once` and set the [restart policy](https://docs.runpod.io/pods/pod-lifecycle) to **Never**. The deployment helper sets that policy for you.

## Organize footage

```text
/workspace/
├── corridorkey.toml
├── input/
│   ├── reel-01/
│   │   ├── host.mov
│   │   ├── host_AlphaHint.mp4
│   │   ├── walk.mp4
│   │   ├── walkFrameHint.png
│   │   └── wide.mov
│   └── reel-02/
│       ├── corridorkey.toml
│       ├── Input/
│       │   ├── plate.0001.exr
│       │   └── plate.0002.exr
│       └── AlphaHint/
│           ├── matte.0001.png
│           └── matte.0002.png
├── hints/                 optional mirrored matte tree
├── output/                created by the worker
└── .corridorkey/          reusable source and model cache
```

Here `host` uses a video matte, `walk` uses a first-frame matte, `wide` keys automatically, and `reel-02` uses aligned frame sequences. A white matte selects foreground. Use constant-rate video and grayscale full mattes at the source frame rate. A first-frame image may also carry the matte in its alpha channel.

You can also pair `input/vid1/Input.mp4` with `input/vid1/AlphaHint/input.mp4`. The filenames match case-insensitively by stem. Use only one matching matte video per shot.

One folder of EXR, PNG, JPG or JPEG images represents one sequence, in filename order. Zero-pad frame numbers. Keep unrelated stills in separate folders. Video formats include MOV, MP4, MKV, MXF, WebM and AVI when the bundled OpenCV decoder supports the codec. Output contains no audio.

### Choose how to handle missing mattes

| Value of `[hints] missing` | Behavior |
| --- | --- |
| `"native"` (default) | CorridorKey chooses the subject and predicts alpha and foreground in one pass. |
| `"generate_first"` | Make a first-frame alpha EXR automatically, then use it as a starting hint. |
| `"generate_full"` | Render an entire alpha EXR sequence, then key again using it as frame-by-frame guidance. |
| `"require"` | Report missing guidance and keep processing other shots. |

Both generation modes use CorridorKey itself. A second pass takes extra time and can reinforce an incorrect subject choice. For crowded scenes, try a supplied first-frame hint. See [matte matching](GUIDE.md#matte-matching) for accepted names and priorities.

## Configure a shot

The [annotated TOML file](volume/corridorkey.toml) lists every setting. Uncomment only the values you want to change. A local `corridorkey.toml` inside an input folder applies to all its descendants. Options are merged individually, with the nearest folder taking priority over the volume file, then environment variables, then built-in defaults. Only the root file can set `[worker]`.

For scene-linear plates, save the following in `input/reel-02/corridorkey.toml`.

```toml
[key]
outputs = ["alpha", "cutout"]
output_format = "exr"
frame_dir_linear = true
frame_dir_fps = 24.0
exr_dtype = "half"
despill_strength = 0.65
```

This example saves a matte and straight RGBA EXRs. For HDR use linear EXR inputs, `frame_dir_linear = true` and `output_format = "exr"`. Convert camera log or managed color sources upstream. Set `webm = false` under `[video]` if you enabled it globally.

## Find your results

Open `output/status.json` for the queue summary or follow the Runpod container log. For `input/reel-01/host.mov`, open `output/reel-01/host.mov/latest.json` to find the selected version. A sequence uses `@frames` in place of the movie filename. Each completed version includes a manifest with the original input path, matte choice, settings, frame count and output filenames. The next batch skips intact versions automatically.

## License and credits

Independent automation for [CorridorKey 2.0](https://github.com/nikopueringer/CorridorKey2.0) by Corridor Digital, Zachary Harris and Niko Pueringer. This project uses the [Corridor Key Licence 2.0](LICENSE). The worker downloads the original engine and [weights](https://huggingface.co/nikopueringer/CorridorKey2.0) at runtime. Neither is bundled in this repository or image.

Read the license before use, including restrictions on resale, paid inference services, commercial integration, public derivatives and large organizations. The [third-party notices](https://github.com/nikopueringer/CorridorKey2.0/blob/485f5e9ab759ead6138cc990776184b59d6ea971/THIRD_PARTY_NOTICES.md) describe NVIDIA C-RADIO, Microsoft MoGe and Google DeepMind RVM and their respective terms.
