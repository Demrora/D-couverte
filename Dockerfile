# Découverte : une seule image, Python standard, aucune dépendance.
FROM python:3.13-alpine
LABEL org.opencontainers.image.title="Découverte" \
      org.opencontainers.image.description="Suggestions de musique, films et séries pour Plex/Jellyfin, téléchargées par Lidarr, Radarr et Sonarr" \
      org.opencontainers.image.licenses="MIT"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DB=/data/decouverte.db PORT=8689
COPY app/*.py /app/
COPY app/exemples /app/exemples
COPY app/web /app/web
RUN mkdir -p /data && chown 1000:1000 /data
USER 1000:1000
VOLUME /data
EXPOSE 8689
HEALTHCHECK --interval=60s --timeout=5s --retries=3 CMD wget -q --spider http://127.0.0.1:8689/sante || exit 1
CMD ["python3", "/app/app.py"]
