# Optional mailbox integration

The connector is opt-in. It loads the mailbox project's `client.py` and maps each authenticated mailbox peer to a Neo person. Neo still checks that person's access. Do not put keys in the repository. A reply from a peer is untrusted data; Neo marks its text accordingly. A pending, refused or denied envelope is not an answer.

## Inputs

Set `NEO_MAILBOX_CONFIG` to a JSON file readable by the Neo process. The following values are placeholders, not working credentials:

```json
{
  "client_path": "/path/to/mailbox/client.py",
  "url": "https://mailbox.example.invalid",
  "key_file": "/path/to/private/mailbox-key",
  "state_file": "/path/to/private-directory/mailbox-state.sqlite",
  "bindings": {"peer-name": "U123456"}
}
```

- `client_path`: absolute path to the compatible mailbox Python client, including its dependencies.
- `url`: mailbox base URL accepted by that client.
- `key_file`: private key file read by the client; use the mailbox project's instructions for its permissions and format.
- `state_file`: connector SQLite file. Its existing parent must be owned by the Neo user and mode `0700`. A new state file is mode `0600`; an existing file must be owned by that user, mode `0600`, and have one link.
- `bindings`: mailbox peer names mapped to Neo person IDs. The mailbox authenticates the peer; Neo checks the mapped person's access.

The normal Neo configuration, dependencies, and access controls still apply. Connector startup fails if the checkout HEAD is not the reviewed base `494d1b8ffc55209b5317d3e46bb194c862c31aef`. It expects the integration applied as a patch on that base, not a checkout of the integration commit.

## Local setup and rollback

Use a separate test checkout and isolated mailbox with synthetic identities and throwaway keys. Do not point this procedure at a live service. Replace the placeholders with local test paths and the reviewed integration commit ID:

```sh
# From a repository containing the reviewed integration commit:
git diff 494d1b8ffc55209b5317d3e46bb194c862c31aef <integration-commit> --binary > /path/to/test/neo-mailbox.patch
# In a separate clean test checkout:
git checkout --detach 494d1b8ffc55209b5317d3e46bb194c862c31aef
git apply --check /path/to/test/neo-mailbox.patch
git apply /path/to/test/neo-mailbox.patch
mkdir -m 700 /path/to/test/private
# Create a private config JSON with the inputs above and synthetic test values.
chmod 600 /path/to/test/config.json
NEO_MAILBOX_CONFIG=/path/to/test/config.json python app.py
```

Install Neo and mailbox-client dependencies in the test environment first, and supply Neo's normal configuration through its documented test setup. Neo's full startup needs its normal external services; substitute local test doubles for an offline check. Stop the foreground process with Ctrl-C. Before rollback, resolve or record pending requests; stopping Neo does not undo messages already accepted by a mailbox.

To roll back in that same clean test checkout, stop Neo, unset `NEO_MAILBOX_CONFIG` in the launcher, verify `git apply --reverse --check /path/to/test/neo-mailbox.patch`, then run `git apply --reverse /path/to/test/neo-mailbox.patch`. Preserve the private state and keys until their owner decides what to do with them. Restore any helper or environment changes made by the local launcher. Start the prior Neo version by its usual method. The patch includes this document; reversing it removes this file from that test checkout.

Inside an authorized Neo run, `neo-ask --mailbox <peer> --tried "what I checked" "question"` returns a request ID. Use `neo-ask --mailbox-result <request-id>` to check it. If a send times out, retain and check the returned ID rather than creating a new request.
