# first stage
FROM python:3.14-trixie AS builder
WORKDIR /code
COPY . .
RUN pip install --user --no-cache-dir --no-warn-script-location ".[web]"

# second stage
FROM python:3.14-slim-trixie
RUN groupadd -r mailrise && useradd --no-log-init -r -g mailrise mailrise \
    && mkdir -p /config /data && chown mailrise:mailrise /config /data
USER mailrise
COPY --from=builder --chown=mailrise:mailrise /root/.local/ /home/mailrise/.local/
ENV PATH=/home/mailrise/.local/bin/:$PATH
# SMTP, and the optional web interface (enable with MAILRISE_WEB=1).
EXPOSE 8025 8443
ENV MAILRISE_WEB_DATA=/data
ENTRYPOINT ["mailrise"]
CMD ["/etc/mailrise.conf"]
