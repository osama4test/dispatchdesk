# Make: courier updates

The courier sends short codes. This scenario turns them into words DispatchDesk understands and passes them on.

| Courier code | Meaning | What DispatchDesk does |
|---|---|---|
| OFD | Out for delivery | Updates the order |
| DLV | Delivered | Closes the order. The next order from this customer can book itself |
| RTO | Refused, coming back | Closes the order and raises the customer's risk score |
| NDR | Could not deliver | Asks staff to call the customer |
| Anything else | New code | Opens an incident, so an unknown code is never dropped silently |

**Status: not yet imported into a Make account.** The API steps it calls are covered by tests. The blueprint itself still needs its first import.

## Set it up

1. In Make, create a scenario, open the three-dot menu and choose Import Blueprint. Pick `courier-updates.blueprint.json`.
2. Click the webhook module, create a webhook and copy its address.
3. In both HTTP modules, replace `YOUR-PUBLIC-URL` and `YOUR-OPS-API-KEY`. Make runs in the cloud, so it needs a public address. See "Letting Make and Zapier reach your computer" in the main README.
4. Click Run once, then send a test:

   ```
   curl -X POST YOUR-MAKE-WEBHOOK -H "content-type: application/json" -d '{"cn": "SB40000101", "code": "DLV"}'
   ```

5. Turn on "Store incomplete executions" in the scenario settings. If DispatchDesk is offline, Make then keeps the update so you can run it again.
