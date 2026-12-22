# OneNAS drive health: reads each drive's SMART data with smartctl and leaves it in /state for
# the web page. It has no network; it needs to be privileged only so smartctl can reach the disks.
FROM alpine:3.24
ARG SYSTEM=0
RUN echo "as of $SYSTEM" && apk add --no-cache smartmontools lsblk
COPY health.sh /health.sh
ENTRYPOINT ["sh", "/health.sh"]
