ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TOKENIZERS_PARALLELISM=false OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PORT=8080
WORKDIR /srv
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary :all: --require-hashes -r requirements.txt && python -m pip check
COPY artifacts.py .
ARG BUNDLE_MODEL=false
RUN if [ "$BUNDLE_MODEL" = true ]; then python artifacts.py; fi
COPY embeddings.py runtime.py providers.py generation.py main.py ./
COPY prompts ./prompts
USER 10001:10001
CMD ["python", "main.py"]
