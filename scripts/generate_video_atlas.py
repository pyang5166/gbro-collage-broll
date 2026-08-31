#!/usr/bin/env python3
"""Generate one collage clip through Atlas Cloud without resubmitting jobs."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.error
import urllib.request


API_BASE = "https://api.atlascloud.ai/api/v1"
DEFAULT_MODEL = "google/gemini-omni-flash/image-to-video"
USER_AGENT = "gbro-collage-broll/atlas-cloud"


class AtlasCloudError(RuntimeError):
    pass


def api_key() -> str:
    key = os.environ.get("ATLASCLOUD_API_KEY", "")
    if not key:
        raise AtlasCloudError(
            "ATLASCLOUD_API_KEY is not set. Create a key at "
            "https://www.atlascloud.ai/console/api-keys"
        )
    return key


def headers(key: str, json_body: bool = True) -> dict[str, str]:
    result = {
        "Authorization": f"Bearer {key}",
        "User-Agent": USER_AGENT,
    }
    if json_body:
        result["Content-Type"] = "application/json"
    return result


def post_once(path: str, payload: dict, key: str, timeout: int = 60) -> dict:
    request = urllib.request.Request(
        API_BASE + path,
        data=json.dumps(payload).encode(),
        headers=headers(key),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace")
        raise AtlasCloudError(f"POST {path} -> {error.code}: {body[:400]}") from error


def get_json(path: str, key: str, timeout: int = 60, retries: int = 3) -> dict:
    last_error = None
    for attempt in range(retries):
        request = urllib.request.Request(
            API_BASE + path,
            headers=headers(key, json_body=False),
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            body = error.read().decode(errors="replace")
            try:
                return json.loads(body)
            except ValueError:
                last_error = AtlasCloudError(
                    f"GET {path} -> {error.code}: {body[:400]}"
                )
                break
        except (urllib.error.URLError, TimeoutError) as error:
            last_error = error
            if attempt + 1 < retries:
                time.sleep(2**attempt)
    raise AtlasCloudError(f"GET {path} failed after {retries} attempts: {last_error}")


def upload_image(path: str, key: str) -> str:
    result = subprocess.run(
        [
            "/usr/bin/curl",
            "-sS",
            "-X",
            "POST",
            f"{API_BASE}/model/uploadMedia",
            "-H",
            f"Authorization: Bearer {key}",
            "-H",
            f"User-Agent: {USER_AGENT}",
            "-F",
            f"file=@{path}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(result.stdout).get("data", {})
    url = data.get("download_url") or data.get("url")
    if not url:
        raise AtlasCloudError(f"Upload did not return a URL: {result.stdout[:300]}")
    return url


def resolve_image(image: str, key: str) -> str:
    if image.startswith(("http://", "https://")):
        return image
    path = Path(image).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Image not found: {path}")
    return upload_image(str(path), key)


def build_payload(
    *,
    model: str,
    prompt: str,
    image_url: str,
    duration: int,
    aspect_ratio: str,
    resolution: str,
) -> dict:
    return {
        "model": model,
        "prompt": prompt,
        "image": image_url,
        "duration": duration,
        "aspect_ratio": aspect_ratio,
        "resolution": resolution,
    }


def submit_video(payload: dict, key: str) -> str:
    response = post_once("/model/generateVideo", payload, key)
    prediction_id = response.get("data", {}).get("id")
    if not prediction_id:
        raise AtlasCloudError(f"Generation did not return a prediction ID: {response}")
    return prediction_id


def poll_video(
    prediction_id: str,
    key: str,
    *,
    interval: int = 5,
    timeout: int = 900,
) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(interval)
        data = get_json(f"/model/prediction/{prediction_id}", key).get("data", {})
        status = data.get("status")
        if status in ("completed", "succeeded"):
            outputs = data.get("outputs") or data.get("output")
            if isinstance(outputs, str):
                return outputs
            if isinstance(outputs, list) and outputs:
                return outputs[0]
            raise AtlasCloudError(f"{prediction_id} completed without an output URL")
        if status == "failed":
            raise AtlasCloudError(
                f"{prediction_id} failed: {data.get('error') or data.get('error_message') or data}"
            )
    raise AtlasCloudError(f"{prediction_id} timed out after {timeout} seconds")


def download_video(url: str, output: str) -> None:
    destination = Path(output).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["/usr/bin/curl", "-sS", "-L", "-o", str(destination), url],
        check=True,
    )
    if not destination.is_file() or destination.stat().st_size == 0:
        raise AtlasCloudError(f"Download produced an empty file: {destination}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate one image-to-video clip through Atlas Cloud."
    )
    parser.add_argument("prompt")
    parser.add_argument("--image", required=True, help="Local image path or public URL")
    parser.add_argument("--output", default="media/output-atlas.mp4")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--duration", type=int, choices=range(3, 11), default=5)
    parser.add_argument("--aspect-ratio", choices=["16:9", "9:16"], default="9:16")
    parser.add_argument("--resolution", choices=["720p"], default="720p")
    parser.add_argument("--poll-interval", type=int, default=5)
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()

    key = api_key()
    image_url = resolve_image(args.image, key)
    payload = build_payload(
        model=args.model,
        prompt=args.prompt,
        image_url=image_url,
        duration=args.duration,
        aspect_ratio=args.aspect_ratio,
        resolution=args.resolution,
    )
    prediction_id = submit_video(payload, key)
    print(f"Submitted once: {prediction_id}", flush=True)
    output_url = poll_video(
        prediction_id,
        key,
        interval=args.poll_interval,
        timeout=args.timeout,
    )
    download_video(output_url, args.output)
    print(f"Video saved to: {Path(args.output).expanduser().resolve()}")


if __name__ == "__main__":
    main()
