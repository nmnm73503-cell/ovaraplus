FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 https://github.com/faisaljs/Moviebox-API /app
WORKDIR /app
RUN pip install --no-cache-dir -r requirements.txt
ENV MOVIEBOX_BIND_HOST=0.0.0.0
ENV PORT=8000
EXPOSE 8000
CMD ["python", "main.py"]