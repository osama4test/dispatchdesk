# DispatchDesk

[![tests](https://github.com/osama4test/dispatchdesk/actions/workflows/tests.yml/badge.svg)](https://github.com/osama4test/dispatchdesk/actions/workflows/tests.yml) **[Try the demo page](https://claude.ai/artifact/HPUvEaZ4iAK3aN7vhPAk4k)**

Order automation for a cash on delivery store, built on **n8n, Python, an AI agent, Make and Zapier**.

In a cash on delivery business the customer pays at the door. If the address is wrong, the order is a repeat or the customer never meant to buy, the parcel comes back and the shop pays both ways. So staff check every order by hand, message customers, type bookings into the courier's site and answer "where is my order?" all day.

DispatchDesk does the routine part and brings people in only for the decisions that need them.

![The order intake workflow in n8n](docs/images/n8n-order-intake.png)

## What it does

| Step | What happens | Built with |
|---|---|---|
| New order | Signature checked, repeats dropped, risk scored with written reasons | n8n + Python |
| Routing | Safe orders book themselves, unsure ones get a confirmation message, risky ones wait for staff | n8n |
| Courier booking | OAuth2 login, retries, and a key that stops a second parcel being booked | n8n + JavaScript |
| Customer chat | An AI agent looks up orders, confirms, changes addresses and quotes policy | Python, Claude or OpenAI format |
| Approvals | Staff decide on a web page, or through Zapier from Slack or Gmail | FastAPI + Zapier app |
| Delivery updates | Courier codes translated and passed on | Make |
| Failures | Every failed step becomes an incident with a hint and a Replay button | n8n + Python |

```mermaid
flowchart LR
  S[Shopify order] --> A[01 Order intake]
  A -->|safe| B[02 Book courier]
  A -->|unsure| M[Message customer]
  A -->|risky| Q[Staff queue]
  C[Customer message] --> G[03 AI agent] -->|confirmed| B
  G -->|cancel or upset| Q
  Q --> O[04 Operator action] --> B
  T[05 Hourly sweep] --> M
  T --> Q
  B <--> K[Courier API, OAuth2]
  K -->|status codes| X[Make] --> Q
  Q <--> Z[Zapier app]
  B -.failure.-> I[Incident + Replay] --> O
```

## Run it

**With Docker**

```
cp .env.example .env
docker compose up --build
```

**Without Docker** (Python 3.11+ and Node 24+)

```
pip install -r requirements.txt
npm install -g n8n@2.50.20
python scripts/start_local.py
```

Then open the staff page at http://127.0.0.1:8000 (passcode `demo-passcode`) and n8n at http://127.0.0.1:5678. n8n asks you to create a local owner account the first time.

Send real traffic through it, including courier failures:

```
python -m scripts.drills
```

## What has been tested

| Check | Result |
|---|---|
| Unit tests (`python -m pytest`) | 89 pass |
| Live run through n8n, with faults (`python -m scripts.drills`) | 23 of 23 pass |
| Zapier app against the live API and n8n (`cd zapier && npm install && npm test`) | 4 pass |
| Agent cases (`python -m evals.run`) | 21 of 21 with the offline stand-in |

**What is simulated, and what still needs a first run**

- The courier is a sandbox inside this repo. It has real OAuth2 and faults that can be switched on.
- Customer messages are saved to the database, not sent. A WhatsApp or SMS sender would go in `desk.send`.
- The default "AI" is an offline stand-in made of keyword rules, so the project runs free. The Claude and OpenAI connections are tested against copies of their reply formats. To score a real model, set `AI_PROVIDER`, `AI_API_KEY` and `AI_MODEL` in `.env` and run `python -m evals.run`.
- Docker and the no-Docker start are both tested on Linux by GitHub Actions. On Windows, use Docker: installing n8n through npm there is very slow.
- The Make blueprint and the Zapier app have not been loaded into live accounts yet.

## How the agent stays safe

The agent works in a loop: say the plan, call one tool, read the result, repeat. It gets at most six steps. The limits are in code, not in the prompt:

1. **It only sees the sender's own orders.** Claiming to be the admin changes nothing.
2. **It can't cancel or refund.** It can only ask staff to.
3. **Its reply is checked before sending.** If it mentions an order number, amount, tracking number or cancellation that no tool returned, the reply is dropped and staff take over.
4. **If the model is down,** the customer gets a holding reply and staff get the chat.

## Letting Make and Zapier reach your computer

Make and Zapier run in the cloud, so they can't open `127.0.0.1`. For a test, `cloudflared tunnel --url http://127.0.0.1:8000` gives a temporary public address. Before you do that, change every secret in `.env`: the demo ones are public in this repo.

## Where things are

| Folder | Contents |
|---|---|
| `n8n/workflows` | Six workflows, ready to import |
| `api` | Rules, data, approvals, incidents, OAuth2 server |
| `agent` | The loop, its tools and three model connections |
| `sandbox` | The courier API with switchable faults |
| `zapier`, `make` | Zapier app and Make blueprint, each with setup steps |
| `evals` | Fixed customer messages for scoring the agent |
| `docs` | [Process map](docs/process-map.md), [staff SOP](docs/sop-staff.md), [runbook](docs/runbook.md), [plain-English guide](docs/for-non-technical-people.md), [debugging notes](docs/debugging-notes.md) |

Built by Osama Bin Rashid with AI assistance (Claude).
