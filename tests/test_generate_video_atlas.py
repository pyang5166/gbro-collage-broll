import importlib.util
from pathlib import Path
import unittest
from unittest import mock


SCRIPT = Path(__file__).parents[1] / "scripts" / "generate_video_atlas.py"
SPEC = importlib.util.spec_from_file_location("generate_video_atlas", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class GenerateVideoAtlasTests(unittest.TestCase):
    def test_build_payload_matches_atlas_image_to_video_contract(self):
        payload = MODULE.build_payload(
            model=MODULE.DEFAULT_MODEL,
            prompt="assemble the collage",
            image_url="https://example.com/frame.png",
            duration=5,
            aspect_ratio="9:16",
            resolution="720p",
        )

        self.assertEqual(
            payload,
            {
                "model": "google/gemini-omni-flash/image-to-video",
                "prompt": "assemble the collage",
                "image": "https://example.com/frame.png",
                "duration": 5,
                "aspect_ratio": "9:16",
                "resolution": "720p",
            },
        )

    @mock.patch.object(MODULE, "post_once")
    def test_submit_video_posts_once_and_returns_prediction_id(self, post_once):
        post_once.return_value = {"data": {"id": "prediction-123"}}

        prediction_id = MODULE.submit_video({"model": MODULE.DEFAULT_MODEL}, "key")

        self.assertEqual(prediction_id, "prediction-123")
        post_once.assert_called_once_with(
            "/model/generateVideo", {"model": MODULE.DEFAULT_MODEL}, "key"
        )


if __name__ == "__main__":
    unittest.main()
