# Reverse proxy

`production.conf` is an HTTPS-ready template for the staging/production compose file. It routes
`customer.example.com` to Flutter Web, `admin.example.com` to the Vue portal, and
`api.example.com` to FastAPI. Replace the example hostnames before deployment and mount a real
certificate directory containing `fullchain.pem` and `privkey.pem`.

The proxy is the only published application entrypoint in `docker-compose.production.yml`.
PostgreSQL, Redis, backend, worker, and frontend services stay on the private Compose network.
The backend trusts forwarded client IPs only when the proxy address is explicitly listed in
`BACKEND_TRUSTED_PROXY_IPS`.

The staging stack uses `staging.conf.template` and substitutes `CUSTOMER_HOST`, `ADMIN_HOST`,
and `API_HOST` at container start. Certificates are mounted read-only; no certificate or private
key belongs in Git.
