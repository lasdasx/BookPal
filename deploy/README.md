# Hosting BookPal on AWS

One small server runs `bookpal serve hound --backend bedrock` behind Caddy, which gives it HTTPS on your domain.
The chat calls Claude on Amazon Bedrock with the server's IAM role: no keys on the machine. The page is a
read-only copy of the Hound: no uploads or builds, a chat that needs an access code, and limits on questions.

## What the limits are (all in `/etc/bookpal.env`)

| Setting | Default | Meaning |
|---|---|---|
| `BOOKPAL_ACCESS_CODE` | none | The code a visitor types before the chat answers. Change it to lock out everyone who has the old one. |
| `BOOKPAL_DAILY_CAP` | 400 | Questions the whole demo answers per UTC day. This is the spending cap: AWS Budgets only warns. |
| `BOOKPAL_PER_IP` | 20 | Questions per visitor address per hour. |
| `BOOKPAL_CONCURRENT` | 4 | Answers written at the same time. |

The model, the prompt and the book are fixed on the server. The page can send only a question and a bookmark.

## Steps

1. **AWS access.** In the console (Bedrock, eu-central-1), request access to the Claude models and check their
   inference-profile ids with `aws bedrock list-inference-profiles --region eu-central-1`. Set
   `BOOKPAL_BEDROCK_SONNET` in the env file if they differ from the defaults in `bookpal/bedrock.py`.
2. **IAM role** for the server, with only this permission (replace the account and region parts with the ids from step 1):
   ```json
   {"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
     "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
     "Resource": ["arn:aws:bedrock:*:<account>:inference-profile/eu.anthropic.*", "arn:aws:bedrock:*::foundation-model/anthropic.*"]}]}
   ```
3. **Server.** Ubuntu 24.04, x86_64, t3.small, the role above attached, an Elastic IP, a security group with
   80 and 443 open to everyone and 22 open to your address only.
4. **DNS.** An A record for `bookpal.<your domain>` pointing at the Elastic IP.
5. **Copy the project** (build the viewer first, so the server needs no Node):
   ```bash
   (cd viewer && npm ci && npm run build)
   rsync -az --exclude .venv --exclude node_modules --exclude 'books/*/spoiler/cache' --exclude .git \
     ./ ubuntu@<ip>:/tmp/bookpal/ && ssh ubuntu@<ip> 'sudo mkdir -p /opt && sudo rsync -a /tmp/bookpal/ /opt/bookpal/'
   ```
6. **Settings.** On the server: `sudo cp /opt/bookpal/deploy/bookpal.env.example /etc/bookpal.env`, edit it
   (host, a real code), `sudo chmod 600 /etc/bookpal.env`.
7. `sudo bash /opt/bookpal/deploy/setup.sh`
8. **Caddy.** Put `deploy/Caddyfile` at `/etc/caddy/Caddyfile` with your host, then `sudo systemctl reload caddy`.
9. **Check.** `curl https://bookpal.<domain>/api/info?book=hound` shows `"hosted": true`; ask a question in the page.

## Running costs and tidying up

A question costs about two cents on Sonnet. After the judging, lower `BOOKPAL_DAILY_CAP`, or stop the server
(`sudo systemctl stop bookpal`) and release the Elastic IP.

Updating: copy the project again (step 5), then `sudo systemctl restart bookpal`.
