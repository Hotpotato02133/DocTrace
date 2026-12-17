# Deploying the free demo

The demo runs on [Render](https://render.com)'s free plan using `render.yaml`.

**Cost:** $0, provided you never add a payment method. Without one, Render suspends free
services that pass a monthly limit instead of billing for them. Limits checked on
2026-12-17: 750 running hours and 5 GB of bandwidth a month.

## Before you start

1. Merge the code to `main`; Render deploys from there.
2. In [Google AI Studio](https://aistudio.google.com/apikey), create a separate API key for the
   demo, in a project **without billing enabled**. Then Gemini can't charge you either: it
   refuses requests past its free quota.

## Deploy

1. Sign up at Render with your GitHub account. Skip any prompt to add a card.
2. Choose **New > Blueprint** and select this repository.
3. Paste the demo key when asked for `GEMINI_API_KEY`, then apply.
4. When the deploy finishes, open the `onrender.com` URL, choose **Try it as a guest**, load
   the sample document, and ask a question.

Later pushes to `main` deploy automatically once CI passes.

## What to expect

- **Sleep:** the server stops after 15 minutes without visitors. The next visit waits about a
  minute or more while it starts.
- **Data resets:** accounts, chats, and documents are erased whenever it stops or redeploys.
  The app shows visitors a notice.
- **Speed:** the free plan has a tenth of a CPU, so a 20-page document takes
  over a minute to index. Longer ones are refused (`MAX_CHUNKS_PER_DOCUMENT`).
- **Daily limit:** all visitors share `DAILY_QUERY_LIMIT` questions a day. The count is kept in
  memory, so it also resets on restart; Gemini's own free quota is the firm limit.
