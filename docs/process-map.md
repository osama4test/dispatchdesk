# Process map: from order to delivery

Based on how a small cash on delivery shop typically works. Order volumes and times are left blank on purpose. Measure them in your own shop before claiming a saving.

## Before

```mermaid
flowchart TD
  A[Order email arrives] --> B[Staff copy it to a sheet]
  B --> C[Call or message the customer]
  C -->|no answer| C
  C -->|yes| D[Type the booking into the courier site]
  D --> E[Copy the tracking number back]
  E --> F[Message the customer]
  F --> G[Answer 'where is my order?']
```

| Problem | Why it happens | What it costs |
|---|---|---|
| Same order booked twice | Two people work from one sheet | Two parcels, one payment |
| Repeat refusers get served again | Nobody checks their history | Return postage every time |
| Unanswered orders are forgotten | No reminder, no deadline | Lost sales |
| Wrong amount on a paid order | Typed by hand | Customer charged twice |
| Courier site is down | Staff wait, then forget | Late parcels |

## After

| Step | Who does it now | Rule |
|---|---|---|
| Check the order | Automatic | Bad signature refused, repeats dropped |
| Decide the risk | Automatic, with reasons | 0 to 29 books itself, 30 to 59 asks the customer, 60 and up goes to staff |
| Confirm with customer | Automatic, two reminders | After that, staff decide |
| Book the courier | Automatic | One order number, one parcel, however many retries |
| Answer routine questions | AI agent | Hands over when unsure |
| Cancel an order | **A person** | The agent can only ask |
| Fix a failed booking | **A person presses Replay** | The hint says what to check first |

## Risk points

| Sign | Points |
|---|---|
| Each earlier refused parcel | 30 |
| Address under 15 characters or without a number | 30 |
| City not on the courier's list | 30 |
| First cash on delivery order from this number | 30 |
| Cash on delivery order of Rs 15,000 or more | 20 |
| Invalid mobile number, or same item within 24 hours | Straight to staff |

The points are a starting guess. After a month, compare refused orders with their scores and adjust `api/risk.py`.

## Why three automation tools

One would do for a real shop. Each is used here where it fits best:

- **n8n** runs the core because it can be self-hosted, holds long branching flows and lets code sit next to visual steps.
- **Make** handles the small translate-and-forward job from the courier.
- **Zapier** gives staff approvals inside apps they already use, with no training.
