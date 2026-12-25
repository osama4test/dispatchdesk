# Zapier: approvals where staff already are

A private Zapier app with OAuth2 sign-in.

- **Trigger, New Approval Needed:** an order, cancellation or chat needs a person.
- **Action, Decide Approval:** approve or reject it. n8n then books or cancels.
- **Search, Find Order:** look up an order by number.

**Status:** passes Zapier's own definition check, and its tests run against the live API and n8n. It has not been pushed to a Zapier account yet.

## Test it

Start DispatchDesk first, then:

```
npm install
npm test
```

## Put it in your Zapier account

1. `npm install -g zapier-platform-cli` then `zapier-platform login`
2. `zapier-platform register "DispatchDesk"` then `zapier-platform push`
3. Set the three values the app reads:
   `zapier-platform env:set 1.0.0 BASE_URL=https://YOUR-PUBLIC-URL CLIENT_ID=zapier CLIENT_SECRET=YOUR-SECRET`
4. Set `ZAPIER_CLIENT_SECRET` to the same secret in DispatchDesk's `.env`.
5. Build a Zap: New Approval Needed, then a Slack or Gmail message.
