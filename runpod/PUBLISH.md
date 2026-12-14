# Publish a public Runpod Pod template

The original [Runpod listing](https://console.runpod.io/hub/template/yc7fdfvc6u) is already public. To run it, open [Configure Pod](https://console.runpod.io/deploy?template=yc7fdfvc6u&type=gpu). Follow the steps below only to publish your own version. Replace the original image name, repository links and template ID in your fork.

The [public JSON definition](../runpod-template.json) is a complete Runpod REST v2 template request. Use the console or the API once. Creating a template does not start a GPU Pod. Never include a personal network volume, registry login, access token, API key or customer file in the listing.

## Console fields

Go to [Runpod templates](https://console.runpod.io/user/templates), choose **New template**, and use these values. Open the **GPU compatibility** tab to set the hardware preferences. Then open **README** and replace the sample Markdown with the contents of [LISTING.md](LISTING.md). Review the preview before choosing **Create**. Runpod may require a funded account to create a template.

| Field | Value |
| --- | --- |
| Template name | CorridorKey 2.0 - Batch Green Screen Keying |
| Type | Pod |
| Compute | NVIDIA GPU |
| Visibility | Public |
| Container image | `ggkieran/corridorkey-runpod:1.2.0` |
| Registry credentials | None |
| Container disk | 80 GB |
| Volume disk | 0 GB or omit the local disk when offered |
| Volume mount path | `/workspace` |
| Container start command | Leave blank. The image starts the worker automatically. |
| HTTP ports and TCP ports | Leave both empty |
| SSH and Jupyter | Off |
| Recommended GPUs | RTX 4090, RTX 5090, A40 |
| Incompatible GPUs | V100 SXM2 and any other pre-Ampere GPUs |
| Allowed CUDA versions | 12.8, 12.9, 13.0, 13.1, 13.2, 13.3, 13.4 |
| Minimum VRAM | 4 GB. Prefer 24 GB or more for substantial footage. |
| Minimum system RAM | 16 GB |
| Category or tags, if available | Video, VFX, matting, green screen, blue screen |
| Source | https://github.com/BitShard/corridorkey-runpod |

The exact start command, if the form requires one, is `python -I -u /opt/ckpod/volume/corridorkey.pyz run`. This is already the image CMD. You can substitute the GHCR mirror `ghcr.io/bitshard/corridorkey-runpod:1.2.0` in the image field.

### Environment variables

| Key | Public default |
| --- | --- |
| `CK_ROOT` | `/workspace` |
| `CK_WORKER_MODE` | `watch` |
| `CK_WORKER_INPUT_DIR` | `input` |
| `CK_WORKER_OUTPUT_DIR` | `output` |
| `CK_HINTS_MISSING` | `native` |
| `CK_ANIMATION_ENABLED` | `false` |
| `CK_KEY_OUTPUTS` | `cutout,checker` |
| `CK_KEY_DESPILL_STRENGTH` | `0.67` |
| `CK_KEY_OUTPUT_FORMAT` | `video` |

Keep the remaining controls in [corridorkey.toml](../volume/corridorkey.toml). The defaults support automatic keying without a settings file. The public listing must explain that the Pod stays running in watch mode. A one-batch deployment needs a matching Never restart policy. Runpod sets that policy on each Pod, separately from the public template.

For the console's **Raw editor**, paste this block and click **Update Variables**.

```dotenv
CK_ROOT=/workspace
CK_WORKER_MODE=watch
CK_WORKER_INPUT_DIR=input
CK_WORKER_OUTPUT_DIR=output
CK_HINTS_MISSING=native
CK_ANIMATION_ENABLED=false
CK_KEY_OUTPUTS=cutout,checker
CK_KEY_DESPILL_STRENGTH=0.67
CK_KEY_OUTPUT_FORMAT=video
```

## API route

Run from the repository root with Python 3.11 or newer. Preview first.

```sh
python tools/runpod.py publish
```

Set `RUNPOD_API_KEY` in your local shell using a key with `templates:write`. Keep the key off the Pod. To create one public template, run the following once.

```sh
python tools/runpod.py publish --apply
```

The helper submits `POST https://api.runpod.io/v2/templates` with `public=true` and `serverless=false`. The API accepts runtime fields and a CUDA allowlist. Use the console to add the README, GPU recommendations, exclusions and memory preferences. For a private test copy use `python tools/runpod.py template --apply`. If an API request times out, check the Templates page before retrying to avoid a duplicate.

## Share and verify

Use **More options → Copy share link** to get your listing. Its **Configure Pod** button leads to the deployment form. The helper also prints candidate links from the returned template ID. Confirm that the links open the right listing and configuration before sharing.

```md
[![Deploy on Runpod](runpod/deploy.svg)](https://console.runpod.io/deploy?template=TEMPLATE_ID&type=gpu)
[Runpod listing](https://console.runpod.io/hub/template/TEMPLATE_ID)
```

Users choose their own **network volume, location, GPU and billing options**. A shared template cannot include a network volume ID. Opening the link should leave the final paid deployment decision to the user. After publishing, verify the template from a different session, then test with a short clip and check the resulting files before a large production batch.

If the Public option is missing, check the publishing account. Runpod restricts public templates for organization accounts. Use an eligible account under your own control.

## Update without breaking existing users

Publish a new immutable image version, verify its anonymous pull, then update the existing template's image tag in place. Preserve its ID so existing deployment links still work. Keep the prior image tag available for rollback. No model weights, input paths or API keys belong in the public definition.

[Template settings](https://docs.runpod.io/pods/templates/manage-templates) · [Public and private visibility](https://www.runpod.io/blog/public-vs-private-template-settings) · [Create template schema](https://docs.runpod.io/api-reference-v2/templates/create-a-template) · [Pod lifecycle](https://docs.runpod.io/pods/pod-lifecycle)
