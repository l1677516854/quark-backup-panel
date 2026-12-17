FROM python:3.11-alpine

ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# rclone 由 Alpine 官方包提供（静态 Go 二进制，无额外依赖）
RUN apk add --no-cache rclone tzdata ca-certificates && \
    ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY static/ ./static/
# /nas 由 compose 的 bind mount 自动创建为挂载点，这里不预先建目录，
# 避免挂载失败时误把备份写进容器内部。
RUN mkdir -p /app/data /app/data/logs

EXPOSE 8600

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8600/api/health', timeout=3)" || exit 1

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8600"]
