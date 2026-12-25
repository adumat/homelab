# Home automation

Home Assistant runs in the cluster (`kubernetes/apps/home/home-assistant`). Helpers, persons,
zones and automations are managed from its UI, not from git; dashboards are in git under
`app/dashboards/`.

## Presence

### How it works

```
person.<id>  ──►  binary_sensor.<name>_home   (template, own Delay off)
                       │
      ┌────────────────┴────────────────┐
binary_sensor.household_home    binary_sensor.visitors_home   (group, any member on)
      └────────────────┬────────────────┘
             binary_sensor.anyone_home                          (group, any member on)
```

Automations use the level they need: a single person, the household only, or anyone.

Each `person` is fed by up to two trackers:

- **Companion App (GPS)**: household members only. Home when inside `zone.home`.
- **UniFi Network (Wi-Fi)**: every tracked phone, through the HA integration against the
  in-cluster controller. Home while the phone is associated with any home SSID (there is no
  SSID filter: visitors join the guest SSID); away 300 s after it was last seen.

HA's person rule: while a Wi-Fi tracker says home, the person is home; otherwise GPS decides.
So Wi-Fi gives a fast arrival and holds through GPS jitter at home, but it also delays a
departure: GPS leaving the zone does not count until the phone drops off Wi-Fi, 300 s after it
was last seen. Expect a departure to register 5 to 10 minutes after leaving.

The grace period is per person, as the template sensor's *Delay off*: 0 for household members
(GPS plus the UniFi timeout already give ~5 minutes), 10 minutes for visitors, whose phones are
seen over Wi-Fi only and may drop it while asleep. The groups add no delay.

The UniFi integration creates trackers only for the clients selected in its options, and uses
a dedicated local *View Only* controller account. Phones that live in the house as devices
(cameras, panels) are not persons and are not tracked.

### Consumers

| Automation | Uses | Effect |
|---|---|---|
| Christmas decorations schedule | `anyone_home` | Decorations only while someone is home |
| HVAC schedule | `anyone_home` | A schedule block starts a floor only while someone is home. After 30 minutes of empty house both floors go off, circuits started by hand included, unless the HVAC Auto Off timer is running (it then decides when they stop); on return, floors inside an active block come back on |

A false away therefore turns the heating off; check this table before changing a grace period
or a group.

### Failure modes

| Case | Effect |
|---|---|
| A visitor's phone sleeps off Wi-Fi longer than its grace period | False away; raise that person's Delay off |
| A phone rotates its private MAC | Never seen as home over Wi-Fi: UniFi sees a new client the integration does not track. Nothing detects this at runtime |
| A phone shows more than one stable address (e.g. one per SSID) | Track all of them, as trackers on the same person |
| UniFi controller down | Household falls back to GPS; visitors count as away. A group with an unavailable member reads `off` unless another member is `on` |
| `zone.home` misplaced | Household GPS never reads home; they are still seen over Wi-Fi while in the house |
| A person has no tracker yet | The person reads `unknown` and their sensor stays `off`; the groups are not blocked |

### Adding a person

The phone **must be connected** while you do this: the integration's options list only the
clients the controller sees online, and reject any other address.

1. **Phone**: the private Wi-Fi address must not rotate. iOS: Settings → Wi-Fi → (i) → Private
   Wi-Fi Address → **Fixed** or Off; Android: the default per-network randomised MAC is
   persistent. Reconnect once after changing it.
2. **Find the client**. In UniFi Client Devices by hostname; for a phone seen in the past, the
   controller's client history (`stat/alluser`) and the glados Kea leases give hostname, address,
   network and last seen. Visitors are on the guest VLAN.
3. **HA → Settings → Devices & services → UniFi Network → Configure**: add the client under
   *Create entities from network clients*, keeping the ones already selected.
4. **Enable the tracker.** UniFi creates client trackers *disabled by integration*: find it under
   Entities with disabled entities shown, enable it, and wait for the integration to reload
   (about 30 s). Rename it to `device_tracker.<name>_wifi`, so it is not confused with the
   Companion App tracker.
5. **HA → Settings → People → Add person**: no login. Trackers: the UniFi one(s), plus the
   Companion App one if the person has the app.
6. **HA → Settings → Helpers → Create helper → Template → Binary sensor**: name `<Name> home`,
   state `{{ is_state('person.<id>', 'home') }}`, device class *Presence*; under *Advanced
   options*, *Delay off* 10 minutes for a visitor, 0 for a household member.
7. **HA → Helpers → `Household home` or `Visitors home`** → add the new sensor.
8. **Check**: turn Wi-Fi off and on on the phone; the sensor follows. For a visitor, confirm it
   turns off about 15 minutes after they leave.

Steps 5 to 7 do not need the phone, so a person can be prepared in advance and the tracker
attached on their next visit.

### Removing a person

Remove the sensor from its group, delete the template helper, delete the person, and remove the
client from the UniFi integration options.

## Dashboards

Two YAML dashboards in `kubernetes/apps/home/home-assistant/app/dashboards/`, shipped by the
`home-assistant-dashboards` ConfigMap and copied to `/config/dashboards/` by the
`copy-dashboards` initContainer at pod start. A push is enough: the Deployment carries
`reloader.stakater.com/auto`, so a ConfigMap change restarts the pod and the initContainer
copies the new files.

| Dashboard | Use |
|---|---|
| Casa (`dashboard-casa`, default) | Daily page: presence, energy, gates and doorbell, heating, security, lists, outlets |
| Impianti (`dashboard-impianti`) | Technical views: Clima, Energia, Sicurezza, Prese |

Registration lives in `/config/configuration.yaml` on the PVC under `lovelace: dashboards:`,
not in git. Adding a dashboard means a file here, a ConfigMap entry, a registration entry there,
and a restart. The initContainer only copies: a file removed from git stays on the PVC until it
is deleted by hand.

Cards come from Mushroom (Marketplace) inside native `sections` views.

### Heating zones

`switch.hvac_zone_gf`, `switch.hvac_zone_1f` and `switch.hvac_zone_radiator` are template
switches. On, a zone turns its pump (and fancoil, for floors) and the heat/cool demand on. Off,
it turns its relays off and calls `script.hvac_release_demand`, which turns the demand off only
once no pump or fancoil is left on. Use these switches, not the raw relays, in anything new: the
demand rule lives only in that script. `HVAC schedule` uses them; `HVAC auto off` still switches
everything off directly.

`sensor.house_power` is house consumption: inverter output minus the grid meter, which reads
negative while importing.
