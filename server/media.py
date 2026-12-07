"""Simple, deterministic, offline WAV sound-effect synthesis using the stdlib."""
import math
import os
import random
import struct
import wave

PRESETS = {
    "coin": (0.32, 880, 1320, "sine", 0.02),
    "laser": (0.42, 950, 120, "square", 0.05),
    "jump": (0.38, 220, 720, "sine", 0.03),
    "impact": (0.48, 150, 45, "noise", 0.24),
    "whoosh": (0.62, 520, 90, "noise", 0.18),
    "success": (0.52, 520, 880, "sine", 0.02),
}


def generate_sound(preset, output_dir, sample_rate=22050):
    """Create a short synthesized mono WAV. No model, network, or paid API required."""
    if preset not in PRESETS:
        raise ValueError(f"Unknown sound preset: {preset}")
    duration, start_hz, end_hz, shape, noise_amount = PRESETS[preset]
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, f"safora_{preset}.wav")
    count = int(duration * sample_rate)
    rng = random.Random(preset)
    with wave.open(path, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        frames = bytearray()
        phase = 0.0
        for i in range(count):
            t = i / sample_rate
            progress = i / max(1, count - 1)
            freq = start_hz + (end_hz - start_hz) * progress
            phase += 2.0 * math.pi * freq / sample_rate
            if shape == "square":
                tone = 1.0 if math.sin(phase) >= 0 else -1.0
            elif shape == "noise":
                tone = math.sin(phase) * 0.25
            else:
                tone = math.sin(phase)
            attack = min(1.0, t / 0.012)
            release = min(1.0, max(0.0, (duration - t) / 0.075))
            envelope = attack * release * math.exp(-t * (2.1 if preset in ("coin", "success") else 1.2))
            sample = (tone * (1.0 - noise_amount) + (rng.random() * 2 - 1) * noise_amount)
            value = max(-1.0, min(1.0, sample * envelope * 0.72))
            frames.extend(struct.pack("<h", int(value * 32767)))
        out.writeframes(frames)
    return path
