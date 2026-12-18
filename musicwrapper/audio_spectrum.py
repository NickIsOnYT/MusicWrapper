"""Real-time audio spectrum capture for the fullscreen player visualizer.

On Windows, captures MusicWrapper's own audio output via WASAPI process
loopback (Windows 10 build 20348+ / Windows 11), falling back to standard
default-endpoint WASAPI loopback on older Windows versions.  Other platforms
keep the analyzer at rest with ``available()`` returning False.
"""
from __future__ import annotations

import array
import cmath
import ctypes
import logging
import math
import os
import threading
import time
from typing import Any

if os.name == "nt":
    from ctypes import wintypes
else:  # pragma: no cover - Windows API types are not available elsewhere
    wintypes = None  # type: ignore[assignment]

try:
    import numpy as np
except Exception:  # pragma: no cover - pure-Python FFT fallback below
    np = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

_FFT_SIZE = 2048
_MIN_FREQ = 42.0
_MAX_FREQ = 15000.0
_SILENCE_TIMEOUT = 0.14
_DEFAULT_SAMPLE_RATE = 48000

_AUDCLNT_SHAREMODE_SHARED = 0
_AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
_AUDCLNT_BUFFERFLAGS_SILENT = 0x00000002
_WAVE_FORMAT_PCM = 1
_WAVE_FORMAT_IEEE_FLOAT = 3
_WAVE_FORMAT_EXTENSIBLE = 0xFFFE
_VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback"
_AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
_PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0
_VT_BLOB = 65

_HANN_PY = [
    0.5 * (1.0 - math.cos(2.0 * math.pi * i / (_FFT_SIZE - 1)))
    for i in range(_FFT_SIZE)
]
_HANN_NP = np.hanning(_FFT_SIZE).astype(np.float32) if np is not None else None


def _pure_rfft_magnitudes(samples: list[float]) -> list[float]:
    """Compute single-sided FFT magnitudes for ``_FFT_SIZE`` real samples."""
    n = _FFT_SIZE
    buf = [complex(samples[i] * _HANN_PY[i], 0.0) for i in range(n)]
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            buf[i], buf[j] = buf[j], buf[i]
    size = 2
    while size <= n:
        half = size >> 1
        step = -2.0 * math.pi / size
        w_step = complex(math.cos(step), math.sin(step))
        for start in range(0, n, size):
            w = 1.0 + 0.0j
            for k in range(half):
                even = buf[start + k]
                odd = buf[start + k + half] * w
                buf[start + k] = even + odd
                buf[start + k + half] = even - odd
                w *= w_step
        size <<= 1
    scale = 2.0 / n
    return [abs(buf[k]) * scale for k in range(n // 2 + 1)]


def _compute_spectrum(samples: Any, sample_rate: int) -> list[float]:
    """Return single-sided normalized FFT magnitudes for ``_FFT_SIZE`` samples."""
    if np is not None and _HANN_NP is not None:
        arr = np.asarray(samples, dtype=np.float32)
        spec = np.abs(np.fft.rfft(arr * _HANN_NP)) * (2.0 / _FFT_SIZE)
        return spec.tolist()
    return _pure_rfft_magnitudes(list(samples))


def _build_band_table(
    count: int,
    sample_rate: int,
    min_freq: float = _MIN_FREQ,
    max_freq: float = _MAX_FREQ,
) -> list[tuple[int, int, float, float]]:
    """Precompute ``(lo_bin, hi_bin, center_bin, tilt)`` for log-spaced bars."""
    nyquist = max(2000.0, sample_rate * 0.48)
    f_max = max(300.0, min(float(max_freq), nyquist))
    bin_hz = sample_rate / _FFT_SIZE
    f_min = max(15.0, min(float(min_freq), f_max * 0.75))
    max_bin = _FFT_SIZE // 2
    ratio = f_max / f_min
    table: list[tuple[int, int, float, float]] = []
    for index in range(count):
        f_lo = f_min * (ratio ** (index / count))
        f_hi = f_min * (ratio ** ((index + 1) / count))
        f_mid = math.sqrt(f_lo * f_hi)
        lo_bin = max(1, min(max_bin, int(math.floor(f_lo / bin_hz))))
        hi_bin = max(lo_bin, min(max_bin, int(math.ceil(f_hi / bin_hz))))
        center_bin = max(1.0, min(float(max_bin), f_mid / bin_hz))
        tilt = max(0.75, min(2.8, (f_mid / 220.0) ** 0.32))
        table.append((lo_bin, hi_bin, center_bin, tilt))

    # Ensure every bar starts at a strictly higher bin than the previous one.
    # At low frequencies the log spacing can place multiple bars inside the
    # same 1-2 bin window, making them read identical values and appear flat.
    for i in range(1, len(table)):
        prev_lo, prev_hi, prev_center, prev_tilt = table[i - 1]
        lo, hi, center, tilt = table[i]
        if lo <= prev_lo:
            lo = prev_lo + 1
            hi = max(lo, hi)
            center = max(float(lo), center)
            table[i] = (lo, hi, center, tilt)

    return table


def available() -> bool:
    """True when live spectrum capture is supported on this platform."""
    return os.name == "nt"


def _wasapi_bindings() -> dict[str, Any] | None:
    """Lazily define WASAPI/COM structures and interfaces on Windows."""
    if os.name != "nt" or wintypes is None:
        return None
    import comtypes
    from comtypes import COMMETHOD, COMObject, GUID, HRESULT, IUnknown

    iid_audio_client = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
    iid_capture_client = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
    iid_mmdevice = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    iid_mmdevice_enum = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    clsid_mmdevice_enum = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    iid_async_op = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
    iid_completion = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
    iid_agile = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
    subtype_ieee_float = GUID("{00000003-0000-0010-8000-00AA00389B71}")
    subtype_pcm = GUID("{00000001-0000-0010-8000-00AA00389B71}")

    class WAVEFORMATEX(ctypes.Structure):
        _fields_ = [
            ("wFormatTag", wintypes.WORD),
            ("nChannels", wintypes.WORD),
            ("nSamplesPerSec", wintypes.DWORD),
            ("nAvgBytesPerSec", wintypes.DWORD),
            ("nBlockAlign", wintypes.WORD),
            ("wBitsPerSample", wintypes.WORD),
            ("cbSize", wintypes.WORD),
        ]

    class WAVEFORMATEXTENSIBLE(ctypes.Structure):
        _fields_ = [
            ("Format", WAVEFORMATEX),
            ("Samples", wintypes.WORD),
            ("dwChannelMask", wintypes.DWORD),
            ("SubFormat", GUID),
        ]

    class AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS(ctypes.Structure):
        _fields_ = [
            ("TargetProcessId", wintypes.DWORD),
            ("ProcessLoopbackMode", wintypes.DWORD),
        ]

    class AUDIOCLIENT_ACTIVATION_PARAMS(ctypes.Structure):
        _fields_ = [
            ("ActivationType", wintypes.DWORD),
            ("ProcessLoopbackParams", AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS),
        ]

    class BLOB(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.ULONG),
            ("pBlobData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
            ("wReserved2", wintypes.WORD),
            ("wReserved3", wintypes.WORD),
            ("blob", BLOB),
        ]

    class IAudioClient(IUnknown):
        _iid_ = iid_audio_client
        _methods_ = [
            COMMETHOD([], HRESULT, "Initialize",
                      (["in"], ctypes.c_int, "ShareMode"),
                      (["in"], wintypes.DWORD, "StreamFlags"),
                      (["in"], ctypes.c_int64, "hnsBufferDuration"),
                      (["in"], ctypes.c_int64, "hnsPeriodicity"),
                      (["in"], ctypes.POINTER(WAVEFORMATEX), "pFormat"),
                      (["in"], ctypes.POINTER(GUID), "AudioSessionGuid")),
            COMMETHOD([], HRESULT, "GetBufferSize",
                      (["out"], ctypes.POINTER(wintypes.UINT), "pNumBufferFrames")),
            COMMETHOD([], HRESULT, "GetStreamLatency",
                      (["out"], ctypes.POINTER(ctypes.c_int64), "phnsLatency")),
            COMMETHOD([], HRESULT, "GetCurrentPadding",
                      (["out"], ctypes.POINTER(wintypes.UINT), "pNumPaddingFrames")),
            COMMETHOD([], HRESULT, "IsFormatSupported",
                      (["in"], ctypes.c_int, "ShareMode"),
                      (["in"], ctypes.POINTER(WAVEFORMATEX), "pFormat"),
                      (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)), "ppClosestMatch")),
            COMMETHOD([], HRESULT, "GetMixFormat",
                      (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)), "ppDeviceFormat")),
            COMMETHOD([], HRESULT, "GetDevicePeriod",
                      (["out"], ctypes.POINTER(ctypes.c_int64), "phnsDefaultDevicePeriod"),
                      (["out"], ctypes.POINTER(ctypes.c_int64), "phnsMinimumDevicePeriod")),
            COMMETHOD([], HRESULT, "Start"),
            COMMETHOD([], HRESULT, "Stop"),
            COMMETHOD([], HRESULT, "Reset"),
            COMMETHOD([], HRESULT, "SetEventHandle",
                      (["in"], wintypes.HANDLE, "eventHandle")),
            COMMETHOD([], HRESULT, "GetService",
                      (["in"], ctypes.POINTER(GUID), "riid"),
                      (["out"], ctypes.POINTER(ctypes.c_void_p), "ppv")),
        ]

    class IAudioCaptureClient(IUnknown):
        _iid_ = iid_capture_client
        _methods_ = [
            COMMETHOD([], HRESULT, "GetBuffer",
                      (["out"], ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)), "ppData"),
                      (["out"], ctypes.POINTER(wintypes.UINT), "pNumFramesToRead"),
                      (["out"], ctypes.POINTER(wintypes.DWORD), "pdwFlags"),
                      (["out"], ctypes.POINTER(ctypes.c_uint64), "pu64DevicePosition"),
                      (["out"], ctypes.POINTER(ctypes.c_uint64), "pu64QPCPosition")),
            COMMETHOD([], HRESULT, "ReleaseBuffer",
                      (["in"], wintypes.UINT, "NumFramesRead")),
            COMMETHOD([], HRESULT, "GetNextPacketSize",
                      (["out"], ctypes.POINTER(wintypes.UINT), "pNumFramesInNextPacket")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = iid_mmdevice
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate",
                      (["in"], ctypes.POINTER(GUID), "iid"),
                      (["in"], wintypes.DWORD, "dwClsCtx"),
                      (["in"], ctypes.c_void_p, "pActivationParams"),
                      (["out"], ctypes.POINTER(ctypes.c_void_p), "ppInterface")),
            COMMETHOD([], HRESULT, "OpenPropertyStore",
                      (["in"], wintypes.DWORD, "stgmAccess"),
                      (["out"], ctypes.POINTER(ctypes.c_void_p), "ppProperties")),
            COMMETHOD([], HRESULT, "GetId",
                      (["out"], ctypes.POINTER(wintypes.LPWSTR), "ppstrId")),
            COMMETHOD([], HRESULT, "GetState",
                      (["out"], ctypes.POINTER(wintypes.DWORD), "pdwState")),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = iid_mmdevice_enum
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints",
                      (["in"], ctypes.c_int, "dataFlow"),
                      (["in"], wintypes.DWORD, "dwStateMask"),
                      (["out"], ctypes.POINTER(ctypes.c_void_p), "ppDevices")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint",
                      (["in"], ctypes.c_int, "dataFlow"),
                      (["in"], ctypes.c_int, "role"),
                      (["out"], ctypes.POINTER(ctypes.POINTER(IMMDevice)), "ppEndpoint")),
        ]

    class IActivateAudioInterfaceAsyncOperation(IUnknown):
        _iid_ = iid_async_op
        _methods_ = [
            COMMETHOD([], HRESULT, "GetActivateResult",
                      (["out"], ctypes.POINTER(HRESULT), "activateResult"),
                      (["out"], ctypes.POINTER(ctypes.POINTER(IUnknown)), "activatedInterface")),
        ]

    class IActivateAudioInterfaceCompletionHandler(IUnknown):
        _iid_ = iid_completion
        _methods_ = [
            COMMETHOD([], HRESULT, "ActivateCompleted",
                      (["in"], ctypes.POINTER(IActivateAudioInterfaceAsyncOperation), "activateOperation")),
        ]

    class IAgileObject(IUnknown):
        _iid_ = iid_agile
        _methods_ = []

    class CompletionHandler(COMObject):
        _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

        def __init__(self) -> None:
            super().__init__()
            self.done = threading.Event()
            self.client: Any = None
            self.hr: int | None = None

        def ActivateCompleted(self, operation: Any) -> int:
            try:
                hr, unk = operation.GetActivateResult()
                self.hr = int(hr)
                if unk:
                    self.client = unk.QueryInterface(IAudioClient)
            except Exception:
                self.client = None
            finally:
                self.done.set()
            return 0

    return {
        "comtypes": comtypes,
        "GUID": GUID,
        "HRESULT": HRESULT,
        "WAVEFORMATEX": WAVEFORMATEX,
        "WAVEFORMATEXTENSIBLE": WAVEFORMATEXTENSIBLE,
        "AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS": AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS,
        "AUDIOCLIENT_ACTIVATION_PARAMS": AUDIOCLIENT_ACTIVATION_PARAMS,
        "BLOB": BLOB,
        "PROPVARIANT": PROPVARIANT,
        "IAudioClient": IAudioClient,
        "IAudioCaptureClient": IAudioCaptureClient,
        "IMMDeviceEnumerator": IMMDeviceEnumerator,
        "IActivateAudioInterfaceAsyncOperation": IActivateAudioInterfaceAsyncOperation,
        "IActivateAudioInterfaceCompletionHandler": IActivateAudioInterfaceCompletionHandler,
        "CompletionHandler": CompletionHandler,
        "IID_IAudioClient": iid_audio_client,
        "IID_IAudioCaptureClient": iid_capture_client,
        "CLSID_MMDeviceEnumerator": clsid_mmdevice_enum,
        "SUBTYPE_IEEE_FLOAT": subtype_ieee_float,
        "SUBTYPE_PCM": subtype_pcm,
    }


def _decode_mono_frames(
    data_ptr: Any,
    frames: int,
    channels: int,
    bits_per_sample: int,
    is_float: bool,
) -> list[float]:
    """Convert interleaved PCM/float WASAPI frames to mono float samples in [-1, 1]."""
    total = frames * channels
    if total <= 0:
        return []
    if np is not None:
        if is_float and bits_per_sample == 32:
            arr = np.ctypeslib.as_array(
                ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_float)),
                shape=(frames, channels),
            )
            return arr.mean(axis=1).tolist()
        if not is_float and bits_per_sample == 16:
            arr = np.ctypeslib.as_array(
                ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_int16)),
                shape=(frames, channels),
            )
            return (arr.mean(axis=1) / 32768.0).tolist()
        if not is_float and bits_per_sample == 32:
            arr = np.ctypeslib.as_array(
                ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_int32)),
                shape=(frames, channels),
            )
            return (arr.mean(axis=1) / 2147483648.0).tolist()

    byte_count = total * (bits_per_sample // 8)
    raw = ctypes.string_at(data_ptr, byte_count)
    if is_float and bits_per_sample == 32:
        vals = array.array("f", raw)
        scale = 1.0
    elif not is_float and bits_per_sample == 16:
        vals = array.array("h", raw)
        scale = 1.0 / 32768.0
    elif not is_float and bits_per_sample == 32:
        vals = array.array("i", raw)
        scale = 1.0 / 2147483648.0
    else:
        return [0.0] * frames

    if channels == 1:
        return [v * scale for v in vals]
    inv_ch = scale / channels
    return [
        sum(vals[i : i + channels]) * inv_ch
        for i in range(0, len(vals), channels)
    ]


class AudioSpectrumAnalyzer:
    """Captures MusicWrapper's playback audio and computes log-spaced FFT bands."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._samples: list[float] = [0.0] * _FFT_SIZE
        self._sample_rate = _DEFAULT_SAMPLE_RATE
        self._last_packet = 0.0
        self._agc_ref = 0.02
        self._min_freq = _MIN_FREQ
        self._max_freq = _MAX_FREQ
        self._sensitivity = 1.0
        self._band_cache: tuple[int, int, float, float, list[tuple[int, int, float, float]]] | None = None

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._available = available()
        self._warned = False

    def configure(
        self,
        *,
        min_freq: float | None = None,
        max_freq: float | None = None,
        sensitivity: float | None = None,
    ) -> None:
        """Update frequency range (Hz) and sensitivity multiplier."""
        with self._lock:
            if min_freq is not None:
                self._min_freq = max(15.0, float(min_freq))
            if max_freq is not None:
                self._max_freq = max(self._min_freq + 100.0, float(max_freq))
            if sensitivity is not None:
                self._sensitivity = max(0.1, min(3.0, float(sensitivity)))
            self._band_cache = None

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> None:
        if not available():
            self._available = False
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="musicwrapper-spectrum", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.5)
        with self._lock:
            self._samples = [0.0] * _FFT_SIZE
            self._last_packet = 0.0
            self._agc_ref = 0.02

    def reset_gain(self) -> None:
        with self._lock:
            self._agc_ref = 0.02

    def sample(self, band_count: int) -> list[float]:
        """Return ``band_count`` normalized energy levels in ``[0.0, 1.0]``."""
        if band_count <= 0:
            return []
        with self._lock:
            now = time.monotonic()
            if self._last_packet <= 0.0 or now - self._last_packet > _SILENCE_TIMEOUT:
                self._agc_ref = max(0.002, self._agc_ref * 0.96)
                return [0.0] * band_count
            samples = list(self._samples)
            sample_rate = self._sample_rate
            min_freq = self._min_freq
            max_freq = self._max_freq
            sensitivity = self._sensitivity

        rms = math.sqrt(sum(x * x for x in samples) / _FFT_SIZE)
        if rms < 1.5e-5:
            self._agc_ref = max(0.002, self._agc_ref * 0.96)
            return [0.0] * band_count

        spec = _compute_spectrum(samples, sample_rate)
        if (
            self._band_cache is None
            or self._band_cache[0] != band_count
            or self._band_cache[1] != sample_rate
            or self._band_cache[2] != min_freq
            or self._band_cache[3] != max_freq
        ):
            self._band_cache = (
                band_count,
                sample_rate,
                min_freq,
                max_freq,
                _build_band_table(band_count, sample_rate, min_freq, max_freq),
            )
        bands = self._band_cache[4]

        energies: list[float] = []
        spec_len = len(spec)
        for lo_bin, hi_bin, center_bin, tilt in bands:
            if hi_bin <= lo_bin:
                idx = min(spec_len - 2, max(1, int(center_bin)))
                frac = max(0.0, min(1.0, center_bin - idx))
                val = spec[idx] * (1.0 - frac) + spec[idx + 1] * frac
            else:
                slice_vals = spec[lo_bin : min(spec_len, hi_bin + 1)]
                if not slice_vals:
                    val = 0.0
                else:
                    band_rms = math.sqrt(
                        sum(v * v for v in slice_vals) / len(slice_vals)
                    )
                    band_peak = max(slice_vals)
                    val = 0.65 * band_rms + 0.35 * band_peak
            energies.append(val * tilt)

        frame_peak = max(energies) if energies else 0.0
        if frame_peak > self._agc_ref:
            self._agc_ref += (frame_peak - self._agc_ref) * 0.35
        else:
            self._agc_ref += (frame_peak - self._agc_ref) * 0.012
        ref = max(self._agc_ref, 0.0018)

        # Fade smoothly down near the noise floor so quiet fade-outs don't stay boosted.
        gate = min(1.0, max(0.0, (rms - 1.5e-5) / 1.2e-4))
        denom = math.log1p(6.0)
        return [
            min(
                1.0,
                max(
                    0.0,
                    (math.log1p((e / ref) * sensitivity * 6.0) / denom) ** 1.15
                    * gate,
                ),
            )
            for e in energies
        ]

    # ------------------------------------------------------------------ capture
    def _open_process_loopback(self, bindings: dict[str, Any]) -> tuple[Any, Any, int, int, int, bool] | None:
        mmdevapi = ctypes.WinDLL("mmdevapi.dll")
        activate_fn = mmdevapi.ActivateAudioInterfaceAsync
        activate_fn.argtypes = [
            wintypes.LPCWSTR,
            ctypes.POINTER(bindings["GUID"]),
            ctypes.POINTER(bindings["PROPVARIANT"]),
            ctypes.POINTER(bindings["IActivateAudioInterfaceCompletionHandler"]),
            ctypes.POINTER(ctypes.POINTER(bindings["IActivateAudioInterfaceAsyncOperation"])),
        ]
        activate_fn.restype = bindings["HRESULT"]

        params = bindings["AUDIOCLIENT_ACTIVATION_PARAMS"](
            _AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK,
            bindings["AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS"](
                os.getpid(),
                _PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE,
            ),
        )
        pv = bindings["PROPVARIANT"](
            _VT_BLOB,
            0,
            0,
            0,
            bindings["BLOB"](
                ctypes.sizeof(params),
                ctypes.cast(ctypes.pointer(params), ctypes.POINTER(ctypes.c_ubyte)),
            ),
        )
        handler = bindings["CompletionHandler"]()
        handler_iface = handler.QueryInterface(
            bindings["IActivateAudioInterfaceCompletionHandler"]
        )
        op = ctypes.POINTER(bindings["IActivateAudioInterfaceAsyncOperation"])()
        activate_fn(
            _VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
            ctypes.byref(bindings["IID_IAudioClient"]),
            ctypes.byref(pv),
            handler_iface,
            ctypes.byref(op),
        )
        if not handler.done.wait(2.5) or not handler.client:
            return None

        client = handler.client
        for rate in (48000, 44100):
            fmt = bindings["WAVEFORMATEX"](
                _WAVE_FORMAT_IEEE_FLOAT, 2, rate, rate * 8, 8, 32, 0
            )
            try:
                client.Initialize(
                    _AUDCLNT_SHAREMODE_SHARED,
                    _AUDCLNT_STREAMFLAGS_LOOPBACK,
                    1_000_000,
                    0,
                    ctypes.byref(fmt),
                    None,
                )
                cap_ptr = client.GetService(
                    ctypes.byref(bindings["IID_IAudioCaptureClient"])
                )
                cap = ctypes.cast(
                    cap_ptr, ctypes.POINTER(bindings["IAudioCaptureClient"])
                )
                return client, cap, rate, 2, 32, True
            except Exception:
                continue
        return None

    def _open_default_loopback(self, bindings: dict[str, Any]) -> tuple[Any, Any, int, int, int, bool] | None:
        comtypes = bindings["comtypes"]
        enumerator = comtypes.CoCreateInstance(
            bindings["CLSID_MMDeviceEnumerator"], bindings["IMMDeviceEnumerator"]
        )
        device = enumerator.GetDefaultAudioEndpoint(0, 0)
        raw_client = device.Activate(
            ctypes.byref(bindings["IID_IAudioClient"]), comtypes.CLSCTX_ALL, None
        )
        client = ctypes.cast(raw_client, ctypes.POINTER(bindings["IAudioClient"]))
        fmt_ptr = client.GetMixFormat()
        try:
            fmt = fmt_ptr.contents

            is_float = fmt.wFormatTag == _WAVE_FORMAT_IEEE_FLOAT
            if fmt.wFormatTag == _WAVE_FORMAT_EXTENSIBLE:
                ext = ctypes.cast(
                    fmt_ptr, ctypes.POINTER(bindings["WAVEFORMATEXTENSIBLE"])
                ).contents
                if ext.SubFormat == bindings["SUBTYPE_IEEE_FLOAT"]:
                    is_float = True
                elif ext.SubFormat == bindings["SUBTYPE_PCM"]:
                    is_float = False

            sample_rate = int(fmt.nSamplesPerSec)
            channels = int(fmt.nChannels)
            bits = int(fmt.wBitsPerSample)

            client.Initialize(
                _AUDCLNT_SHAREMODE_SHARED,
                _AUDCLNT_STREAMFLAGS_LOOPBACK,
                1_000_000,
                0,
                fmt_ptr,
                None,
            )
        finally:
            try:
                ctypes.windll.ole32.CoTaskMemFree(fmt_ptr)
            except Exception:
                pass
        cap_ptr = client.GetService(
            ctypes.byref(bindings["IID_IAudioCaptureClient"])
        )
        cap = ctypes.cast(cap_ptr, ctypes.POINTER(bindings["IAudioCaptureClient"]))
        return client, cap, sample_rate, channels, bits, is_float

    def _run(self) -> None:
        try:
            bindings = _wasapi_bindings()
        except Exception:
            log.exception("Could not initialize WASAPI bindings")
            self._available = False
            return
        if bindings is None:
            self._available = False
            return

        comtypes = bindings["comtypes"]
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:
            try:
                comtypes.CoInitialize()
            except Exception:
                log.exception("COM initialization failed for audio spectrum")
                self._available = False
                return

        try:
            while not self._stop_event.is_set():
                session = None
                try:
                    session = self._open_process_loopback(bindings)
                except Exception:
                    session = None
                if session is None:
                    try:
                        session = self._open_default_loopback(bindings)
                    except Exception as exc:
                        if not self._warned:
                            log.warning("WASAPI loopback unavailable: %s", exc)
                            self._warned = True
                        self._stop_event.wait(1.0)
                        continue

                client, cap, sample_rate, channels, bits, is_float = session
                with self._lock:
                    self._sample_rate = sample_rate
                try:
                    client.Start()
                    while not self._stop_event.is_set():
                        pkt = cap.GetNextPacketSize()
                        while pkt > 0 and not self._stop_event.is_set():
                            data_ptr, frames, flags, _, _ = cap.GetBuffer()
                            try:
                                if frames > 0:
                                    if flags & _AUDCLNT_BUFFERFLAGS_SILENT:
                                        mono = [0.0] * int(frames)
                                        silent = True
                                    else:
                                        mono = _decode_mono_frames(
                                            data_ptr,
                                            int(frames),
                                            channels,
                                            bits,
                                            is_float,
                                        )
                                        silent = False
                                    self._push_samples(mono, silent)
                            finally:
                                cap.ReleaseBuffer(frames)
                            pkt = cap.GetNextPacketSize()
                        self._stop_event.wait(0.012)
                except Exception as exc:
                    log.debug("Audio loopback stream reset: %s", exc)
                    self._stop_event.wait(0.2)
                finally:
                    try:
                        client.Stop()
                    except Exception:
                        pass
        finally:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass

    def _push_samples(self, mono: list[float], silent: bool) -> None:
        if not mono:
            return
        with self._lock:
            if len(mono) >= _FFT_SIZE:
                self._samples = mono[-_FFT_SIZE:]
            else:
                keep = _FFT_SIZE - len(mono)
                self._samples = self._samples[-keep:] + mono
            if not silent:
                self._last_packet = time.monotonic()
