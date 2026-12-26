# Local operator privacy

Porchlight is a single-operator tool. The checkout contains no shared OAuth client, access token, analytics database or remote telemetry. Do not expose the dashboard to the public internet. Other people with access to the same operating system account or loopback interface may be able to operate it.

Connecting to YouTube is optional. Use of YouTube features is subject to the [YouTube Terms of Service](https://www.youtube.com/t/terms) and [Google Privacy Policy](https://policies.google.com/privacy). Upload access identifies the channel and sends the approved video, title, description, settings and release time to Google. Analytics access retrieves read-only reports. Optional trend search sends a fixed town-roleplay query with an API key. Search titles and reports stay in memory and are never training data. Editorial notes are local user input. Never paste sensitive material or raw channel metrics into those notes.

Credentials are stored under ~/.config/porchlight with owner-only access. Credentials remain until disconnected. Job files live under the configured state directory. Temporary upload records, channel selections and video IDs are removed after 28 days when cleanup next runs. Start the dashboard regularly or run the cleanup command below daily when relying on the CLI. In a dormant installation remove the data before taking it offline. Scripts, source notes, media, cost records and direction persist until the operator deletes them.

~~~bash
porchlight cleanup
porchlight disconnect
~~~

Disconnect attempts to revoke tokens, clears local authorization and removes transfer and approval files. Stop any active upload first. Also review [Google account permissions](https://myaccount.google.com/permissions). Disconnecting has no effect on videos at YouTube. Use YouTube Studio for those. Stop the worker and dashboard before deleting a local state directory or Docker volume through your normal file controls. Remove downloaded OAuth client files separately.

The first speech setup downloads public model files from Hugging Face. Optional Ollama receives the fictional brief, original character notes, related stories and creative direction at localhost. Only run trusted local models. Google, GitHub, Hugging Face, operating system packages and any host you choose operate under their own terms. If offering the app to other people, implement access controls, a current published privacy policy with a real contact, revocation handling, automatic retention enforcement and any required verification before launch.
