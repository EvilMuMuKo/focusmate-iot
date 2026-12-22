# -*- coding: utf-8 -*-
"""Buzzer alert-music sequencer.

Hardware reality of the current course firmware: `BEEP <ms>` emits a fixed
4 kHz square wave. It cannot select pitch. This module therefore keeps pitch
and duration in the score model, while the shipping hardware backend plays the
same rhythm through fixed-frequency beeps. If future firmware adds
`TONE <hz> <ms>`, the same score can become a true melodic rendition without
changing the trigger/control logic.

Copyright note: the built-in pattern is a short opening-motif-inspired study
excerpt, not a full transcription of the copyrighted song.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Note:
    frequency_hz: int
    duration_ms: int
    gap_ms: int = 18
    name: str = ""


@dataclass(frozen=True)
class MusicPattern:
    key: str
    title: str
    bpm: int
    notes: Tuple[Note, ...]
    description: str

    @property
    def total_ms(self) -> int:
        return sum(n.duration_ms + n.gap_ms for n in self.notes)

    def public_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "bpm": self.bpm,
            "total_ms": self.total_ms,
            "description": self.description,
            "fixed_frequency_hardware_hz": 4000,
            "notes": [
                {"frequency_hz": n.frequency_hz, "duration_ms": n.duration_ms, "gap_ms": n.gap_ms, "name": n.name}
                for n in self.notes
            ],
        }


def _beat_ms(bpm: int, beats: float) -> int:
    return max(30, int(round(60000.0 / float(bpm) * beats)))


def _note(name: str, frequency_hz: int, bpm: int, beats: float, gap_ms: int = 18) -> Note:
    return Note(frequency_hz=frequency_hz, duration_ms=_beat_ms(bpm, beats), gap_ms=gap_ms, name=name)


def senbonzakura_warning_pattern() -> MusicPattern:
    """Short opening-motif-inspired alert excerpt.

    Reference musical facts researched for the adaptation: original song is
    commonly notated in D minor/F major, 4/4, around 154 BPM. The simplified
    contour uses scale degrees 5-5-2-1-2-1 followed by a 4-3 descent/cadence,
    transposed here into F-major pitch names. This is intentionally a short
    warning motif rather than a full score.
    """
    bpm = 154
    F4, G4, A4, BB4, C5 = 349, 392, 440, 466, 523
    spec: List[Tuple[str, int, float]] = [
        ("C5", C5, 0.5), ("C5", C5, 0.5), ("G4", G4, 0.5),
        ("F4", F4, 0.5), ("G4", G4, 0.5), ("F4", F4, 0.5),
        ("C5", C5, 0.5), ("C5", C5, 0.5), ("G4", G4, 0.5),
        ("F4", F4, 0.5), ("G4", G4, 0.5), ("F4", F4, 0.5),
        ("Bb4", BB4, 0.5), ("A4", A4, 0.5), ("Bb4", BB4, 0.5),
        ("A4", A4, 0.5), ("G4", G4, 0.5), ("F4", F4, 1.0),
    ]
    return MusicPattern(
        key="senbonzakura_warning",
        title="千本樱开场动机风格警示音（短 excerpt）",
        bpm=bpm,
        notes=tuple(_note(name, freq, bpm, beats) for name, freq, beats in spec),
        description="D minor/F major, 154 BPM reference; fixed-frequency hardware plays rhythm only.",
    )


def simple_warning_pattern() -> MusicPattern:
    bpm = 160
    spec = [("4kHz", 4000, 0.25), ("rest", 0, 0.15), ("4kHz", 4000, 0.25), ("rest", 0, 0.15), ("4kHz", 4000, 0.5)]
    notes = []
    for name, freq, beats in spec:
        note = _note(name, freq, bpm, beats, gap_ms=10)
        if freq == 0:
            # Rests are represented as zero-duration score entries; the sequencer
            # uses their duration only for scheduling.
            note = Note(0, note.duration_ms, note.gap_ms, name)
        notes.append(note)
    return MusicPattern(
        key="simple_warning",
        title="普通三短声警示",
        bpm=bpm,
        notes=tuple(notes),
        description="Fallback fixed-frequency warning pattern.",
    )


def get_pattern(key: str = "senbonzakura_warning") -> MusicPattern:
    if key == "simple_warning":
        return simple_warning_pattern()
    return senbonzakura_warning_pattern()


def public_patterns() -> List[Dict[str, Any]]:
    return [senbonzakura_warning_pattern().public_dict(), simple_warning_pattern().public_dict()]


class BuzzerMusicPlayer:
    """Non-blocking score scheduler owned by the bridge main loop."""

    def __init__(self):
        self.pattern: Optional[MusicPattern] = None
        self._events: List[Tuple[float, Note]] = []
        self._started_mono = 0.0
        self._index = 0
        self.active = False
        self.last_error = ""

    def start(self, pattern: MusicPattern) -> None:
        events: List[Tuple[float, Note]] = []
        offset_ms = 0.0
        for note in pattern.notes:
            if note.frequency_hz > 0 and note.duration_ms > 0:
                events.append((offset_ms, note))
            offset_ms += note.duration_ms + note.gap_ms
        self.pattern = pattern
        self._events = events
        self._started_mono = time.monotonic()
        self._index = 0
        self.active = bool(events)
        self.last_error = ""

    def stop(self) -> None:
        self.active = False
        self.pattern = None
        self._events = []
        self._index = 0

    def tick(self, sender: Callable[[int, int], bool]) -> int:
        """Send all due notes. Returns how many notes were emitted."""
        if not self.active or self.pattern is None:
            return 0
        now_ms = (time.monotonic() - self._started_mono) * 1000.0
        emitted = 0
        while self._index < len(self._events) and self._events[self._index][0] <= now_ms:
            note = self._events[self._index][1]
            try:
                ok = sender(note.frequency_hz, min(5000, note.duration_ms))
            except Exception as exc:
                self.last_error = str(exc)
                ok = False
            if not ok:
                self.stop()
                return emitted
            self._index += 1
            emitted += 1
        if self._index >= len(self._events):
            # Mark inactive immediately after the final note is launched; the MCU
            # owns the actual fixed-frequency off timing.
            self.active = False
        return emitted
