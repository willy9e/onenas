# The browser code is TypeScript (app/web); it's compiled here, so the NAS needs no Node.
FROM node:22-alpine AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npx tsc --noEmit -p . && node build.mjs

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# poppler: PDF thumbnails and text checks. tesseract + ghostscript + pngquant: OCRmyPDF
# (searchable PDFs). ffmpeg: video details, frames, audio for transcripts. librsvg: SVG previews.
# rclone: cloud drives. tzdata: local time for the daily summary (set TZ in .env).
# LibreOffice (without its windows) draws the first page of Word, Excel and PowerPoint files for
# their thumbnails; the Liberation, Carlito and Caladea fonts stand in for Arial, Times, Calibri and
# Cambria so those pages look right.
# Add tesseract-ocr-<lang> packages here for languages besides English.
# SYSTEM changes about once a month (docker-compose.yml), so everything from here on is fetched anew.
ARG SYSTEM=0
RUN echo "System tools as of $SYSTEM" && apt-get update && apt-get install -y --no-install-recommends poppler-utils \
        tesseract-ocr tesseract-ocr-eng ghostscript pngquant \
        ffmpeg librsvg2-bin rclone tzdata \
        libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui libreoffice-draw-nogui \
        fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
# Drivers for converting video on the graphics chip: AMD's (Mesa), and Intel's, which Debian keeps in
# its non-free section. Not every kind of processor has them; OneNAS works without.
RUN (sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources; apt-get update \
        && apt-get install -y --no-install-recommends mesa-va-drivers \
        && { [ "$(dpkg --print-architecture)" != amd64 ] || apt-get install -y --no-install-recommends intel-media-va-driver-non-free; }) \
    || echo "No graphics drivers for this kind of processor"; rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
# Opt-in (Settings → Smart features → Photo search → graphics chip), and only in the worker: Intel's
# OpenVINO build of the model runtime in place of the plain one, and Intel's OpenCL driver for its
# graphics chips (get_chip.py: Debian doesn't carry it), so photo search can run on one. Left out
# otherwise: it's some 400 MB, and Intel only.
ARG PHOTO_CHIP=
COPY get_chip.py .
RUN if [ "$PHOTO_CHIP" = openvino ] && [ "$(dpkg --print-architecture)" = amd64 ]; then \
        pip uninstall -y onnxruntime && pip install --no-cache-dir onnxruntime-openvino -c constraints.txt \
        && apt-get update && apt-get install -y --no-install-recommends ocl-icd-libopencl1 \
        && python get_chip.py /tmp/chip && dpkg -i /tmp/chip/*.deb && rm -rf /tmp/chip /var/lib/apt/lists/*; \
    fi; rm -f get_chip.py
# Face models for People (OpenCV Zoo, Apache 2.0): YuNet finds faces, SFace tells them apart.
# Checked against their known checksums; the build stops if either ever differs.
COPY get_models.py .
RUN python get_models.py /app/models && rm get_models.py
COPY onenas ./onenas
COPY --from=web /src/onenas/static/app.js /src/onenas/static/login.js /src/onenas/static/theme.js ./onenas/static/
EXPOSE 8080
CMD ["uvicorn", "onenas.api:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
