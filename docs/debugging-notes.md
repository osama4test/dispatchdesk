# Debugging notes

Problems met while building this, and how each was found. Cases 1 to 3 were real mistakes. Cases 4 and 5 are faults the sandbox creates on purpose.

## 1. One failure, reported three times

- **Seen:** an incident that had been dismissed was back, marked "seen 2 times".
- **Looked at:** the API log showed three identical reports, about three seconds apart. n8n showed a single successful run lasting six seconds. So one step was calling three times.
- **Cause:** that step had "Retry on fail" on. n8n treats a reply containing a field named `error` as a failed attempt, even with status 200. The API was echoing the incident back, including its `error` text.
- **Fix:** the API no longer returns a field with that name. A unit test and a live check both guard it.
- **Lesson:** a status of 200 and a green run don't prove a step ran once. Count the calls at the receiving end.

## 2. Zapier refused its own placeholders

- **Seen:** sign-in worked, but every other request failed.
- **Cause:** since version 17, Zapier fills `{{process.env...}}` only in plain request settings, not inside code.
- **Fix:** code now reads the address from the environment directly.

## 3. The order nobody would have noticed

- **Seen:** found by asking "what if n8n stops right here?" at each step, not by a failure.
- **Cause:** Shopify gets its answer before the courier is booked. If n8n stopped in between, Shopify would not resend and no error would be raised.
- **Fix:** the hourly sweep reports any order that should have been booked 15 minutes ago. A live check reproduces the case.

## 4. The booking worked, but the answer got lost

- **Seen:** the courier returns 504, although it did create the parcel. A simple retry would book a second one.
- **Handled by:** sending the order number as the `Idempotency-Key`. The retry gets the first parcel back.
- **Proof:** the call log shows `504`, then `201 (same parcel returned)`.

## 5. The courier renamed a field

- **Seen:** `tracking_number` became `data.trackingNumber`, still with a success status. Most flows would save an empty tracking number and carry on.
- **Handled by:** a step that checks the tracking number is really there. If not, it opens an incident that includes the courier's reply, so the new field name is visible at once.
- **In the drill:** the courier goes back to its old format before the replay. In real life you would update that step first.
