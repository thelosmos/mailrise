# first stage
FROM python:3.14-trixie AS builder
WORKDIR /code
COPY . .
RUN pip install --user --no-cache-dir --no-warn-script-location ".[web]"

# second stage
FROM python:3.14-slim-trixie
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
