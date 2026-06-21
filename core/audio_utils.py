"""系统音频捕获与音量控制"""

from __future__ import annotations

import logging
import threading
import numpy as np
from typing import Optional, Callable

logger = logging.getLogger(__name__)

SAMPLE_RATE = 44100
CHANNELS = 2
DTYPE = np.int16


def list_speakers() -> list[dict]:
    """列出所有可用的音频输出设备（支持 loopback 录制）"""
    try:
        import soundcard as sc
        speakers = sc.all_speakers()
        default = sc.default_speaker()
        result = []
        for s in speakers:
            result.append({
                "name": s.name,
                "id": s.id,
                "is_default": s.id == default.id,
            })
        return result
    except Exception as e:
        logger.error("枚举音频设备失败: %s", e)
        return []


class AudioLoopbackCapture:
    """通过 WASAPI loopback 捕获系统音频输出。
    使用 soundcard 的 get_microphone(include_loopback=True) 获取环回设备。"""

    def __init__(self, speaker_id: str = "", sample_rate: int = SAMPLE_RATE):
        self._speaker_id = speaker_id
        self._sample_rate = sample_rate
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._on_data: Optional[Callable[[bytes], None]] = None

    def start(self, on_data: Callable[[bytes], None]):
        if self._running:
            return
        self._on_data = on_data
        self._running = True
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None

    def _capture_loop(self):
        try:
            import soundcard as sc

            if self._speaker_id:
                speaker = sc.get_speaker(self._speaker_id)
            else:
                speaker = sc.default_speaker()

            loopback_mic = sc.get_microphone(speaker.id, include_loopback=True)
            logger.info(
                "Audio loopback: %s -> %s (rate=%d)",
                speaker.name, loopback_mic.name, self._sample_rate,
            )

            block_frames = int(self._sample_rate * 0.02)  # 20ms blocks

            with loopback_mic.recorder(
                samplerate=self._sample_rate,
                channels=CHANNELS,
                blocksize=block_frames,
            ) as recorder:
                while self._running:
                    data = recorder.record(numframes=block_frames)
                    pcm = (data * 32767).clip(-32768, 32767).astype(DTYPE).tobytes()
                    if self._on_data:
                        self._on_data(pcm)
        except Exception as e:
            logger.error("Audio capture error: %s", e)


def mute_system_audio():
    """静音系统默认音频输出"""
    try:
        from pycaw.pycaw import AudioUtilities
        device = AudioUtilities.GetSpeakers()
        volume = device.EndpointVolume
        volume.SetMute(1, None)
        logger.info("System audio muted")
    except Exception as e:
        logger.warning("Mute failed: %s", e)


def unmute_system_audio():
    """取消静音系统默认音频输出"""
    try:
        from pycaw.pycaw import AudioUtilities
        device = AudioUtilities.GetSpeakers()
        volume = device.EndpointVolume
        volume.SetMute(0, None)
        logger.info("System audio unmuted")
    except Exception as e:
        logger.warning("Unmute failed: %s", e)
