FROM docker.io/library/python:3.13-slim-bookworm

LABEL org.opencontainers.image.title="DinoLab Jellyfin SSO"
LABEL org.opencontainers.image.version="5.1.1"

COPY install.py /tmp/install.py

RUN python /tmp/install.py \
    && rm /tmp/install.py

USER 1000:1000

CMD ["cp", "-R", "/opt/sso/.", "/plugin/"]
