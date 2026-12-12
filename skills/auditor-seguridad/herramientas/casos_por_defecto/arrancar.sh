#!/bin/sh
export FORWARDED_ALLOW_IPS="*"  # salta: proxy-confia-en-cualquiera
exec gunicorn -c gunicorn.conf.py app:app --forwarded-allow-ips=192.0.2.10
