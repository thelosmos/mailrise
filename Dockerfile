# first stage
FROM python:3.14-trixie AS builder
WORKDIR /code
COPY . .
RUN pip install --user --no-cache-dir --no-warn-script-location ".[web]"

# second stage
FROM python:3.14-slim-trixie
LABEL org.opencontainers.image.title="MsgFlock" \
      org.opencontainers.image.description="Turns emails and Apprise API calls into notifications, with a web interface. Based on Mailrise." \
      org.opencontainers.image.source="https://github.com/thelosmos/msgflock" \
      org.opencontainers.image.documentation="https://github.com/thelosmos/msgflock/wiki" \
      org.opencontainers.image.licenses="MIT" \
      io.artifacthub.package.logo-url="https://raw.githubusercontent.com/thelosmos/msgflock/main/docs/logo/msgflock-icon-512.png"
RUN groupadd -r msgflock && useradd --no-log-init -r -g msgflock msgflock \
    && mkdir -p /config /data && chown msgflock:msgflock /config /data
USER msgflock
COPY --from=builder --chown=msgflock:msgflock /root/.local/ /home/msgflock/.local/
ENV PATH=/home/msgflock/.local/bin/:$PATH
# SMTP, the optional web interface (MSGFLOCK_WEB=1) and Apprise API input.
EXPOSE 8025 8443 8000
ENV MSGFLOCK_WEB_DATA=/data
ENTRYPOINT ["msgflock"]
CMD ["/etc/msgflock.conf"]
