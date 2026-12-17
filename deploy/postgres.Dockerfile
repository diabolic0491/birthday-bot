FROM postgres:16.16-bookworm@sha256:8689d381567b857f523c0ec651a5b9143b352dc8b6c96c6823c566ba54a7458a
RUN --mount=type=bind,source=deploy/bookworm-security.sh,target=/tmp/bookworm-security.sh \
    DEBIAN_FRONTEND=noninteractive sh /tmp/bookworm-security.sh
# The official entrypoint uses gosu to drop root to postgres. Use the patched
# distro tool instead of the bundled standalone binary built with an older Go.
RUN rm -f /usr/local/bin/gosu
COPY --chmod=755 deploy/postgres-drop-privileges.sh /usr/local/sbin/gosu
