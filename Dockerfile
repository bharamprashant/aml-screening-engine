FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY amlscreen ./amlscreen
COPY nexus ./nexus
COPY scripts ./scripts
COPY docs/GOVERNANCE.md docs/MATCH_CODES.md docs/PUBLIC_USE.md docs/DESIGN.md docs/FRAUD_HUNTER.md docs/POLICY_FAQ.md ./docs/
COPY docs/decisions ./docs/decisions
COPY eval/RESULTS.md ./eval/RESULTS.md
RUN useradd --create-home --uid 10001 nexus && chown -R nexus /app
USER nexus
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1
CMD ["python", "-m", "nexus", "serve", "--host", "0.0.0.0", "--port", "8000"]
