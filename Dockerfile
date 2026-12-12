FROM python:3.12-slim AS base

WORKDIR /app

RUN pip install --no-cache-dir \
    "numpy>=1.26" \
    "scipy>=1.13" \
    "scikit-learn>=1.5" \
    "pyyaml>=6.0" \
    "psycopg2-binary>=2.9"

COPY motor ./motor
COPY configuracao.yaml .
COPY executar.py .

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1


FROM base AS test

RUN pip install --no-cache-dir "pytest>=8.0"
COPY testes ./testes
COPY pyproject.toml .

CMD ["python3", "-m", "pytest", "testes/", "-v"]


FROM base AS producao

CMD ["python3", "-u", "executar.py"]
