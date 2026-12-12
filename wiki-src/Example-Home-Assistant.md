# Example: Home Assistant

MsgFlock and Home Assistant work together in both directions:

- **Home Assistant → MsgFlock**: HA automations send notifications through MsgFlock, reusing the services you already set up there.
- **MsgFlock → Home Assistant**: emails from devices show up in HA (persistent notifications or the HA phone app).

## Home Assistant sends through MsgFlock

### Option A: the Apprise integration (recommended)

Home Assistant has a built-in [Apprise integration](https://www.home-assistant.io/integrations/apprise/), which can talk to MsgFlock's [Apprise API input](Apprise-API-input).

1. In MsgFlock, turn on the Apprise API under **Inputs**, restart, and add a login under **Logins** → **Apprise API**, for example user `homeassistant`.
2. Add this to Home Assistant's `configuration.yaml`:

   ```yaml
   notify:
     - name: msgflock
       platform: apprise
       url: apprise://homeassistant:YOUR_PASSWORD@192.168.1.20:8000/alerts
   ```

   `alerts` is the MsgFlock recipient. Better: keep the password in `secrets.yaml` and write `url: !secret msgflock_url`.
3. Restart Home Assistant.
4. Test in **Developer tools** → **Actions** with:

   ```yaml
   action: notify.msgflock
   data:
     title: Test from Home Assistant
     message: Hello!
   ```

Use it in automations the same way:

```yaml
automation:
  - alias: Washing machine finished
    triggers:
      - trigger: state
        entity_id: sensor.washer_status
        to: "idle"
    actions:
      - action: notify.msgflock
        data:
          title: Laundry
          message: The washing machine is done.
```

To send to a different MsgFlock recipient, add another `notify` entry with a different name and recipient, e.g. `apprise://…:8000/family`.

Because Home Assistant uses its own login, you can also keep one address and route HA's messages separately: on the MsgFlock recipient, tick only **Apprise API** under **Arrives through** and put `homeassistant` under **Login is**. See [Filters and templates](Filters-and-templates#example-one-address-different-services-per-sender-app).

### Option B: the SMTP integration

Home Assistant's [SMTP integration](https://www.home-assistant.io/integrations/smtp/) can email MsgFlock directly, no Apprise API needed:

```yaml
notify:
  - name: msgflock_email
    platform: smtp
    server: 192.168.1.20
    port: 8025
    encryption: none
    sender: homeassistant@home.lan
    recipient: alerts@msgflock.local
```

The message's title becomes the subject. Use `alerts.failure@msgflock.local` as the recipient in a second entry for urgent alerts.

> Home Assistant changes how integrations are configured from time to time. If YAML setup is refused, check the integration's page linked above for the current steps; the values stay the same.

## MsgFlock sends to Home Assistant

### As a notification in HA or on the HA phone app

Add a service to a MsgFlock recipient: **Add a service…** → **Home Assistant**. You need:

- **Hostname**: HA's address, e.g. `192.168.1.30`, and **Port** `8123`.
- **Long-Lived Access Token**: in HA, click your profile → **Security** → **Long-lived access tokens** → **Create token**.
- **Targets** (optional): leave empty to create a **persistent notification** in HA's notification panel. To push to the **Companion app** on your phone instead, enter the notify action for your phone, such as `notify.mobile_app_pixel_8` (find the exact name in HA under **Developer tools** → **Actions**, by typing `notify.`). This needs a recent Apprise, which the Docker image has.

The URL looks like `hassio://192.168.1.30:8123/ACCESS_TOKEN` (`hassios://` for HTTPS). Use the form's **Setup guide** link for every option.

### As an event that triggers automations

MsgFlock can call a Home Assistant **webhook** with Apprise's JSON service (`json://`). Create an automation with a webhook trigger in HA, note its webhook ID, and add this URL to a MsgFlock recipient:

```
json://192.168.1.30:8123/api/webhook/YOUR_WEBHOOK_ID
```

The automation receives the title, message and type as `trigger.json`, so an email from your doorbell camera can turn on the porch light.
