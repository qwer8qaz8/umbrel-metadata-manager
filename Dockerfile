FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

ENV MEDIA_DIR=/media
ENV CONFIG_DIR=/data
ENV PORT=8385

EXPOSE 8385

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8385"]
