#!/bin/sh
# ruleid: uvicorn-forwarded-allow-ips-orden
uvicorn app.main:app --proxy-headers --forwarded-allow-ips '*'
# ruleid: uvicorn-forwarded-allow-ips-orden
export FORWARDED_ALLOW_IPS=*
# ok: uvicorn-forwarded-allow-ips-orden
uvicorn app.main:app --proxy-headers --forwarded-allow-ips 192.0.2.10
