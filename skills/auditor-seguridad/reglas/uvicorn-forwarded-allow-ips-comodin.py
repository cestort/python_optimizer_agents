import uvicorn

# ruleid: uvicorn-forwarded-allow-ips-comodin
uvicorn.run("app.main:app", host="127.0.0.1", proxy_headers=True, forwarded_allow_ips="*")

# ok: uvicorn-forwarded-allow-ips-comodin
uvicorn.run("app.main:app", host="127.0.0.1", proxy_headers=True, forwarded_allow_ips="192.0.2.10")

# ruleid: uvicorn-forwarded-allow-ips-comodin
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")
