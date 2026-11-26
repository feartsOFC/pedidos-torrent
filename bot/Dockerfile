FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY bot.py avisar.py ./
RUN addgroup --system bot && adduser --system --ingroup bot bot \
    && mkdir -p /app/data && chown -R bot:bot /app
USER bot
CMD ["python", "-u", "bot.py"]
