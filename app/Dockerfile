FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# poppler: PDF thumbnails and text checks. tesseract + ghostscript + pngquant: OCRmyPDF
# (searchable PDFs). ffmpeg: video details, frames, audio for transcripts. librsvg: SVG previews.
# rclone: cloud drives. tzdata: local time for the daily summary (set TZ in .env).
# Add tesseract-ocr-<lang> packages here for languages besides English.
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
        tesseract-ocr tesseract-ocr-eng ghostscript pngquant \
        ffmpeg librsvg2-bin rclone tzdata \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY onenas ./onenas
EXPOSE 8080
CMD ["uvicorn", "onenas.api:app", "--host", "0.0.0.0", "--port", "8080"]
