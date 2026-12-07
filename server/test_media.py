import os
import tempfile
import unittest
import wave

from media import PRESETS, generate_sound


class SoundGenerationTests(unittest.TestCase):
    def test_all_presets_create_valid_nonempty_wav(self):
        with tempfile.TemporaryDirectory() as output:
            for preset in PRESETS:
                path = generate_sound(preset, output)
                self.assertTrue(os.path.getsize(path) > 44)
                with wave.open(path, "rb") as wav:
                    self.assertEqual(wav.getnchannels(), 1)
                    self.assertEqual(wav.getsampwidth(), 2)
                    self.assertGreater(wav.getnframes(), 0)

    def test_unknown_preset_is_rejected(self):
        with tempfile.TemporaryDirectory() as output:
            with self.assertRaises(ValueError):
                generate_sound("unknown", output)


if __name__ == "__main__":
    unittest.main()
