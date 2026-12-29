# Direct requests

Use the project's authenticated client or the bundled Node.js 18+ client.
Run helpers from the skill directory. Only `scripts/request.mjs` sends requests.

The bundled client signs each request with a short-lived JWT. Set `ASC_KEY_ID`
and `ASC_PRIVATE_KEY_PATH` through the environment. Set `ASC_ISSUER_ID` for
a team key and leave it unset for an individual key. Keep the private key
in a secret store or protected file. [Apple's JWT guide](https://developer.apple.com/documentation/appstoreconnectapi/generating-tokens-for-api-requests)

From the skill directory, substitute the actual bundle ID.

```sh
node scripts/request.mjs GET '/v1/apps?filter[bundleId]=com.example.app&fields[apps]=name,bundleId'
```

Match the returned bundle ID and use its `data[].id`. If absent, check the
team and key access. A first release needs an app record on the Connect
website. [Apple's app records](https://developer.apple.com/documentation/appstoreconnectapi/apps)

For POST or PATCH, pass a JSON body file after the resource path. Pipe
sensitive responses directly to the next tool or use protected temporary files.
For a saved plan, `node scripts/check-plan.mjs OPENAPI.json PLAN.json` checks
methods and paths against [Apple's OpenAPI specification](https://developer.apple.com/sample-code/app-store-connect/app-store-connect-openapi-specification.zip).
Check required fields and writable relationships in the schema separately.

Use Apple's error code, detail and field pointer. For 401 check the key,
token and clock. For 403 check role and app access. For 429 respect the retry
delay. Identify any website-only action such as agreement acceptance and
resume dependent work once the account shows the change.
