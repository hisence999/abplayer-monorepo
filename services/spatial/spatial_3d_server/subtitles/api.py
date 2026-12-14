from __future__ import annotations

from typing import Annotated, Protocol

from fastapi import APIRouter, HTTPException, Request, Response
from ..sources import remote_source
from pydantic import BaseModel, Field, StringConstraints

from . import extract
from .timeline import SubtitleError, descriptor, digest, language, webvtt

Lang = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z]{2,3}(?:[-_][a-zA-Z0-9]{2,8})*$", max_length=32)]


class MediaRequest(BaseModel):
    uri: str = Field(min_length=1, max_length=8192)
    preferred_languages: list[Lang] = Field(
        default_factory=lambda: ["zh", "ja", "en"], min_length=1, max_length=16
    )


class SpeechRequest(MediaRequest):
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")] | None = None


class TranslationRequest(BaseModel):
    target_language: Lang


class Translator(Protocol):
    version: str

    def translate(self, texts: list[str], source_language: str, target_language: str) -> list[str]: ...


def router(jobs, translator: Translator | None = None):
    api = APIRouter(prefix="/api/spatial/subtitles", tags=["subtitles"])

    def track(track_id):
        item = jobs.store.get(track_id)
        if item is None:
            raise HTTPException(404, detail={"code": "unknown_track"})
        return item

    @api.post("/resolve")
    def resolve(req: MediaRequest, request: Request):
        uri = req.uri if request.state.is_local else remote_source(req.uri)
        src = extract.identify(jobs.online, extract.Source.parse(uri))
        unavailable = None
        try:
            status, result = extract.resolve(jobs.cfg, jobs.store, jobs.online, src, req.preferred_languages)
        except SubtitleError as exc:
            if exc.code not in extract.UNUSABLE_TRACK:
                raise
            status, result, unavailable = exc.code, None, exc
        if result is None:
            result = jobs.store.cached("last-asr:" + src.key)
            if result:
                status = "ready" if result["cues"] else "no_speech"
            elif unavailable:
                raise unavailable
        return {"status": status, "track": descriptor(result) if result else None}

    @api.get("/tracks/{track_id}.vtt")
    def vtt(track_id: str):
        return Response(webvtt(track(track_id)), media_type="text/vtt")

    @api.get("/tracks/{track_id}.json")
    def timeline(track_id: str):
        return track(track_id)

    @api.post("/transcriptions", status_code=202)
    def transcribe(req: SpeechRequest, request: Request):
        uri = req.uri if request.state.is_local else remote_source(req.uri)
        return jobs.submit(extract.Source.parse(uri), req.preferred_languages, req.language)

    @api.get("/transcriptions/{job_id}")
    def status(job_id: str):
        return jobs.get(job_id)

    @api.delete("/transcriptions/{job_id}")
    def cancel(job_id: str):
        return jobs.cancel(job_id)

    @api.post("/tracks/{track_id}/translations")
    def translate(track_id: str, req: TranslationRequest):
        src = track(track_id)
        if translator is None:
            raise SubtitleError("translator_unconfigured", "No subtitle translator configured", 501)
        target = language(req.target_language)
        key = digest("translation", src["id"], translator.version, target)
        cached = jobs.store.cached(key)
        if cached:
            return descriptor(cached)
        try:
            values = translator.translate([c["text"] for c in src["cues"]], src["language"], target)
        except Exception as exc:
            raise SubtitleError("translation_error", "The translation backend failed", 502) from exc
        if len(values) != len(src["cues"]) or not all(isinstance(v, str) for v in values):
            raise SubtitleError("translation_error", "Translator must return one string per cue", 502)
        cues = [
            cue | {"translation": "\n".join(s for s in v.splitlines() if s.strip())}
            for cue, v in zip(src["cues"], values)
        ]
        result = src | {
            "id": digest(key, values),
            "kind": "bilingual",
            "original_track_id": src["id"],
            "translation_language": target,
            "cues": cues,
        }
        return descriptor(jobs.store.save(result, key))

    return api
