# Hosting BookPal on AWS

One small server runs `bookpal serve hound --backend openrouter` behind Caddy, which gives it HTTPS on your domain.
The chat calls Claude on OpenRouter with the key in the env file. The page is a
read-only copy of the Hound: no uploads or builds, a chat that needs an access code, and limits on questions.

## What the limits are (all in `/etc/bookpal.env`)

| Setting | Default | Meaning |
|---|---|---|
| `BOOKPAL_ACCESS_CODE` | none | The code a visitor types before the chat answers. Change it to lock out everyone who has the old one. |
| `BOOKPAL_DAILY_CAP` | 400 | Questions the whole demo answers per UTC day. This is the spending cap: it counts questions, so also set a limit on the key. |
| `BOOKPAL_PER_IP` | 20 | Questions per visitor address per hour. |
| `BOOKPAL_CONCURRENT` | 4 | Answers written at the same time. |

The model, the prompt and the book are fixed on the server. The page can send only a question and a bookmark.

## Steps

1. **OpenRouter key.** Create one at openrouter.ai/keys, with a spending limit, and add credit. It goes in the env file
   (step 5) as `OPENROUTER_API_KEY`; `BOOKPAL_MODEL` is `sonnet`, `haiku`, or `free` for setting things up.
2. **Server.** Ubuntu 24.04, x86_64, t3.small, an Elastic IP, a security group with
   80 and 443 open to everyone and 22 open to your address only.
3. **DNS.** An A record for `bookpal.<your domain>` pointing at the Elastic IP.
4. **Copy the project** (build the viewer first, so the server needs no Node):
   ```bash
   (cd viewer && npm ci && npm run build)
   rsync -az --exclude .venv --exclude node_modules --exclude 'books/*/spoiler/cache' --exclude .git \
     ./ ubuntu@<ip>:/tmp/bookpal/ && ssh ubuntu@<ip> 'sudo mkdir -p /opt && sudo rsync -a /tmp/bookpal/ /opt/bookpal/'
   ```
5. **Settings.** On the server: `sudo cp /opt/bookpal/deploy/bookpal.env.example /etc/bookpal.env`, edit it
   (host, a real code), `sudo chmod 600 /etc/bookpal.env`.
6. `sudo bash /opt/bookpal/deploy/setup.sh`
7. **Caddy.** Put `deploy/Caddyfile` at `/etc/caddy/Caddyfile` with your host, then `sudo systemctl reload caddy`.
8. **Check.** `curl https://bookpal.<domain>/api/info?book=hound` shows `"hosted": true`; ask a question in the page.

## Running costs and tidying up

A question costs about two cents on Sonnet. After the judging, lower `BOOKPAL_DAILY_CAP`, or stop the server
(`sudo systemctl stop bookpal`) and release the Elastic IP.

Updating: copy the project again (step 4), then `sudo systemctl restart bookpal`.
