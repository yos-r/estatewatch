FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends squid apache2-utils curl \
    && rm -rf /var/lib/apt/lists/*
COPY squid.conf browser.conf /etc/squid/
COPY start-squid /usr/local/bin/start-squid
ENTRYPOINT ["/usr/local/bin/start-squid"]
