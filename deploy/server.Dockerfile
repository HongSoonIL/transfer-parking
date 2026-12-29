FROM python:3.13-slim-bookworm
# 엔진은 datetime.now()를 한국 시간으로 본다. TZ가 없으면 9시간 어긋난다.
ENV TZ=Asia/Seoul PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8
WORKDIR /srv/server
COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && python -c "import time; assert time.tzname[0] == 'KST', time.tzname"
COPY server/ .
COPY data/manual/ /srv/data/manual/
RUN useradd --system app
USER app
