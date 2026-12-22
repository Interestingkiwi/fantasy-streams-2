# Connecting the Yahoo Fantasy API

For the Yahoo Live page (`/yahoo/`). League Home needs none of this.

1. **Create a new app** at https://developer.yahoo.com/apps/. An app made before
   your developer account had the Fantasy permission never picks it up.
   - Client type: Confidential Client
   - Redirect URI: the site's address plus `/callback`, over https. Self-hosted,
     that is `https://<desktop>.<tailnet>.ts.net/callback`.
   - API Permissions: Fantasy Sports, Read
2. **Send Yahoo the app's Client ID** at
   https://sports.yahoo.com/developer/application-confirmation/. Yahoo switches
   the app on some time after that.
3. **Set the keys** in `.env.selfhost`:
   - `YAHOO_CONSUMER_KEY`: the Client ID
   - `YAHOO_CONSUMER_SECRET`: the Client Secret
   - `YAHOO_REDIRECT_URI`: exactly the Redirect URI from step 1
   - `YAHOO_SCOPE`: leave it out
4. **Apply them:** `docker compose up -d --build web`
5. Open `/yahoo/` and select **Connect Yahoo**.

## If it does not work

`docker compose logs --tail 100 web` has Yahoo's full answer to a failed call.

| What you see | What it means |
|---|---|
| Yahoo's page says the redirect URI is invalid | Step 1's Redirect URI and `YAHOO_REDIRECT_URI` differ somewhere, even by a slash |
| "refused the fantasy data" | The app is an old one, lacks the permission, or Yahoo has not switched it on yet. Refresh tries again, no need to reconnect |
| `invalid_scope` | `YAHOO_SCOPE` is set to something the app does not allow. Remove it |
