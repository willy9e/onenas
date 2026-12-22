# Small helper that installs OneNAS updates you approve in the web UI.
FROM docker:27-cli
RUN apk add --no-cache git jq docker-cli-compose docker-cli-buildx
COPY updater.sh /updater.sh
CMD ["sh", "/updater.sh"]
