import logging
import os
import uuid
from typing import Dict, List
from zipfile import BadZipFile, ZipFile
import shutil

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydub import AudioSegment


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger("audio-converter")


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "temp_uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "converted_outputs")
STATIC_DIR = os.path.join(BASE_DIR, "static")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)


app = FastAPI(title="Audio Converter API")

# Serve the single-page frontend at /ui and redirect root there
app.mount("/ui", StaticFiles(directory=STATIC_DIR, html=True), name="ui")


@app.get("/", include_in_schema=False)
async def root_redirect():
    return RedirectResponse(url="/ui")


@app.get("/health")
async def health() -> Dict[str, str]:
    """
    Simple health check endpoint for CI and monitoring.
    """
    return {"status": "ok"}


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:  # type: ignore[override]
    """
    Ensure all HTTP errors use the uniform JSON format:
        {"error": "message"}
    """
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return JSONResponse(status_code=exc.status_code, content={"error": detail})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError  # type: ignore[override]
) -> JSONResponse:
    """
    Normalize validation errors to the configured error format.
    """
    return JSONResponse(status_code=400, content={"error": "Invalid request payload."})


MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB
ALLOWED_EXTENSIONS = {".m4a"}
ALLOWED_MIME_TYPES = {
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/aac",
}


class ConversionInfo(Dict[str, str]):
    """Simple mapping type for conversion metadata."""


conversions: Dict[str, ConversionInfo] = {}


def _validate_file_metadata(upload: UploadFile) -> None:
    filename = upload.filename or ""
    lower_name = filename.lower()
    if not any(lower_name.endswith(ext) for ext in ALLOWED_EXTENSIONS):
        raise HTTPException(
            status_code=400,
            detail="Invalid file extension. Only .m4a is allowed.",
        )

    content_type = upload.content_type or ""
    if content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid MIME type '{content_type}'. Only .m4a audio is allowed.",
        )


async def _save_upload_to_temp(upload: UploadFile) -> str:
    """
    Save the uploaded file to a temporary location while enforcing size limit.
    Returns the path to the saved file.
    """
    temp_id = uuid.uuid4().hex
    temp_path = os.path.join(UPLOAD_DIR, f"{temp_id}.m4a")

    size = 0
    chunk_size = 1024 * 1024  # 1 MB

    try:
        with open(temp_path, "wb") as out_file:
            while True:
                chunk = await upload.read(chunk_size)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_FILE_SIZE:
                    logger.warning("Uploaded file exceeds size limit: %s bytes", size)
                    # Clean up partial file
                    out_file.close()
                    try:
                        os.remove(temp_path)
                    except OSError:
                        pass
                    raise HTTPException(
                        status_code=413,
                        detail="File is too large. Maximum size is 50MB.",
                    )
                out_file.write(chunk)
    finally:
        # Reset the internal file cursor for potential re-reads (defensive)
        try:
            await upload.seek(0)
        except Exception:
            pass

    logger.info("Saved upload to %s (%s bytes)", temp_path, size)
    return temp_path


def _convert_audio_to_wav(
    input_path: str,
    output_path: str,
    sample_rate: int,
    channels: str,
    normalize: bool,
) -> None:
    try:
        audio = AudioSegment.from_file(input_path)
    except Exception as exc:
        logger.exception("Failed to read audio file: %s", exc)
        raise HTTPException(status_code=400, detail="Could not read audio file.") from exc

    # Apply requested transformations
    if sample_rate:
        audio = audio.set_frame_rate(sample_rate)

    if channels.lower() not in {"mono", "stereo"}:
        raise HTTPException(
            status_code=400,
            detail="Invalid channels value. Must be 'mono' or 'stereo'.",
        )

    num_channels = 1 if channels.lower() == "mono" else 2
    audio = audio.set_channels(num_channels)

    if normalize:
        audio = audio.normalize()

    # Ensure 16-bit PCM
    audio = audio.set_sample_width(2)

    try:
        audio.export(output_path, format="wav")
    except Exception as exc:
        logger.exception("Failed to export WAV file: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Failed to convert audio to WAV.",
        ) from exc

    logger.info("Converted audio saved to %s", output_path)


@app.post("/api/convert")
async def convert_audio(
    request: Request,
    file: UploadFile = File(...),
    sample_rate: int = Form(44100),
    channels: str = Form("stereo"),
    normalize: bool = Form(False),
):
    """
    Accept an .m4a file and convert it to WAV (PCM 16-bit).
    Returns a JSON payload with an ID and download URL.
    """
    logger.info(
        "Received conversion request from %s: filename=%s, content_type=%s, "
        "sample_rate=%s, channels=%s, normalize=%s",
        request.client.host if request.client else "unknown",
        file.filename,
        file.content_type,
        sample_rate,
        channels,
        normalize,
    )

    _validate_file_metadata(file)

    # Persist the upload and enforce size limit
    input_path = await _save_upload_to_temp(file)

    conversion_id = uuid.uuid4().hex
    output_path = os.path.join(OUTPUT_DIR, f"{conversion_id}.wav")

    _convert_audio_to_wav(
        input_path=input_path,
        output_path=output_path,
        sample_rate=sample_rate,
        channels=channels,
        normalize=normalize,
    )

    # Store conversion metadata in-memory for this simple phase
    conversions[conversion_id] = {
        "output_path": output_path,
        "original_filename": file.filename or "",
    }

    # API contract requires a relative URL like /api/download/{id}.wav
    download_path = request.app.url_path_for("download_audio", id=conversion_id)

    logger.info("Conversion successful. id=%s, download_url=%s", conversion_id, download_path)

    return JSONResponse(
        {
            "id": conversion_id,
            "download_url": f"{download_path}",  # e.g. /api/download/{id}.wav
            "original_filename": file.filename or "",
            "sample_rate": sample_rate,
            "channels": channels,
        }
    )


@app.post("/api/convert/batch")
async def convert_audio_batch(
    request: Request,
    files: List[UploadFile] = File(default=None),
    archive: UploadFile = File(default=None),
    sample_rate: int = Form(44100),
    channels: str = Form("stereo"),
    normalize: bool = Form(False),
):
    """
    Convert multiple .m4a files to WAV and return them as a ZIP archive.

    You can either:
    - Upload multiple files via the `files` field, or
    - Upload a ZIP archive via the `archive` field containing .m4a files.
    """
    logger.info(
        "Received batch conversion request from %s: num_files=%s, has_archive=%s, "
        "sample_rate=%s, channels=%s, normalize=%s",
        request.client.host if request.client else "unknown",
        0 if not files else len(files),
        bool(archive),
        sample_rate,
        channels,
        normalize,
    )

    if (not files or len(files) == 0) and not archive:
        raise HTTPException(
            status_code=400,
            detail="Provide either multiple 'files' or an 'archive' ZIP containing .m4a files.",
        )

    batch_id = uuid.uuid4().hex
    temp_batch_dir = os.path.join(UPLOAD_DIR, f"batch_{batch_id}")
    output_batch_dir = os.path.join(OUTPUT_DIR, f"batch_{batch_id}")
    os.makedirs(temp_batch_dir, exist_ok=True)
    os.makedirs(output_batch_dir, exist_ok=True)

    input_paths: List[str] = []

    # Case 1: ZIP archive upload
    if archive is not None:
        logger.info("Processing ZIP archive for batch %s: filename=%s", batch_id, archive.filename)
        try:
            zip_bytes = await archive.read()
        finally:
            try:
                await archive.close()
            except Exception:
                pass

        try:
            with ZipFile(io_bytes := bytes(zip_bytes)) as zf:  # type: ignore[assignment]
                m4a_members = [name for name in zf.namelist() if name.lower().endswith(".m4a")]
                if not m4a_members:
                    raise HTTPException(
                        status_code=400,
                        detail="No .m4a files found inside the provided ZIP archive.",
                    )

                for member in m4a_members:
                    # Flatten directories from the archive
                    base_name = os.path.basename(member)
                    if not base_name:
                        continue
                    dest_path = os.path.join(temp_batch_dir, base_name)
                    with zf.open(member) as src, open(dest_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    input_paths.append(dest_path)
        except BadZipFile as exc:
            logger.exception("Invalid ZIP file uploaded for batch conversion: %s", exc)
            raise HTTPException(status_code=400, detail="Invalid ZIP file.") from exc
        except HTTPException:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected error while processing ZIP archive: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="Failed to process ZIP archive.",
            ) from exc

    # Case 2: Multiple individual files
    if files:
        for upload in files:
            if not upload:
                continue
            _validate_file_metadata(upload)
            temp_path = await _save_upload_to_temp(upload)
            input_paths.append(temp_path)

    if not input_paths:
        raise HTTPException(
            status_code=400,
            detail="No valid .m4a files found for batch conversion.",
        )

    # Convert all inputs to WAV
    wav_paths: List[str] = []
    for input_path in input_paths:
        base_name = os.path.splitext(os.path.basename(input_path))[0]
        output_path = os.path.join(output_batch_dir, f"{base_name}.wav")

        _convert_audio_to_wav(
            input_path=input_path,
            output_path=output_path,
            sample_rate=sample_rate,
            channels=channels,
            normalize=normalize,
        )
        wav_paths.append(output_path)

    # Package WAVs into a ZIP to return
    zip_filename = f"batch_{batch_id}.zip"
    zip_path = os.path.join(output_batch_dir, zip_filename)

    try:
        with ZipFile(zip_path, "w") as zf:
            for wav_path in wav_paths:
                arcname = os.path.basename(wav_path)
                zf.write(wav_path, arcname=arcname)
    except Exception as exc:
        logger.exception("Failed to create batch ZIP archive: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Failed to create ZIP archive for converted files.",
        ) from exc

    logger.info(
        "Batch conversion successful. batch_id=%s, num_files=%s, zip_path=%s",
        batch_id,
        len(wav_paths),
        zip_path,
    )

    return FileResponse(
        zip_path,
        media_type="application/zip",
        filename="converted_wavs.zip",
    )


@app.get("/api/download/{id}.wav", name="download_audio")
async def download_audio(id: str):
    """
    Download the converted WAV file for the given conversion ID.
    """
    info = conversions.get(id)
    if not info:
        logger.warning("Download requested for unknown id: %s", id)
        raise HTTPException(status_code=404, detail="Conversion not found.")

    output_path = info.get("output_path")
    if not output_path or not os.path.exists(output_path):
        logger.error("Output file missing for id %s at %s", id, output_path)
        raise HTTPException(status_code=404, detail="Converted file no longer available.")

    filename = os.path.basename(output_path)
    return FileResponse(
        output_path,
        media_type="audio/wav",
        filename=filename,
    )

