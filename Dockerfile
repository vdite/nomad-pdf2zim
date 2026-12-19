# Official openZIM image: Python 3.11 + nautiluszim incl. the JS/CSS assets
# (the PyPI package lacks them, so a plain `pip install nautiluszim` gives broken ZIMs).
FROM ghcr.io/openzim/nautilus:1.2.1

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ZIM_DIR=/zim \
    WORK_DIR=/work \
    PORT=8000 \
    LANGUAGE=en

# The base image is from 2024: bring Debian up to date and drop Node.js 12 + npm,
# which nautilus only needs to build its own package, not at runtime.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
 && apt-get clean && rm -rf /var/lib/apt/lists/* \
 && rm -rf /usr/local/lib/node_modules /usr/local/include/node /usr/local/share/doc/node \
           /usr/local/share/man/man1/node.1 /usr/local/share/systemtap \
           /usr/local/bin/node /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/handlebars \
           /usr/local/CHANGELOG.md /usr/local/README.md /usr/local/LICENSE \
 && ! command -v node

COPY requirements.txt docker/security-requirements.txt /tmp/
RUN pip install --no-cache-dir -U -r /tmp/security-requirements.txt \
 && pip install --no-cache-dir -r /tmp/requirements.txt \
 && rm /tmp/requirements.txt /tmp/security-requirements.txt

# Fix unescaped title/description in nautilus' init.js (a quote broke the ZIM's document list)
COPY docker/patch_nautilus.py /tmp/patch_nautilus.py
RUN python /tmp/patch_nautilus.py && rm /tmp/patch_nautilus.py

# German labels inside the generated ZIM ("Suchen", "Schließen", ...).
# babel is already in the image (zimscraperlib needs it at runtime), so keep it.
COPY locale/de/LC_MESSAGES/messages.po /tmp/messages.po
RUN NAUT_DIR="$(python -c 'import nautiluszim, os; print(os.path.dirname(nautiluszim.__file__))')" \
 && mkdir -p "$NAUT_DIR/locale/de/LC_MESSAGES" \
 && pybabel compile -i /tmp/messages.po -o "$NAUT_DIR/locale/de/LC_MESSAGES/messages.mo" \
 && rm /tmp/messages.po

# Real nautilus run: fails the build if an update above broke something
COPY docker/selftest.py /tmp/selftest.py
RUN python /tmp/selftest.py && rm /tmp/selftest.py

WORKDIR /app
COPY app/ /app/

EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=4)"

CMD ["python", "/app/server.py"]
