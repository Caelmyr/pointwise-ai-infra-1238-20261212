FROM python:3.11-slim
WORKDIR /app
COPY . /app
ENV PYTHONPATH=/app/src
EXPOSE 24631
CMD ["python3","-m","cleanpressure","serve","--db","/tmp/cleanpressure.sqlite3","--host","0.0.0.0","--port","24631"]
