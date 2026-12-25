# Runbook: when something breaks

**For:** whoever looks after the automation.

## First two minutes

1. Is the API up? Open http://127.0.0.1:8000/health
2. Is n8n up? Open http://127.0.0.1:5678/healthz
3. Open the staff page and read "Automation problems". Each line names the workflow, the step and a likely cause.
4. In n8n, open **Executions**, filter by Failed and open the red step.

## By symptom

| Symptom | Likely cause | Fix |
|---|---|---|
| Incident says **401** | Courier secret changed. An expired token fixes itself. | Update the "Courier OAuth2" credential in n8n, then Replay |
| Incident says **429** | Courier is limiting requests | Wait a minute, then Replay |
| Incident says **422** | Courier refused the details | Correct the city or address, then Replay |
| Incident says **50x** | Courier is down | Check their status, then Replay |
| **No tracking number in the reply** | Courier changed its reply format | Compare the reply in the incident with "Check courier reply" in workflow 02. Update the field name, publish, then Replay |
| **Order was never booked** | n8n stopped halfway | Replay |
| Shopify shows failed webhooks | API or n8n is down | Start it. Shopify sends failed orders again by itself for a while |
| Every order is refused with 401 | `SHOPIFY_WEBHOOK_SECRET` doesn't match | Copy it again from Shopify and restart the API |
| All chats go to staff | AI key, model name or credit problem | The reason is on the approval. Set `AI_PROVIDER=offline` and restart to keep basic replies going |
| "n8n did not accept the action" | n8n is down or workflow 04 isn't published | Start n8n, publish 04, press the button again. Nothing was changed |

## Known limits

- If the API is down, the error workflow can't record an incident. The failed run is still listed in n8n.
- An order can wait up to an hour before the sweep notices that it was never booked, or until 9am at night.
- SQLite suits one shop on one machine. Move to PostgreSQL before running more than one copy of the API.

## Routine jobs

- **Weekly:** back up the database file and the n8n folder, together with `N8N_ENCRYPTION_KEY`. Without that key the saved credentials can't be read.
- **After changing a workflow:** publish it, run `python -m scripts.drills` on a test copy, then export the JSON to `n8n/workflows`.
- **After changing the prompt or model:** run `python -m evals.run`. Don't go live below 90 percent.
- **Never** run the drills against a live shop. They place orders and break the courier.
