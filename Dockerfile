# Imagem enxuta, usuário não-root, porta 7860 (também serve no Render)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN useradd -m -u 1000 user
USER user
ENV PATH="/home/user/.local/bin:$PATH" CRM_DB=/home/user/app/data/crm.db
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --user -r requirements.txt

COPY --chown=user app ./app
RUN mkdir -p data

EXPOSE 7860
# Segredos (GEMINI_API_KEY, TELEGRAM_BOT_TOKEN etc.) entram como variáveis do serviço, nunca na imagem.
CMD ["uvicorn", "app.main:criar_app", "--factory", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers", "--forwarded-allow-ips", "*"]
