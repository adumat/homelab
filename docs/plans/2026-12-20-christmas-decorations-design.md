# Christmas decorations mode — design

Status: design, awaiting review (2026-12-20)

## Goal

A seasonal mode for the Christmas lights: a set of relays that switch together, follow a weekly
schedule, and will later also follow presence. The set changes from year to year and is edited
from the Home Assistant UI, never in YAML.

Candidate relays: the five of `power-sockets` and the one of `power-outlet`. `iron-outlet` is
excluded — it powers the heater.

## Decisions

| Question | Decision |
|---|---|
| Which relays | A group edited from the HA UI, not fixed |
| Activation | Manual toggle only, no dates |
| Schedule | Several windows per day, weekly, edited from the UI |
| Presence | Wired in now behind a sensor that is always on; real presence is a separate project |
| Manual override | Holds until the next transition, then the rule applies again |
| Physical button | Drives the decorations while the mode is on; local fallback without HA |
| Grouping mechanism | HA switch-group helper (labels and on-device logic rejected) |

Labels were rejected because they give no single entity to show or toggle on a dashboard.
On-device logic was rejected because the group spans two devices and the schedule would need
a firmware build to change.

## Components

### Home Assistant helpers (UI-managed, like every other helper and automation here)

| Entity | Helper | Purpose |
|---|---|---|
| `input_boolean.christmas_mode` | Toggle | The mode itself |
| `switch.christmas_decorations` | Group → Switch | Member relays. Initial members: `switch.power_sockets_power_sockets_relay1`…`relay5` and `switch.power_outlet_power_outlet_relay`. "All entities" off, so the group is on when any member is on |
| `schedule.christmas_decorations` | Schedule | Weekly on-windows, several per day |
| `binary_sensor.anyone_home` | Template binary sensor | State `{{ true }}` for now. Named generically so other automations can use it once presence works |

### Automation "Christmas decorations – schedule"

Rule: the decorations should be on when `christmas_mode` is on **and**
`schedule.christmas_decorations` is on **and** `binary_sensor.anyone_home` is on.

Triggers — transitions only, never polling:

- any state change of `schedule.christmas_decorations`
- any state change of `input_boolean.christmas_mode`
- any state change of `binary_sensor.anyone_home`
- Home Assistant start

Action: evaluate the rule, then `switch.turn_on` or `switch.turn_off` on
`switch.christmas_decorations`. `mode: restart`.

Guard: while `christmas_mode` is off, only the mode's own on → off transition acts. Every other
trigger does nothing, so outside the season the schedule never touches relays that are in use
for something else.

Because it acts only on transitions, a manual command (dashboard, app, button) holds until the
next transition. Consequences, accepted:

- Turning the mode off switches the decorations off immediately, mid-window included.
- HA start realigns state to the rule and so discards a manual override. Restarts are rare.
- A relay added to the group mid-window catches up at the next transition, not at once.

### Automation "Christmas decorations – button"

Trigger: event `esphome.power_sockets_button`.

- `christmas_mode` on → `switch.toggle` on `switch.christmas_decorations`. Toggling a group that
  is on (any member on) turns every member off; otherwise every member on.
- `christmas_mode` off → `switch.toggle` on each of the five `power-sockets` relays, which is the
  button's behaviour today.

### Firmware — `esphome/devices/power-sockets.yaml`

The device knows nothing about Christmas; it only knows whether HA is there. On button press:

- `api.connected` → `homeassistant.event: esphome.power_sockets_button`, no local toggle
- otherwise → toggle the five relays locally, as today

Requires the ESPHome integration option *Allow the device to perform Home Assistant actions*
on the `power-sockets` config entry. Without it the event is dropped silently, so it is part of
verification, not an assumption.

`power-outlet`'s button is unchanged: it still toggles only its own relay, locally.

### Dashboard — `kubernetes/apps/home/home-assistant/app/dashboards/outlets.yaml`

A "Christmas" section with `input_boolean.christmas_mode`, `switch.christmas_decorations` and
`schedule.christmas_decorations`.

## Verification

1. Firmware compiles from the stub (remote package) and is flashed; the device reconnects.
2. With the mode off, a button press toggles the five `power-sockets` relays through HA — the
   automation trace shows the event and the mode-off branch.
3. With the mode on, a button press toggles the whole group, `power-outlet` included.
4. Fallback: with the `power-sockets` ESPHome config entry disabled in HA (so the API is
   disconnected), a press still toggles the five relays locally. Re-enable it afterwards.
5. Schedule: a test window a few minutes ahead switches the group on at its start and off at its
   end; turning the mode off mid-window switches it off at once; a manual change mid-window
   survives until the window ends.
6. Off-season: with the mode off, a window boundary leaves every relay as it was.
7. Membership: remove a relay from the group in the UI, confirm the next transition leaves it
   alone.

## Out of scope

- Reliable presence detection — `binary_sensor.anyone_home` is the seam for it.
- Date-based activation.
- Naming the relays after what they power. Useful, but independent of this design.
