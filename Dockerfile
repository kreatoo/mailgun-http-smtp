FROM python:3.12-alpine

RUN apk add --no-cache ca-certificates     && addgroup -S relay     && adduser -S -G relay relay

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py ./

USER relay
EXPOSE 465

CMD ["python", "-u", "app.py"]
