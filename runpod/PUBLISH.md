# Publish a public Runpod Pod template

The [public JSON definition](../runpod-template.json) is a complete Runpod REST v2 template request. Use the console or the API once. Creating a template does not start a GPU Pod. Never include a personal network volume, registry login, access token, API key or customer file in the listing.

## Console fields

Go to [Runpod templates](https://console.runpod.io/user/templates), choose **New Template**, and use these values. If your account offers a description or README field, paste the contents of [LISTING.md](LISTING.md).

| Field | Value |
| --- | --- |
| Template name | CorridorKey 2.0 \| Batch Green Screen Keying |
| Type | Pod |
| Compute | NVIDIA GPU |
| Visibility | Public |
| Container image | `ggkieran/corridorkey-runpod:1.0.0` |
| Registry credentials | None |
| Container disk | 80 GB |
| Volume disk | 0 GB or omit the local disk when offered |
| Volume mount path | `/workspace` |
| Container start command | Leave blank. The image starts the worker automatically. |
| HTTP ports and TCP ports | Leave both empty |
| SSH and Jupyter | Off |
| CUDA | Recommend 12.8 or newer in the deployment instructions |
| Category or tags, if available | Video, VFX, matting, green screen, blue screen |
| Source | https://github.com/BitShard/corridorkey-runpod |

The exact start command, if the form requires one, is `python -I -u /opt/ckpod/volume/corridorkey.pyz run`. This is already the image CMD. You can substitute the GHCR mirror `ghcr.io/bitshard/corridorkey-runpod:1.0.0` in the image field.

### Environment variables

| Key | Public default |
| --- | --- |
| `CK_ROOT` | `/workspace` |
| `CK_WORKER_MODE` | `watch` |
| `CK_WORKER_INPUT_DIR` | `input` |
| `CK_WORKER_OUTPUT_DIR` | `output` |
| `CK_HINTS_MISSING` | `native` |
| `CK_KEY_OUTPUTS` | `alpha,fg` |
| `CK_KEY_OUTPUT_FORMAT` | `video` |

Keep the remaining controls in [corridorkey.toml](../volume/corridorkey.toml). The defaults support automatic keying without a settings file. The public listing must explain that the Pod stays running in watch mode. A one-batch deployment needs a matching Never restart policy. Runpod sets that policy on each Pod, separately from the public template.

## API route

Run from the repository root with Python 3.11 or newer. Preview first.

```sh
python tools/runpod.py publish
```

Set `RUNPOD_API_KEY` in your local shell using a key with `templates:write`. Keep the key off the Pod. To create one public template, run the following once.

```sh
python tools/runpod.py publish --apply
```

The helper submits `POST https://api.runpod.io/v2/templates` with `public=true` and `serverless=false`. The API accepts the runtime fields only. Add any optional listing copy in the console. For a private test copy use `python tools/runpod.py template --apply`. If an API request times out, check the Templates page before retrying to avoid a duplicate.

## Share and verify

Use the link from Runpod's Share control when available. The helper also prints a candidate link from the returned template ID. Confirm it opens the deployment form with the correct image and settings before sharing it.

```md
[Deploy on Runpod](https://console.runpod.io/deploy?template=TEMPLATE_ID)
```

Users choose their own **network volume, location, GPU and billing options**. A shared template cannot include a network volume ID. Opening the link should leave the final paid deployment decision to the user. After publishing, verify the template from a different session, then test with a short clip and check the resulting files before a large production batch.

If the Public option is missing, check the publishing account. Runpod restricts public templates for organization accounts. Use an eligible account under your own control.

## Update without breaking existing users

Publish a new immutable image version, verify its anonymous pull, then update the existing template's image tag in place. Preserve its ID so existing deployment links still work. Keep the prior image tag available for rollback. No model weights, input paths or API keys belong in the public definition.

[Template settings](https://docs.runpod.io/pods/templates/manage-templates) · [Public and private visibility](https://www.runpod.io/blog/public-vs-private-template-settings) · [Create template schema](https://docs.runpod.io/api-reference-v2/templates/create-a-template) · [Pod lifecycle](https://docs.runpod.io/pods/pod-lifecycle)
