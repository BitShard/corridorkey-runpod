"""Preview or submit one Runpod REST v2 request. Never passes credentials to the Pod."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request


def payload(args):
    template = json.loads((Path(__file__).resolve().parents[1] / "runpod-template.json").read_text())
    if args.stock:
        template["image"] = "pytorch/pytorch:2.9.1-cuda12.8-cudnn9-runtime"
        template["cmd"][3] = "/workspace/corridorkey.pyz"
    if args.image:
        template["image"] = args.image
    if args.action in ("template", "publish"):
        template["public"] = args.action == "publish"
        return "templates", template
    if not args.volume:
        raise ValueError("Provide --volume with the existing network volume ID")
    pod = {k: v for k, v in template.items()
           if k not in ("category", "serverless", "public", "allowedCudaVersions")}
    pod.update(name="corridorkey-" + args.action, cloud="SECURE",
               gpu=dict(id=args.gpu, count=1, minCudaVersion="12.8"),
               mounts=dict(network=[dict(volumeId=args.volume, path="/workspace")]),
               restarts=dict(policy="NEVER", terminateOnExit=False))
    if args.action == "batch":
        pod["cmd"].append("--once")
        pod["env"]["CK_WORKER_MODE"] = "once"
    if args.hours is not None:
        if not 0 < args.hours <= 720:
            raise ValueError("Use a positive time limit of up to 720 hours")
        end = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=args.hours)
        pod["stopAt"] = end.isoformat(timespec="seconds")
    return "pods", pod


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=["publish", "template", "batch", "watch"],
                    help="publish creates a public template, template creates a private one")
    images = ap.add_mutually_exclusive_group()
    images.add_argument("--image", help="Custom worker tag or digest")
    images.add_argument("--stock", action="store_true", help="Use a stock image and /workspace/corridorkey.pyz")
    ap.add_argument("--volume", help="Runpod network volume ID (batch or watch)")
    ap.add_argument("--gpu", default="NVIDIA GeForce RTX 4090")
    ap.add_argument("--hours", type=float, help="Also ask Runpod to stop the Pod after this many hours")
    ap.add_argument("--apply", action="store_true", help="Submit request. Starting a Pod incurs charges.")
    args = ap.parse_args()
    if args.action in ("template", "publish") and (args.hours is not None or args.volume):
        ap.error("Attach a volume and set lifecycle limits when deploying a Pod")
    if args.action == "publish" and args.stock:
        ap.error("The public template uses the packaged worker. Omit --stock.")
    try:
        endpoint, body = payload(args)
    except ValueError as exc:
        ap.error(str(exc))
    url = "https://api.runpod.io/v2/" + endpoint
    if not args.apply:
        print(f"Preview only. POST {url}", file=sys.stderr)
        print(json.dumps(body, indent=2))
        return
    token = os.environ.get("RUNPOD_API_KEY")
    if not token:
        ap.error("Set RUNPOD_API_KEY on this computer")
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Runpod HTTP {exc.code}: {exc.read(1500).decode(errors='replace')}")
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Request outcome unknown. Check your console before retrying. {exc}")
    print(f"Created {endpoint[:-1]} {result.get('id', '')}. Check the Runpod console.")
    if args.action == "publish" and result.get("public") is True and result.get("id"):
        url = "https://console.runpod.io/deploy?template=" + result["id"] + "&type=gpu"
        print("Open and verify both public links before sharing.")
        print("https://console.runpod.io/hub/template/" + result["id"])
        print(f"[![Deploy on Runpod](runpod/deploy.svg)]({url})")


if __name__ == "__main__":
    main()
