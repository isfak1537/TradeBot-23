# One image for the bot and the server. The settings, the website and the data are mounted by compose.yaml.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 TZ=Asia/Dhaka
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY run.py ./
COPY core core
COPY plugins plugins
COPY strategies strategies
COPY server server
# The bot's folders. A new volume takes its owner from these, so the user below can write in them.
RUN useradd --create-home --uid 1000 tradebot && mkdir -p /cache data records && chown tradebot /cache data records
USER tradebot
