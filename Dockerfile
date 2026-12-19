# Official openZIM image: Python 3.11 + nautiluszim incl. the JS/CSS assets
# (the PyPI package lacks them, so a plain `pip install nautiluszim` gives broken ZIMs).
FROM ghcr.io/openzim/nautilus:1.2.1

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ZIM_DIR=/zim \
    WORK_DIR=/work \
    PORT=8000 \
    LANGUAGE=en

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Fix unescaped title/description in nautilus' init.js (a quote broke the ZIM's document list)
COPY docker/patch_nautilus.py /tmp/patch_nautilus.py
RUN python /tmp/patch_nautilus.py && rm /tmp/patch_nautilus.py

# German labels inside the generated ZIM ("Suchen", "Schließen", ...).
# babel is already in the image (zimscraperlib needs it at runtime), so keep it.
COPY locale/de/LC_MESSAGES/messages.po /tmp/messages.po
RUN NAUT_DIR="$(python -c 'import nautiluszim, os; print(os.path.dirname(nautiluszim.__file__))')" \
 && mkdir -p "$NAUT_DIR/locale/de/LC_MESSAGES" \
 && pybabel compile -i /tmp/messages.po -o "$NAUT_DIR/locale/de/LC_MESSAGES/messages.mo" \
 && rm /tmp/messages.po \
 && python -c "import nautiluszim.scraper"  # smoke test: all runtime deps present

WORKDIR /app
COPY app/ /app/

EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=4)"

CMD ["python", "/app/server.py"]
