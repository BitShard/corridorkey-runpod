# CorridorKey 2.0 · Batch green and blue screen keying

Turn a network volume of video clips and frame sequences into foregrounds and alpha mattes. The worker finds shots in nested folders, uses supplied mattes when present and keys the rest automatically. No notebook or terminal setup is required.

**Before you deploy** · Attach your own network volume at `/workspace`. Choose one NVIDIA GPU, Ampere or newer, with a CUDA 12.8 compatible host. An RTX 4090 is a good starting point. Use one worker per volume.

## Start with one short clip

1. Put footage in `input/` at the root of your volume. For example, upload `input/reel01/host.mov`.
2. Optionally add `host_AlphaHint.mp4` for full guidance or `hostFrameHint.png` for first-frame guidance. White selects the foreground. Without a matte, CorridorKey chooses the subject.
3. Deploy the Pod. The first shot downloads the official engine and about 5 GB of models to your volume. Watch the container logs or open `output/status.json`.
4. Open `output/reel01/host.mov/latest.json` and use the version folder it names. Completed shots are skipped when you restart.

**Stop your Pod when finished.** This template watches for new uploads and continues to incur GPU charges while idle. Set a stop time in Runpod for a spending limit. There is no browser UI or exposed service.

## Choose your outputs

The default is separate alpha and foreground MP4s, without audio. For a transparent ProRes 4444 movie, set `CK_KEY_OUTPUTS` to `alpha,cutout`. For linear RGBA EXRs choose `cutout` and set `CK_KEY_OUTPUT_FORMAT` to `exr`.

[Download the optional settings file](https://raw.githubusercontent.com/BitShard/corridorkey-runpod/main/volume/corridorkey.toml) and save it as `/workspace/corridorkey.toml`. Uncommented values override template variables. Place a second file in a shot folder for local adjustments. For large or delayed uploads, use ready markers or rename a hidden staging folder after upload.

[Source and setup](https://github.com/BitShard/corridorkey-runpod) · [Matte naming and recovery](https://github.com/BitShard/corridorkey-runpod/blob/main/GUIDE.md) · [Report an issue](https://github.com/BitShard/corridorkey-runpod/issues)

Community template for [CorridorKey 2.0](https://github.com/nikopueringer/CorridorKey2.0) by Corridor Digital. Review the [license](https://github.com/nikopueringer/CorridorKey2.0/blob/master/LICENSE) before use. The engine and model weights are fetched at runtime from their publishers.
