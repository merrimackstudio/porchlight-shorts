FROM python:3.12-slim-trixie
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 OMP_NUM_THREADS=3 HF_HUB_DISABLE_XET=1 LIBGL_ALWAYS_SOFTWARE=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libegl1 libegl-mesa0 libgl1-mesa-dri libportaudio2 libgomp1 build-essential cmake pkg-config && rm -rf /var/lib/apt/lists/*
WORKDIR /studio
RUN python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.16.0
COPY pyproject.toml README.md LICENSE ./
COPY porchlight/ porchlight/
RUN python -m pip install '.[voice]' && useradd --create-home --uid 10001 editor && mkdir -p state /home/editor/.cache && chown -R editor:editor state /home/editor
COPY porchlight.toml ./
COPY stories/ stories/
USER editor
ENTRYPOINT ["porchlight"]
CMD ["serve","--container"]
