# Hugging Face Spaces(Docker) 임시 배포용 — docs/HF_SPACE_TEMP_DEPLOY.md
FROM python:3.11-slim

# packages.ocr.txt 와 같은 목록(스캔 PDF OCR 용 tesseract kor/eng)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-kor tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

# HF Spaces 규칙: uid 1000 사용자로 실행
RUN useradd -m -u 1000 user \n    && mkdir -p /home/user/app && chown user:user /home/user/app
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /home/user/app

# 서드파티 의존성 먼저(레이어 캐시): requirements.txt 는 `-e .` 뿐이라 의존성 목록은 pyproject.toml 에서 뽑는다.
COPY --chown=user:user pyproject.toml ./
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/deps.txt \
    && pip install --no-cache-dir --user -r /tmp/deps.txt

# 소스 복사 후 프로젝트 자체만 설치(requirements.txt 의 `-e .` 와 같은 결과)
COPY --chown=user:user . .
RUN pip install --no-cache-dir --user --no-deps -e .

EXPOSE 7860
CMD ["python", "deploy/huggingface/launch.py"]
