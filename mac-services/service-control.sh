#!/bin/sh
# Preserve the exact sudoers command; status has no input or mutation surface.
if [ "$#" -eq 1 ] && [ "$1" = status ]; then
    exec /usr/local/libexec/artemlab-service-status
fi
exec /opt/local/bin/python3.12 -I -B /usr/local/libexec/artemlab-services.py "$@"
