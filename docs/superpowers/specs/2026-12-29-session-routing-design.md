# Orchestra routing control in chat

## Behavior

Remove the live **Routing enabled** checkbox from Orchestra Settings. Keep profile settings for aliases, limits, and policy editing. Keep the simulator's preview-only switch distinct from live routing. An Orchestra chat starts with routing off. `/orchestra routing on`, `off`, `status`, and `reset` affect only that chat (`reset` returns to off). `/orchestra status` reports the chat's routing separately from orchestration and Judge gates. Turning routing off pauses new Orchestra delegation without switching to another backend or stopping active workers. Looking up, steering, and stopping workers still works; other delegation backends are unchanged. Turning routing on does not select a backend, grant any other approval, or bypass alias, provider, budget, or worker limits.

## Approach

Use the host-supplied physical session ID at Orchestra's actual routing admission. A dashboard-only change would leave the profile checkbox as hidden runtime authority. A hook-only change would not cover provider admission paths outside the hook, and the pinned provider callback currently receives the task and delegation config but no session ID. Add the smallest private host-to-Orchestra admission seam in the isolated host source. Carry the same trusted session scope through direct and bound starts, before charging a new admission; do not use model-supplied session IDs or mutate `config.yaml`. Missing or unsupported session context must refuse the new start rather than route globally. Preserve the legacy stored field for compatibility with migration and existing policy records; do not let it opt a chat into routing. Do not activate, install, publish, push, or change regular Hermes or CPA.

## Implementation and proof

1. Add the routing flag and slash command to the existing profile-local session controls. Show the effective state on status; prove independent chats, default and reset off, and unchanged policy revision.
2. Pass trusted session scope through the host's routing/admission paths, including hosted isolation. Prove an opted-in chat can make a real fixture-backed routing admission with no global enable; prove a second chat and missing-session calls cannot. Exercise a bound start with routing turned off before admission, no automatic fallback, unchanged worker controls, and untouched non-Orchestra routing.
3. Remove the Settings checkbox and any live routing setter in that panel, keep policy edit and simulator behavior, and render the existing interface with the command hint. Verify with real React and isolated pinned-host dispatch in both plugin isolation modes. Document the compatibility requirement and rollback boundary; report what the stock host can and cannot do.
