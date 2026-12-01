# Windows provisioning approval reuse

Native startup checks filesystem permissions every time a role starts. Previously, any drift required a new elevated provisioning process, even immediately after the user approved the same workspace. For example, an additional read ACE on the workspace makes its descriptor differ from the shipped policy and triggers provisioning again.

After successful ACL and WFP provisioning, Sandbox Manager now negotiates an optional repair lease on the original authenticated pipe. The elevated broker stays available for **15 minutes and at most 32 repairs**. Repairs do not extend the deadline. No extra user action is needed within that period for the same approved configuration.

## Boundaries

- The lease exists only in the current Sandbox Manager process. App exit, manager restart, pipe disconnect, expiry or exhaustion ends it. It does not survive reboot or app restart.
- The owner, broker path, path-set digest and ACL-plan digest bind the Python cache. A changed binding closes it. Explicit tier-identity provisioning always uses fresh elevation.
- The Rust broker independently enforces the fixed deadline and repair count. A repair carries no payload: only the original path set and ACL plan can be reapplied. Repeated retain requests, replacement plans and WFP updates are not accepted in the lease phase.
- Every repair runs the existing ownership, authorization, reparse-point, coverage and shipped-policy checks. Startup DACL validation is unchanged. No timer bypasses those checks.
- The original pipe remains pinned to the original broker process. Existing owner binding, HMAC verification, nonce replay protection, frame-size limits and a bounded frame count remain enforced. There is no reconnect endpoint, persistent service, scheduled task, saved administrator password or disk approval token.
- The broker can finish a repair admitted before expiry. It does not accept another request after expiry.
- A repair failure closes the lease and surfaces the error, without silently launching a replacement UAC prompt. A later provisioning attempt can request fresh approval.
- Older brokers that do not support retain negotiation still complete one-shot provisioning. A skipped or failed WFP installation does not create a reusable lease.

Existing persisted provisioning markers still avoid UAC when permissions already match. Expiry alone does **not** trigger a prompt; another privileged repair must actually be needed.

## Validation

Python regression tests: `host/sandbox_manager/tests/test_provision_lease.py` — 12 passing tests for binding changes, expiry, cleanup, bounded reuse, rejection, wire authentication and no second elevation during reuse.

Native provisioning tests: 73 passing tests, including seven new lease cases. Five exercise real Windows named pipes with a stand-in repair operation: repeated repairs on one connection, independent broker expiry with a connected owner, rejected renewal, rejected replacement plans and the 32-repair bound.

The public snapshot references 17 absent test modules outside provisioning, so its full `cargo test --lib` cannot compile unchanged. The 73-test provisioning subset was run from a temporary source copy excluding only those missing declarations; the production source was not altered to suppress them. This is not a full native-suite result. The production broker builds from the actual preview checkout.

Live desktop validation: after manual UAC approval, the rebuilt application retained a 900-second lease and reached Ready. A subsequent normal runtime convergence returned Ready without another prompt. Telegram image OCR and document reading also completed using the local model. This does not verify repair reuse under forced ACL drift: that end-to-end prompt-count check remains pending. Unit and pipe tests do not claim to automate or approve Windows security dialogs.
