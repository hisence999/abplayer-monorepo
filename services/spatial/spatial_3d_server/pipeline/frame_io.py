"""Bounded raw-video transfers between FFmpeg, pinned host ring buffers and CUDA."""
from __future__ import annotations

import queue
import subprocess
import threading
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError
from typing import Callable, Iterator

import torch

from .hls_writer import ProgressiveHlsEncoder


def _terminate_process(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class FrameDecoder:
    """Decoupled multi-slot pinned-host ring buffer that overlaps FFmpeg decode with GPU bursts."""

    def __init__(
        self,
        command: list[str],
        width: int,
        height: int,
        batch: int,
        device: torch.device,
        prepare: Callable | None = None,
        num_slots: int | None = None,
    ):
        self.command = command
        self.device = device
        self.prepare = prepare
        self.frame_bytes = width * height * 3
        self.stream = torch.cuda.Stream(device=device) if device.type == "cuda" else None
        slot_count = max(2, int(num_slots if num_slots is not None else (12 if self.stream is not None else 2)))
        self.num_slots = slot_count
        self.slots = [
            torch.empty((batch, height, width, 3), dtype=torch.uint8, pin_memory=self.stream is not None)
            for _ in range(slot_count)
        ]
        self._free_q: queue.Queue[int | None] = queue.Queue()
        for idx in range(slot_count):
            self._free_q.put(idx)
        self._ready_q: queue.Queue[tuple[int, int] | None] = queue.Queue()
        self.errors: deque[bytes] = deque(maxlen=16)
        self._stop = threading.Event()
        self._reader_error: BaseException | None = None
        self.process: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self.stderr_thread: threading.Thread | None = None

    def __enter__(self):
        self.process = subprocess.Popen(self.command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.stderr_thread = threading.Thread(target=self._drain_errors, daemon=True)
        self.stderr_thread.start()
        self._reader_thread = threading.Thread(target=self._reader_loop, name="spatial-decode", daemon=True)
        self._reader_thread.start()
        return self

    def _drain_errors(self) -> None:
        assert self.process is not None and self.process.stderr is not None
        for line in self.process.stderr:
            self.errors.append(line)

    def _read(self, slot: int) -> int:
        """Read up to one batch of raw RGB24 frames into `self.slots[slot]` and return frame count."""
        assert self.process is not None and self.process.stdout is not None
        host = self.slots[slot]
        target = memoryview(host.numpy()).cast("B")
        filled = 0
        while filled < len(target):
            received = self.process.stdout.readinto(target[filled:])
            if not received:
                break
            filled += received
        if filled % self.frame_bytes:
            raise RuntimeError("FFmpeg returned an incomplete RGB frame")
        return filled // self.frame_bytes

    def _reader_loop(self) -> None:
        try:
            while not self._stop.is_set():
                slot = self._free_q.get()
                if slot is None or self._stop.is_set():
                    return
                count = self._read(slot)
                if count == 0:
                    self._ready_q.put(None)
                    return
                self._ready_q.put((slot, count))
        except BaseException as exc:
            if not self._stop.is_set():
                self._reader_error = exc
            self._ready_q.put(None)

    @torch.inference_mode()
    def batches(self, cancel: threading.Event | None, preempt: threading.Event | None) -> Iterator:
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Conversion job cancelled")
            if preempt is not None and preempt.is_set():
                return
            try:
                item = self._ready_q.get(timeout=0.1)
            except queue.Empty:
                continue
            if item is None:
                if self._reader_error is not None:
                    raise self._reader_error
                assert self.process is not None
                if self.process.wait() != 0:
                    if self.stderr_thread is not None:
                        self.stderr_thread.join()
                    raise RuntimeError(b"".join(self.errors).decode(errors="replace") or "FFmpeg decode failed")
                return

            slot, count = item
            frames = self.slots[slot][:count]
            if self.stream is None:
                out = frames.clone()
                self._free_q.put(slot)
                yield out
                continue

            with torch.cuda.stream(self.stream):
                gpu_frames = frames.to(self.device, non_blocking=True)
                h2d_done = self.stream.record_event()
                if self.prepare is not None:
                    normalized, cuts = self.prepare(gpu_frames)
                    host_cuts = torch.empty_like(cuts, device="cpu", pin_memory=True)
                    host_cuts.copy_(cuts, non_blocking=True)
                    payload = (gpu_frames, normalized, host_cuts)
                else:
                    payload = gpu_frames
                event = self.stream.record_event()

            current = torch.cuda.current_stream(self.device)
            current.wait_event(event)
            if self.prepare is None:
                payload.record_stream(current)
                h2d_done.synchronize()
            else:
                payload[0].record_stream(current)
                payload[1].record_stream(current)
                # Ensures both pinned host slot reuse and CPU scene-cut read are safe.
                event.synchronize()
            self._free_q.put(slot)
            yield payload

    def __exit__(self, *exc_info):
        self._stop.set()
        self._free_q.put(None)
        if self.process is not None:
            _terminate_process(self.process)
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=5.0)
        if self.stderr_thread is not None:
            self.stderr_thread.join(timeout=5.0)
        if self.process is not None:
            if self.process.stdout is not None:
                self.process.stdout.close()
            if self.process.stderr is not None:
                self.process.stderr.close()


class FrameSink:
    """One ordered writer with two reusable buffers. A buffer belongs to its write until it completes."""

    def __init__(self, encoder: ProgressiveHlsEncoder, device: torch.device):
        self.encoder = encoder
        self.stream = torch.cuda.Stream(device=device) if device.type == "cuda" else None
        self.host = [None, None]
        self.pending: list[Future | None] = [None, None]
        self.slot = 0

    def __enter__(self):
        self.encoder.start()
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="spatial-encode")
        return self

    def _write(self, data: torch.Tensor, event: torch.cuda.Event | None):
        if event is not None:
            event.synchronize()
        self.encoder.write_frames(memoryview(data.numpy()))

    def submit(self, frames: torch.Tensor, cancel: threading.Event | None = None) -> None:
        slot = self.slot
        self.slot = 1 - slot
        previous = self.pending[slot]
        while previous is not None:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Conversion job cancelled")
            try:
                previous.result(timeout=0.1)
                break
            except TimeoutError:
                continue
        host = self.host[slot]
        if host is None or host.shape[0] < frames.shape[0]:
            host = self.host[slot] = torch.empty(
                frames.shape, dtype=torch.uint8, device="cpu", pin_memory=self.stream is not None
            )
        data = host[: len(frames)]
        event = None
        if self.stream is None:
            data.copy_(frames)
        else:
            self.stream.wait_stream(torch.cuda.current_stream(frames.device))
            with torch.cuda.stream(self.stream):
                data.copy_(frames, non_blocking=True)
                frames.record_stream(self.stream)
                event = self.stream.record_event()
        self.pending[slot] = self.worker.submit(self._write, data, event)

    def finish(self, cancel: threading.Event | None = None):
        finalize = self.worker.submit(self.encoder.finish)
        for future in [*self.pending, finalize]:
            while future is not None:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Conversion job cancelled")
                try:
                    future.result(timeout=0.1)
                    break
                except TimeoutError:
                    continue
        return finalize.result()

    def __exit__(self, exc_type, *rest):
        if exc_type is not None:
            self.encoder.abort()
        self.worker.shutdown(wait=True, cancel_futures=True)
