FROM python:3.12-slim

WORKDIR /app
COPY data.txt tokenizer.py server.py index.html ./

ENV PORT=8080
EXPOSE 8080

CMD ["python", "server.py"]
