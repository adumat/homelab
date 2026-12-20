# Christmas decorations mode — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Christmas mode in Home Assistant that switches a UI-editable group of relays on a weekly schedule, gated by a presence seam, with the `power-sockets` button driving the group.

**Architecture:** Four UI helpers (toggle, switch group, schedule, template binary sensor) and two UI automations live in Home Assistant, as every other helper and automation here does. The `power-sockets` firmware forwards its button to HA as an event when HA is connected and falls back to local toggling otherwise. The Outlets dashboard, which is in git, gains a Christmas section.

**Tech Stack:** Home Assistant (helpers + automations via the `ha_mcp` tools), ESPHome 2026.11.3 (remote package in `esphome/devices/`), Flux-deployed dashboard ConfigMap.

**Spec:** [2026-12-20-christmas-decorations-design.md](2026-12-20-christmas-decorations-design.md)

---

## Facts this plan relies on (verified 2026-12-20)

| Fact | Value |
|---|---|
| power-sockets relays | `switch.power_sockets_power_sockets_relay1` … `relay5` |
| power-outlet relay | `switch.power_outlet_power_outlet_relay` |
| power-sockets ESPHome config entry | `01KBT25R9KNDQYMGSA5EKNMKFM` |
| ESPHome event names | must start with `esphome.` (validated at config time) |
| `api.connected` | accepts `state_subscription_only: true`, which counts only clients subscribed to states — i.e. HA, not the dashboard's log viewer |
| Dashboard deploy | `dashboards/*.yaml` → ConfigMap → reloader restarts the HA pod |
| ESPHome pod | `kubectl get pod -n home -o name \| /usr/bin/grep esp-home` (name changes on restart) |

## Order matters

The firmware (Task 5) must not ship before the button automation (Task 3) and the
`allow_service_calls` option (Task 4) exist: once flashed, a press while HA is connected does
nothing locally, so without them the button goes dead.

## File map

| File | Change |
|---|---|
| HA: 4 helpers, 2 automations | created through `ha_mcp` tools, not in git |
| `esphome/devices/power-sockets.yaml` | button `on_press` forwards to HA, local fallback |
| `kubernetes/apps/home/home-assistant/app/dashboards/outlets.yaml` | Christmas section at the top |

---

### Task 1: Helpers

**Files:** none (Home Assistant).

- [ ] **Step 1: Mode toggle**

```
ha_config_set_helper(helper_type="input_boolean", name="Christmas mode",
                     icon="mdi:pine-tree", config={"initial": false})
```

Expected: `input_boolean.christmas_mode` exists, state `off`.

- [ ] **Step 2: Presence seam**

```
ha_config_set_helper(helper_type="template", menu_choice="binary_sensor",
                     config={"name": "Anyone home", "state": "{{ true }}"},
                     icon="mdi:home-account")
```

Expected: `binary_sensor.anyone_home` exists, state `on`.

- [ ] **Step 3: Relay group**

```
ha_config_set_helper(helper_type="group", menu_choice="switch",
                     icon="mdi:string-lights",
                     config={"name": "Christmas decorations",
                             "entities": ["switch.power_sockets_power_sockets_relay1",
                                          "switch.power_sockets_power_sockets_relay2",
                                          "switch.power_sockets_power_sockets_relay3",
                                          "switch.power_sockets_power_sockets_relay4",
                                          "switch.power_sockets_power_sockets_relay5",
                                          "switch.power_outlet_power_outlet_relay"],
                             "all": false, "hide_members": false})
```

If the flow returns a form with different field names, answer it with these values under its
names. Expected: `switch.christmas_decorations` exists and its `entity_id` attribute lists the
six relays.

- [ ] **Step 4: Schedule**

A starting window the user then edits in the UI: every day 17:00–23:30.

```
ha_config_set_helper(helper_type="schedule", name="Christmas decorations",
                     icon="mdi:calendar-clock",
                     config={"monday":    [{"from": "17:00:00", "to": "23:30:00"}],
                             "tuesday":   [{"from": "17:00:00", "to": "23:30:00"}],
                             "wednesday": [{"from": "17:00:00", "to": "23:30:00"}],
                             "thursday":  [{"from": "17:00:00", "to": "23:30:00"}],
                             "friday":    [{"from": "17:00:00", "to": "23:30:00"}],
                             "saturday":  [{"from": "17:00:00", "to": "23:30:00"}],
                             "sunday":    [{"from": "17:00:00", "to": "23:30:00"}]})
```

Expected: `schedule.christmas_decorations` exists; its state is `on` between 17:00 and 23:30,
`off` otherwise.

- [ ] **Step 5: Read back**

`ha_search(query="christmas", result_fields=["entity_id","state"])` and
`ha_get_state("binary_sensor.anyone_home")`. Expected: the four entities with the names above.
If HA appended `_2` to any id, a helper with that name already existed — stop and resolve it
before continuing, because every later task uses these exact ids.

### Task 2: Schedule automation

**Files:** none (Home Assistant).

- [ ] **Step 1: Create it**

```
ha_config_set_automation(config={
  "alias": "Christmas decorations – schedule",
  "description": "Decorations on while Christmas mode, a schedule window and presence all hold. Acts only on transitions, so a manual change holds until the next one. While the mode is off only its own off-transition acts, so the schedule never touches the relays off-season.",
  "mode": "restart",
  "triggers": [
    {"trigger": "state", "entity_id": "schedule.christmas_decorations", "to": ["on", "off"]},
    {"trigger": "state", "entity_id": "binary_sensor.anyone_home", "to": ["on", "off"]},
    {"trigger": "state", "entity_id": "input_boolean.christmas_mode", "to": ["on", "off"], "id": "mode"},
    {"trigger": "homeassistant", "event": "start"}
  ],
  "conditions": [
    {"condition": "or", "conditions": [
      {"condition": "state", "entity_id": "input_boolean.christmas_mode", "state": "on"},
      {"condition": "trigger", "id": "mode"}
    ]}
  ],
  "actions": [
    {"if": [
       {"condition": "state", "entity_id": "input_boolean.christmas_mode", "state": "on"},
       {"condition": "state", "entity_id": "schedule.christmas_decorations", "state": "on"},
       {"condition": "state", "entity_id": "binary_sensor.anyone_home", "state": "on"}
     ],
     "then": [{"action": "switch.turn_on", "target": {"entity_id": "switch.christmas_decorations"}}],
     "else": [{"action": "switch.turn_off", "target": {"entity_id": "switch.christmas_decorations"}}]}
  ]
})
```

`to: ["on", "off"]` matters: the schedule's attributes (`next_event`) change on their own, and a
bare state trigger would fire on them, re-asserting the rule and wiping manual overrides.

Fix every `best_practice_warnings` entry before moving on.

- [ ] **Step 2: Off-season guard (spec verification 6)**

With the mode `off`, turn `switch.power_sockets_power_sockets_relay1` on by hand, then change
the schedule so a window starts within 2 minutes (`ha_config_set_helper(helper_type="schedule",
helper_id="schedule.christmas_decorations", config={<today>: [{"from": "<now+2m>", "to": "<now+4m>"}]})`).
After the window starts, expected: `relay1` still `on`, and the automation's last trace
(`ha_get_automation_traces`) shows the condition failed. Turn `relay1` back off.

- [ ] **Step 3: Rule and override (spec verification 5)**

Turn the mode `on`. Set a window `now+2m` → `now+5m`.

1. At the window start: every group member `on`.
2. Turn `relay2` off by hand mid-window: it stays off until the window ends.
3. At the window end: every member `off`.
4. Set a new window `now+1m` → `now+10m`; once on, turn the mode `off`: every member `off` at once.

Record pass/fail for each.

- [ ] **Step 4: Restore the schedule**

Put back every day 17:00–23:30 (Task 1 Step 4 config) and leave the mode `off`.

### Task 3: Button automation

**Files:** none (Home Assistant).

- [ ] **Step 1: Create it**

```
ha_config_set_automation(config={
  "alias": "Christmas decorations – button",
  "description": "The power-sockets button, forwarded as an event while HA is connected. Mode on: toggle the decorations group. Mode off: toggle the five power-sockets relays, the button's original behaviour.",
  "mode": "single",
  "triggers": [{"trigger": "event", "event_type": "esphome.power_sockets_button"}],
  "actions": [
    {"if": [{"condition": "state", "entity_id": "input_boolean.christmas_mode", "state": "on"}],
     "then": [{"action": "switch.toggle", "target": {"entity_id": "switch.christmas_decorations"}}],
     "else": [{"action": "switch.toggle", "target": {"entity_id": [
       "switch.power_sockets_power_sockets_relay1",
       "switch.power_sockets_power_sockets_relay2",
       "switch.power_sockets_power_sockets_relay3",
       "switch.power_sockets_power_sockets_relay4",
       "switch.power_sockets_power_sockets_relay5"]}}]}
  ]
})
```

- [ ] **Step 2: Test without the device**

Fire the event from HA (`ha_call_event(event_type="esphome.power_sockets_button")`):

1. Mode `off`: the five power-sockets relays flip; `power-outlet` unchanged. Fire again to flip
   them back.
2. Mode `on`, group all off: every member `on`. Fire again: every member `off`.

Leave the mode `off`.

### Task 4: Let power-sockets send events

**Files:** none (Home Assistant).

- [ ] **Step 1: Read the options form**

`ha_get_integration(entry_id="01KBT25R9KNDQYMGSA5EKNMKFM", include_flow="options")`.
Expected: a field `allow_service_calls` (label "Allow the device to perform Home Assistant
actions"), currently `false`.

- [ ] **Step 2: Enable it**

`ha_set_integration(entry_id="01KBT25R9KNDQYMGSA5EKNMKFM", config={"allow_service_calls": true})`,
answering any further form with its current values. Re-read: expected `true`.

### Task 5: Firmware

**Files:** Modify `esphome/devices/power-sockets.yaml` (the `binary_sensor` block).

- [ ] **Step 1: Replace the button's `on_press`**

```yaml
binary_sensor:
  - platform: gpio
    pin:
      number: GPIO1
      mode: INPUT_PULLUP
      inverted: true
    name: "Power sockets Button"
    on_press:
      - if:
          condition:
            # Only HA subscribes to states; the dashboard's log viewer is also an
            # API client and must not count, or the button dies while logs are open.
            api.connected:
              state_subscription_only: true
          then:
            - homeassistant.event:
                event: esphome.power_sockets_button
          else:
            - switch.toggle: relay1
            - switch.toggle: relay2
            - switch.toggle: relay3
            - switch.toggle: relay4
            - switch.toggle: relay5
```

- [ ] **Step 2: Compile the working copy before committing**

```sh
P=$(mise exec -- kubectl get pod -n home -o name | /usr/bin/grep esp-home)
mise exec -- kubectl exec -i -n home "$P" -c app -- sh -c 'cat > /config/.esphome/ps-device.yaml' < esphome/devices/power-sockets.yaml
mise exec -- kubectl exec -n home "$P" -c app -- sh -c 'cd /config && cat > ps-test.yaml <<EOF
substitutions:
  api_key: !secret power_sockets_api_encryption
  ota_password: !secret power_sockets_ota_password
  wifi_ssid: !secret wifi_ssid
  wifi_password: !secret wifi_password
  fallback_password: !secret fallback_hotspot_password
packages:
  device: !include .esphome/ps-device.yaml
EOF
esphome compile ps-test.yaml 2>&1 | grep -E "error|ERROR|Successfully"; rm -f ps-test.yaml .esphome/ps-device.yaml'
```

Expected: `INFO Successfully compiled program.` Never print the full `esphome config`: it
resolves secrets in plaintext.

- [ ] **Step 3: Commit and push**

```bash
git add esphome/devices/power-sockets.yaml
git commit -m "feat(esphome): forward the power-sockets button to Home Assistant"
git pull --rebase --autostash origin main && git push origin main
```

Body: the button now sends `esphome.power_sockets_button` while HA is connected and toggles the
five relays locally otherwise.

- [ ] **Step 4: Compile from the stub and flash**

The stub uses `refresh: 0s`, so it pulls the pushed commit. Compile:
`esphome compile power-sockets.yaml` in `/config` → `Successfully compiled`. Then flash OTA:
`esphome upload power-sockets.yaml --device power-sockets.lan`. Flashing is the user's call —
ask before running it. Expected afterwards: HA device `sw_version` shows the new build time,
all eight entities available.

- [ ] **Step 5: Physical test (spec verifications 2–4)** — needs someone at the strip

1. Mode `off`: press → the five relays flip, the automation trace shows the `else` branch.
2. Mode `on`: press → the whole group flips, `power-outlet` included.
3. Fallback: `ha_set_integration(entry_id="01KBT25R9KNDQYMGSA5EKNMKFM", enabled=false)`, press →
   the five relays flip locally. Then `enabled=true` and confirm the entities come back.

Leave the mode `off` and every relay as found.

### Task 6: Dashboard

**Files:** Modify `kubernetes/apps/home/home-assistant/app/dashboards/outlets.yaml` (insert at the
top of `cards:`, before `# --- Iron Outlet ---`).

- [ ] **Step 1: Add the section**

```yaml
      # --- Christmas ---
      - type: markdown
        content: "# Christmas"
      - type: horizontal-stack
        cards:
          - type: tile
            entity: input_boolean.christmas_mode
            name: Christmas mode
          - type: tile
            entity: switch.christmas_decorations
            name: Decorations
      - type: tile
        entity: schedule.christmas_decorations
        name: Schedule
      - type: tile
        entity: binary_sensor.anyone_home
        name: Anyone home
```

- [ ] **Step 2: Validate**

```bash
mise exec -- pre-commit run --files kubernetes/apps/home/home-assistant/app/dashboards/outlets.yaml
mise exec -- flate test all --path ./kubernetes/flux/cluster
```

Expected: hooks pass; `flate` exits 0.

- [ ] **Step 3: Commit and push**

```bash
git add kubernetes/apps/home/home-assistant/app/dashboards/outlets.yaml
git commit -m "feat(home-assistant): add a Christmas section to the Outlets dashboard"
git pull --rebase --autostash origin main && git push origin main
```

The ConfigMap change restarts the HA pod through reloader. That restart is also a free check of
the `homeassistant start` trigger: the schedule automation's trace must show it ran and, with the
mode off, stopped at the condition.

- [ ] **Step 4: Verify**

Wait for the pod to be Ready
(`mise exec -- kubectl rollout status deploy/home-assistant -n home`), then confirm the Outlets
dashboard shows the Christmas section with four live tiles.

### Task 7: Membership (spec verification 7)

- [ ] **Step 1:** Remove `switch.power_sockets_power_sockets_relay5` from the group via
  `ha_config_set_helper(helper_type="group", helper_id=<entry id from ha_get_integration(domain="group")>, config={"entities": [<the other five>]})`.
- [ ] **Step 2:** Mode `on`, window `now+2m` → `now+4m`. At the start: the five members `on`,
  `relay5` untouched.
- [ ] **Step 3:** Restore: add `relay5` back, schedule back to 17:00–23:30 daily, mode `off`,
  every relay off.

### Task 8: Close out

- [ ] **Step 1:** Set the spec's status line to `Status: implemented (<date>)` and move both
  files to `docs/plans/done/`; commit as `docs: mark the Christmas decorations design done`.
- [ ] **Step 2:** Report to the user: what passed, what was skipped (e.g. physical test if
  nobody was at the strip), and that the 17:00–23:30 window is a placeholder for them to edit.
